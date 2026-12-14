"""tools: declaration, validation, permissions, approvals, limits and the audit trail."""

import time

import pytest

from jarvis.core.errors import InvalidInputError
from jarvis.tools.base import MAX_OUTPUT, Param, Risk, Tool, ToolContext, ToolResult
from jarvis.tools.builtin import register_builtin
from jarvis.tools.executor import Approval, ApprovalRequest, DenyAll, ToolExecutor
from jarvis.tools.permissions import Decision, PermissionPolicy
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.text import is_clean


def echo(args, ctx):
    return ToolResult.success(str(args.get("text", "")), args)


def make_tool(**over):
    base = {"name": "echo", "description": "repeat the text", "run": echo,
            "params": (Param("text", "string", "what to repeat"),), "risk": Risk.SAFE}
    base.update(over)
    return Tool(**base)


class Approver:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests: list[ApprovalRequest] = []

    def request(self, request):
        self.requests.append(request)
        return self.answers.pop(0) if self.answers else Approval.DENY


def executor(tool=None, approver=None, **policy):
    registry = ToolRegistry()
    registry.register(tool or make_tool())
    return ToolExecutor(registry, PermissionPolicy(**policy), approver)


# -- declaring tools ------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["Echo", "e", "1abc", "has space", "a" * 41, "x-y", ""])
def test_bad_tool_names_are_refused(name):
    with pytest.raises(ValueError):
        make_tool(name=name)


def test_a_tool_needs_a_description_and_unique_params():
    with pytest.raises(ValueError):
        make_tool(description="  ")
    with pytest.raises(ValueError):
        make_tool(params=(Param("a"), Param("a")))
    with pytest.raises(ValueError):
        Param("a", "datetime")


def test_registry_rejects_duplicates_and_lists_sorted():
    registry = ToolRegistry()
    registry.register(make_tool(name="zeta"))
    registry.register(make_tool(name="alpha"))
    with pytest.raises(ValueError):
        registry.register(make_tool(name="alpha"))
    assert registry.names() == ["alpha", "zeta"] and "alpha" in registry and len(registry) == 2
    assert registry.unregister("alpha") and not registry.unregister("alpha")


def test_specs_describe_tools_for_the_model():
    registry = ToolRegistry()
    registry.register(make_tool(params=(Param("text", description="what"), Param("mode", enum=("a", "b"), required=False),
                                        Param("n", "integer", required=False, default=3))))
    spec = registry.specs()[0]
    assert spec["name"] == "echo"
    assert spec["parameters"]["required"] == ["text"]
    assert spec["parameters"]["properties"]["mode"]["enum"] == ["a", "b"]


# -- validating the model's arguments ------------------------------------------------------------


def test_valid_arguments_pass_and_defaults_fill_in():
    tool = make_tool(params=(Param("text"), Param("n", "integer", required=False, default=3)))
    assert tool.validate({"text": "hi"}) == {"text": "hi", "n": 3}


@pytest.mark.parametrize("args", [{}, {"text": 5}, {"text": "x", "extra": 1}, {"text": None}, "text", {"text": "x" * 20_001}])
def test_bad_arguments_are_refused(args):
    with pytest.raises(InvalidInputError):
        make_tool().validate(args)


def test_types_enums_and_the_bool_trap():
    tool = make_tool(params=(Param("n", "integer"), Param("flag", "boolean", required=False),
                             Param("mode", enum=("a", "b"), required=False)))
    assert tool.validate({"n": 2, "flag": True, "mode": "a"})
    for bad in ({"n": True}, {"n": 2.5}, {"n": "2"}, {"n": 1, "flag": 1}, {"n": 1, "mode": "c"}):
        with pytest.raises(InvalidInputError):
            tool.validate(bad)
    assert make_tool(params=(Param("x", "number"),)).validate({"x": 2}) == {"x": 2}


# -- running --------------------------------------------------------------------------------------


def test_a_safe_tool_runs_without_asking():
    approver = Approver()
    ex = executor(approver=approver)
    result = ex.run("echo", {"text": "hi"})
    assert result.ok and result.output == "hi" and approver.requests == []
    assert ex.audit[-1].outcome == "ran" and ex.audit[-1].tool == "echo"


def test_unknown_tools_and_invalid_arguments_fail_politely():
    ex = executor()
    unknown = ex.run("nope", {})
    assert not unknown.ok and is_clean(unknown.error) and ex.audit[-1].outcome == "unknown"
    invalid = ex.run("echo", {"text": 5})
    assert not invalid.ok and is_clean(invalid.error) and ex.audit[-1].outcome == "invalid"


def test_a_crashing_tool_becomes_a_safe_failure():
    def boom(args, ctx):
        raise RuntimeError("secret internal detail sk-abcdefghijklmnop12345")

    result = executor(make_tool(run=boom)).run("echo", {"text": "x"})
    assert not result.ok and "secret" not in result.error and is_clean(result.error)


