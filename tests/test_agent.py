# ruff: noqa: F811
"""the ai tool loop: tool calls from the provider, running them safely, approvals, limits."""

import json
import threading
import time

import httpx

from jarvis.agent.loop import MAX_STEPS, AgentStream
from jarvis.ai.openai_compat import OpenAICompatibleProvider
from jarvis.ai.types import CancelToken, ChatMessage, Chunk, ToolCall, Usage
from jarvis.tools.base import Param, Risk, Tool, ToolResult
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.approval_bar import ApprovalBar
from jarvis.ui.text import is_clean
from test_chat_service import parts, record, wait  # noqa: F401


def sse(*events):
    return "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events).encode()


def piece(index, **fn):
    call = {"index": index, "function": fn}
    if "id" in fn:
        call["id"] = fn.pop("id")
    return {"choices": [{"delta": {"tool_calls": [call]}}]}


def cloud(handler):
    return OpenAICompatibleProvider("https://api.example.com/v1", "sk-test-0123456789abcdef0123", 5.0,
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))


SPECS = [{"name": "volume_set", "description": "set the volume", "parameters": {"type": "object", "properties": {}}}]


# -- provider: tool calls on the wire ------------------------------------------------


def test_tool_calls_stream_in_pieces_and_are_assembled():
    body = sse(piece(0, id="c1", name="volume_set", arguments='{"lev'), piece(0, arguments='el": 30}'),
               piece(1, id="c2", name="battery", arguments=""), "[DONE]")
    chunks = list(cloud(lambda r: httpx.Response(200, content=body)).stream_chat(
        [ChatMessage("user", "x")], "m", tools=SPECS))
    calls = chunks[-1].tool_calls
    assert chunks[-1].done
    assert [(c.id, c.name, c.arguments) for c in calls] == [("c1", "volume_set", {"level": 30}), ("c2", "battery", {})]


def test_broken_argument_json_is_flagged_not_crashed():
    body = sse(piece(0, id="c1", name="volume_set", arguments="{oops"), "[DONE]")
    chunks = list(cloud(lambda r: httpx.Response(200, content=body)).stream_chat([ChatMessage("user", "x")], "m"))
    assert chunks[-1].tool_calls[0].arguments is None


def test_request_carries_tools_and_tool_history():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=sse("[DONE]"))

    call = ToolCall("c1", "volume_set", {"level": 30})
    history = [ChatMessage("user", "x"), ChatMessage("assistant", "", tool_calls=(call,)),
               ChatMessage("tool", "ok", tool_call_id="c1")]
    list(cloud(handler).stream_chat(history, "m", tools=SPECS))
    body = seen["body"]
    assert body["tools"][0]["function"]["name"] == "volume_set" and body["tool_choice"] == "auto"
    assert body["messages"][1]["tool_calls"][0]["function"]["arguments"] == '{"level": 30}'
    assert body["messages"][1]["content"] is None
    assert body["messages"][2] == {"role": "tool", "tool_call_id": "c1", "content": "ok"}


def test_no_tools_key_when_none_are_given():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=sse("[DONE]"))

    list(cloud(handler).stream_chat([ChatMessage("user", "x")], "m"))
    assert "tools" not in seen["body"]


# -- the loop ---------------------------------------------------------------------------


class ScriptedProvider:
    """answers with a prepared list of steps: each is (text, tool_calls)."""

    supports_tools = True

    def __init__(self, steps):
        self.steps = list(steps)
        self.seen = []

    def health(self, model=None):
        from jarvis.ai.types import READY, ProviderStatus
        return ProviderStatus(READY)

    def list_models(self):
        return []

    def close(self):
        pass

    def stream_chat(self, messages, model, options=None, cancel=None, tools=None):
        self.seen.append((list(messages), tools))
        text, calls = self.steps.pop(0) if self.steps else ("done", ())
        if text:
            yield Chunk(text=text)
        yield Chunk(done=True, usage=Usage(10, 3, 0.1), tool_calls=tuple(calls))


def run_tool(args, ctx):
    return ToolResult.success(f"set to {args['level']}")


