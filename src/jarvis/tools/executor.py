"""runs a tool call safely: validate, check permission, ask the user if needed, run with a time
limit, cap the output, and keep an audit trail. it never raises for a tool problem; every
outcome is a ToolResult the agent can show or feed back to the model."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

from jarvis.core.errors import JarvisError, classify
from jarvis.core.logging_setup import get_logger, redact
from jarvis.tools.base import MAX_OUTPUT, Risk, Tool, ToolContext, ToolResult
from jarvis.tools.permissions import Decision, PermissionPolicy, Verdict
from jarvis.tools.registry import ToolRegistry

log = get_logger("tools")


@dataclass(frozen=True)
class ApprovalRequest:
    tool: str
    description: str
    summary: str  # what exactly would happen, in a short line
    risk: str
    can_remember: bool  # whether "allow for this session" is offered
    detail: str = ""  # long text to review before answering (for example the code of a new skill)


class Approval(str, Enum):
    DENY = "deny"
    ONCE = "once"
    SESSION = "session"


class Approver(Protocol):
    def request(self, request: ApprovalRequest) -> Approval:
        """block until the user answers. called on the worker thread, never the ui thread."""
        ...


class DenyAll:
    """the safe default until a real approval dialog is wired in."""

    def request(self, request: ApprovalRequest) -> Approval:
        return Approval.DENY


@dataclass(frozen=True)
class AuditEntry:
    at: float
    tool: str
    summary: str
    outcome: str  # ran, failed, denied, blocked, invalid, unknown, timeout
    ms: int = 0


class ToolExecutor:
    def __init__(self, registry: ToolRegistry, policy: PermissionPolicy | None = None,
                 approver: Approver | None = None) -> None:
        self.registry = registry
        self.policy = policy or PermissionPolicy()
        self.approver: Approver = approver or DenyAll()
        self.audit: deque[AuditEntry] = deque(maxlen=200)

    def run(self, name: str, args: dict[str, Any] | None = None, context: ToolContext | None = None,
            user_initiated: bool = False) -> ToolResult:
        """`user_initiated` means the user typed this command themselves: that is their approval, so
        write tools need no extra prompt. dangerous tools still ask, and a tool switched off stays off."""
        tool = self.registry.get(name)
        if tool is None:
            self._record(name, "", "unknown")
            return ToolResult.failure(f"there is no tool called {name[:40]}.")
        try:
            clean = tool.validate(args or {})
            if tool.check is not None:
                tool.check(clean)  # extra checks that run before the user is asked anything
        except JarvisError as exc:
            self._record(name, "", "invalid")
            return ToolResult.failure(f"the request for {name} was not valid: {exc.detail}.")
        shown = tool.describe_args(clean)  # what the user sees in the approval prompt, never redacted
        summary = redact(shown)[:200]  # what the audit trail and logs keep

        verdict = self.policy.decide(tool)
        if verdict.decision is Decision.DENY:
            self._record(name, summary, "blocked")
            return ToolResult.failure(f"{name} is turned off in settings.")
        if verdict.decision is Decision.ASK and user_initiated and tool.risk is not Risk.DANGEROUS:
            verdict = Verdict(Decision.ALLOW, "asked for by the user")
        if verdict.decision is Decision.ASK:
            answer = self._ask(tool, shown, self._detail(tool, clean))
            if answer is Approval.DENY:
                self._record(name, summary, "denied")
                return ToolResult.failure(f"you did not allow {name}, so it was not run.")
            if answer is Approval.SESSION:
                self.policy.allow_for_session(tool)
        return self._execute(tool, clean, summary, context or ToolContext())

    # -- internals ---------------------------------------------------------------------

    @staticmethod
    def _detail(tool: Tool, args: dict[str, Any]) -> str:
        if tool.detail is None:
            return ""
        try:
            return str(tool.detail(args))[:30_000]
        except Exception:  # noqa: BLE001 - a broken detail must never block the prompt
            return ""

    def _ask(self, tool: Tool, summary: str, detail: str = "") -> Approval:
        request = ApprovalRequest(tool.name, tool.description, summary, tool.risk.value,
                                  can_remember=tool.risk.value != "dangerous", detail=detail)
        try:
            answer = self.approver.request(request)
        except Exception as exc:  # noqa: BLE001 - an approval that fails counts as "no"
            log.warning("approval failed: %s", exc.__class__.__name__)
            return Approval.DENY
        return answer if isinstance(answer, Approval) else Approval.DENY

    def _execute(self, tool: Tool, args: dict[str, Any], summary: str, context: ToolContext) -> ToolResult:
        box: dict[str, Any] = {}

        def work() -> None:
            try:
                box["result"] = tool.run(args, context)
            except BaseException as exc:  # noqa: BLE001 - reported below, never lost
                box["error"] = exc

        start = time.monotonic()
        thread = threading.Thread(target=work, name=f"tool-{tool.name}", daemon=True)
        thread.start()
        thread.join(tool.timeout_seconds)
        ms = int((time.monotonic() - start) * 1000)
        if thread.is_alive():
            self._record(tool.name, summary, "timeout", ms)
            return ToolResult.failure(f"{tool.name} took too long and was stopped waiting for.")
        if "error" in box:
            info = classify(box["error"])
            log.warning("tool %s failed: %s (%s)", tool.name, info.code, redact(info.detail))
            self._record(tool.name, summary, "failed", ms)
            return ToolResult.failure(info.user_message)
        result = box.get("result")
        if not isinstance(result, ToolResult):
            self._record(tool.name, summary, "failed", ms)
            return ToolResult.failure(f"{tool.name} returned something jarvis could not read.")
        self._record(tool.name, summary, "ran" if result.ok else "failed", ms)
        if len(result.output) > MAX_OUTPUT:
            result = ToolResult(result.ok, result.output[:MAX_OUTPUT], result.data, result.error)
        return result

    def _record(self, name: str, summary: str, outcome: str, ms: int = 0) -> None:
        self.audit.append(AuditEntry(time.time(), name, summary, outcome, ms))
        log.info("tool %s: %s %s", name, outcome, summary)