def test_a_tool_returning_garbage_is_a_failure():
    result = executor(make_tool(run=lambda a, c: "not a result")).run("echo", {"text": "x"})
    assert not result.ok


def test_slow_tools_are_given_up_on():
    ex = executor(make_tool(run=lambda a, c: (time.sleep(2), ToolResult.success("late"))[1], timeout_seconds=0.2))
    start = time.monotonic()
    result = ex.run("echo", {"text": "x"})
    assert not result.ok and time.monotonic() - start < 1.5 and ex.audit[-1].outcome == "timeout"


def test_huge_output_is_capped():
    ex = executor(make_tool(run=lambda a, c: ToolResult(True, "x" * (MAX_OUTPUT + 500))))
    assert len(ex.run("echo", {"text": "x"}).output) == MAX_OUTPUT


def test_tools_can_see_whether_they_were_cancelled():
    seen = []
    ex = executor(make_tool(run=lambda a, c: (seen.append(c.cancelled()), ToolResult.success())[1]))
    ex.run("echo", {"text": "x"}, ToolContext(cancelled=lambda: True))
    assert seen == [True]


# -- permissions and approvals ----------------------------------------------------------------------


def test_write_tools_ask_and_run_only_when_approved():
    approver = Approver(Approval.ONCE, Approval.DENY)
    ex = executor(make_tool(risk=Risk.WRITE), approver)
    assert ex.run("echo", {"text": "a"}).ok
    denied = ex.run("echo", {"text": "b"})
    assert not denied.ok and "did not allow" in denied.error and ex.audit[-1].outcome == "denied"
    assert [r.risk for r in approver.requests] == ["write", "write"] and "text='a'" in approver.requests[0].summary


def test_the_default_approver_denies_everything():
    ex = executor(make_tool(risk=Risk.WRITE), DenyAll())
    assert not ex.run("echo", {"text": "x"}).ok
    assert not executor(make_tool(risk=Risk.WRITE)).run("echo", {"text": "x"}).ok


def test_allow_for_this_session_stops_asking_but_not_for_dangerous_tools():
    approver = Approver(Approval.SESSION, Approval.SESSION, Approval.SESSION)
    ex = executor(make_tool(risk=Risk.WRITE), approver)
    ex.run("echo", {"text": "1"})
    ex.run("echo", {"text": "2"})
    assert len(approver.requests) == 1
    ex.policy.forget_session()
    ex.run("echo", {"text": "3"})
    assert len(approver.requests) == 2

    danger = executor(make_tool(risk=Risk.DANGEROUS), Approver(Approval.SESSION, Approval.SESSION))
    danger.run("echo", {"text": "1"})
    danger.run("echo", {"text": "2"})
    assert len(danger.approver.requests) == 2 and not danger.approver.requests[0].can_remember


def test_settings_can_turn_a_tool_off_or_loosen_it_but_never_auto_allow_dangerous():
    off = executor(make_tool(), overrides={"echo": Decision.DENY})
    result = off.run("echo", {"text": "x"})
    assert not result.ok and off.audit[-1].outcome == "blocked"
    loose = executor(make_tool(risk=Risk.WRITE), overrides={"echo": Decision.ALLOW})
    assert loose.run("echo", {"text": "x"}).ok
    danger = executor(make_tool(risk=Risk.DANGEROUS), Approver(), overrides={"echo": Decision.ALLOW})
    assert not danger.run("echo", {"text": "x"}).ok and len(danger.approver.requests) == 1


def test_a_failing_approver_means_no():
    class Broken:
        def request(self, request):
            raise RuntimeError("dialog crashed")

    class Weird:
        def request(self, request):
            return True

    for approver in (Broken(), Weird()):
        assert not executor(make_tool(risk=Risk.WRITE), approver).run("echo", {"text": "x"}).ok


def test_audit_summaries_hide_secrets():
    ex = executor(make_tool(risk=Risk.WRITE), Approver(Approval.ONCE))
    ex.run("echo", {"text": "api_key=sk-abcdefghijklmnop12345"})
    assert "sk-abcdefghijklmnop12345" not in ex.audit[-1].summary


def test_the_audit_keeps_only_recent_entries():
    ex = executor()
    for _ in range(250):
        ex.run("echo", {"text": "x"})
    assert len(ex.audit) == 200


# -- the built-in tool --------------------------------------------------------------------------------


def test_current_time_tool():
    registry = register_builtin(ToolRegistry())
    ex = ToolExecutor(registry)
    result = ex.run("current_time", {})
    assert result.ok and "T" in result.data["iso"] and result.output
    assert not ex.run("current_time", {"x": 1}).ok