def tools_with(risk=Risk.SAFE, approver=None):
    registry = ToolRegistry()
    registry.register(Tool("volume_set", "set the volume", run_tool, (Param("level", "integer", "0 to 100"),), risk))
    return ToolExecutor(registry, approver=approver)


def collect(stream):
    text, done = "", None
    for chunk in stream:
        text += chunk.text
        if chunk.done:
            done = chunk
    return text, done


def test_loop_runs_a_tool_and_feeds_the_result_back():
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 30})]), ("the volume is 30.", ())])
    agent = AgentStream(provider, tools_with())
    text, done = collect(agent.stream_chat([ChatMessage("user", "volume 30")], "m", None, CancelToken()))
    assert text == "the volume is 30." and agent.acted
    second = provider.seen[1][0]
    assert second[-2].role == "assistant" and second[-2].tool_calls[0].name == "volume_set"
    assert second[-1].role == "tool" and second[-1].content == "set to 30" and second[-1].tool_call_id == "c1"
    assert provider.seen[0][1][0]["name"] == "volume_set"
    assert done.usage.completion_tokens == 6  # both calls counted


def test_bad_arguments_and_unknown_tools_become_errors_the_model_can_read():
    provider = ScriptedProvider([
        ("", [ToolCall("a", "volume_set", None, "{bad"), ToolCall("b", "nope", {}), ToolCall("c", "volume_set", {"level": "x"})]),
        ("sorry", ()),
    ])
    collect(AgentStream(provider, tools_with()).stream_chat([ChatMessage("user", "x")], "m", None, CancelToken()))
    tool_messages = [m.content for m in provider.seen[1][0] if m.role == "tool"]
    assert len(tool_messages) == 3 and all(m.startswith("error:") for m in tool_messages)


def test_loop_stops_at_the_step_limit():
    forever = [("", [ToolCall(f"c{i}", "volume_set", {"level": 1})]) for i in range(MAX_STEPS + 3)]
    provider = ScriptedProvider(forever)
    text, done = collect(AgentStream(provider, tools_with()).stream_chat([ChatMessage("user", "x")], "m", None, CancelToken()))
    assert len(provider.seen) == MAX_STEPS and done is not None and is_clean(text)


def test_a_reply_with_no_text_and_no_tools_still_says_something():
    provider = ScriptedProvider([("", ())])
    text, _ = collect(AgentStream(provider, tools_with()).stream_chat([ChatMessage("user", "x")], "m", None, CancelToken()))
    assert text


def test_a_write_tool_the_model_chose_is_denied_without_an_approver():
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 30})]), ("ok", ())])
    agent = AgentStream(provider, tools_with(Risk.WRITE))
    collect(agent.stream_chat([ChatMessage("user", "x")], "m", None, CancelToken()))
    assert provider.seen[1][0][-1].content.startswith("error:")


def test_phase_callback_brackets_the_tool_run():
    phases = []
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 5})]), ("ok", ())])
    collect(AgentStream(provider, tools_with(), phases.append).stream_chat([ChatMessage("user", "x")], "m", None, CancelToken()))
    assert phases == [True, False]


# -- the service: approvals --------------------------------------------------------------


def service_with(parts, provider, risk):
    from jarvis.core.config import AI
    from jarvis.services.chat_service import ChatService
    state, store = parts
    service = ChatService(provider, store, state, AI(provider="ollama"), tools=tools_with(risk))
    service.COMPLETED_PULSE_MS = 20
    service.ERROR_HOLD_MS = 20
    return service


def asks(service):
    log = []
    service.approval_requested.connect(lambda *a: log.append(a))
    return log


def test_a_model_write_call_waits_for_the_user_then_runs(qapp, parts):
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 30})]), ("done, volume is 30.", ())])
    service = service_with(parts, provider, Risk.WRITE)
    log, requests = record(service), asks(service)
    service.submit("make it quieter")
    assert wait(qapp, lambda: bool(requests))
    assert requests[0][0] == "volume_set" and "30" in requests[0][1] and requests[0][3] is True
    assert not log["finished"]
    service.answer_approval("once")
    assert wait(qapp, lambda: bool(log["finished"]))
    assert "".join(log["chunks"]) == "done, volume is 30."
    assert provider.seen[1][0][-1].content == "set to 30"


