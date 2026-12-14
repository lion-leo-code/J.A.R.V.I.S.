"""the tool loop: lets a model act. it streams a reply, runs any tools the model asks for, feeds
the results back, and repeats until the model answers in words. the model never runs anything
itself: every call goes through the tool executor, which checks permissions and asks the user
before anything that writes. it runs on the worker thread."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace

from jarvis.ai.types import CancelToken, ChatMessage, Chunk, GenerationOptions, ToolCall, Usage
from jarvis.tools.base import ToolContext
from jarvis.tools.executor import ToolExecutor

MAX_STEPS = 6
MAX_RESULT_CHARS = 4000
NOTE_STEP_LIMIT = "i stopped after too many tool steps. tell me what to do next."
NOTE_NO_TEXT = "done."


class AgentStream:
    """wraps a tool-capable provider so it looks like a plain provider to the chat service."""

    def __init__(self, provider, executor: ToolExecutor, on_phase: Callable[[bool], None] | None = None) -> None:
        self._provider = provider
        self._executor = executor
        self._on_phase = on_phase or (lambda running: None)
        self.acted = False  # a tool has run, so retrying on another model could repeat an action

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions | None = None,
                    cancel: CancelToken | None = None) -> Iterator[Chunk]:
        token = cancel or CancelToken()
        specs = self._executor.registry.specs()
        history = list(messages)
        usage = Usage(0, 0, 0.0)
        spoke = False
        for _step in range(MAX_STEPS):
            calls: tuple[ToolCall, ...] = ()
            text_parts: list[str] = []
            for chunk in self._provider.stream_chat(history, model, options, token, tools=specs):
                if chunk.text:
                    spoke = True
                    text_parts.append(chunk.text)
                    yield Chunk(text=chunk.text)
                if chunk.done:
                    calls = chunk.tool_calls
                    if chunk.usage:
                        usage = _add(usage, chunk.usage)
            if not calls or token.cancelled:
                if not spoke and not token.cancelled:
                    yield Chunk(text=NOTE_NO_TEXT)
                yield Chunk(done=True, usage=usage)
                return
            history.append(ChatMessage("assistant", "".join(text_parts), tool_calls=calls))
            self._on_phase(True)
            try:
                for call in calls:
                    history.append(ChatMessage("tool", self._run(call, token), tool_call_id=call.id))
            finally:
                self._on_phase(False)
        yield Chunk(text=("\n\n" if spoke else "") + NOTE_STEP_LIMIT)
        yield Chunk(done=True, usage=usage)

    def _run(self, call: ToolCall, token: CancelToken) -> str:
        if token.cancelled:
            return "error: cancelled by the user."
        if call.arguments is None:
            return "error: the arguments were not valid json."
        self.acted = True
        result = self._executor.run(call.name, call.arguments, ToolContext(cancelled=lambda: token.cancelled))
        text = result.output if result.ok else f"error: {result.error}"
        return (text or "ok")[:MAX_RESULT_CHARS]


def _add(a: Usage, b: Usage) -> Usage:
    """prompt size is the latest call's (it is the real context size); completion and time add up."""
    return replace(b, completion_tokens=a.completion_tokens + b.completion_tokens, seconds=a.seconds + b.seconds)