def test_denying_tells_the_model_and_nothing_runs(qapp, parts):
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 30})]), ("understood.", ())])
    service = service_with(parts, provider, Risk.WRITE)
    log, requests = record(service), asks(service)
    service.submit("quieter")
    assert wait(qapp, lambda: bool(requests))
    service.answer_approval("deny")
    assert wait(qapp, lambda: bool(log["finished"]))
    assert provider.seen[1][0][-1].content.startswith("error:")


def test_allow_for_session_asks_only_once(qapp, parts):
    step = ("", [ToolCall("c", "volume_set", {"level": 30})])
    provider = ScriptedProvider([step, ("one", ()), step, ("two", ())])
    service = service_with(parts, provider, Risk.WRITE)
    log, requests = record(service), asks(service)
    service.submit("a")
    assert wait(qapp, lambda: bool(requests))
    service.answer_approval("session")
    assert wait(qapp, lambda: len(log["finished"]) == 1)
    service.submit("b")
    assert wait(qapp, lambda: len(log["finished"]) == 2)
    assert len(requests) == 1


def test_dangerous_tools_cannot_be_remembered(qapp, parts):
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 30})]), ("x", ())])
    service = service_with(parts, provider, Risk.DANGEROUS)
    requests = asks(service)
    service.submit("do it")
    assert wait(qapp, lambda: bool(requests))
    assert requests[0][3] is False
    service.answer_approval("deny")
    assert wait(qapp, lambda: not service.busy)


def test_cancel_while_waiting_for_approval_denies_and_finishes(qapp, parts):
    provider = ScriptedProvider([("", [ToolCall("c1", "volume_set", {"level": 30})]), ("x", ())])
    service = service_with(parts, provider, Risk.WRITE)
    log, requests = record(service), asks(service)
    service.submit("quieter")
    assert wait(qapp, lambda: bool(requests))
    service.cancel()
    assert log["finished"] == ["cancelled"] and not service.busy
    deadline = time.time() + 3
    while threading.active_count() > 1 and time.time() < deadline and any(t.name == "chat-worker" for t in threading.enumerate()):
        qapp.processEvents()
        time.sleep(0.02)
    assert not any(t.name == "chat-worker" for t in threading.enumerate())


def test_a_tool_that_ran_is_not_retried_on_another_model(qapp, parts):
    from jarvis.core.errors import RateLimitedError

    class Flaky(ScriptedProvider):
        def stream_chat(self, messages, model, options=None, cancel=None, tools=None):
            self.seen.append(model)
            if len(self.seen) == 1:
                yield Chunk(done=True, tool_calls=(ToolCall("c", "volume_set", {"level": 3}),))
            else:
                raise RateLimitedError("busy")

    from jarvis.core.config import AI
    from jarvis.services.chat_service import ChatService
    state, store = parts
    provider = Flaky([])
    service = ChatService(provider, store, state, AI(provider="cloud", cloud_model="a", cloud_fallback_models=["b"],
                                                      smart_routing=False), tools=tools_with())
    log = record(service)
    service.submit("quieter")
    assert wait(qapp, lambda: bool(log["failed"]) or bool(log["finished"]))
    assert provider.seen == ["a", "a"]  # the second call failed on the same model: no repeat on "b"


# -- the approval bar --------------------------------------------------------------------


def test_approval_bar_shows_buttons_and_answers(qapp):
    bar = ApprovalBar()
    answers = []
    bar.answered.connect(answers.append)
    bar.ask("set the volume to 30", "write", True)
    assert not bar.isHidden() and not bar.session.isHidden()
    bar.allow.click()
    assert answers == ["once"] and bar.isHidden()
    bar.ask("delete a file", "dangerous", False)
    assert bar.session.isHidden()
    bar.deny.click()
    assert answers == ["once", "deny"]
    for label in (bar.allow, bar.session, bar.deny):
        assert is_clean(label.text())
