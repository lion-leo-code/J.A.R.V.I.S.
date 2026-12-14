"""who decides whether a tool may run. the model proposes, jarvis disposes.

default policy: safe tools run; read tools run; write tools ask the user every time; dangerous
tools ask every time and can never be "always allowed". the user can change a tool's level in
settings (later), but nothing the model says can.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from jarvis.tools.base import Risk, Tool


class Decision(str, Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str = ""


DEFAULT_LEVELS = {
    Risk.SAFE: Decision.ALLOW,
    Risk.READ: Decision.ALLOW,
    Risk.WRITE: Decision.ASK,
    Risk.DANGEROUS: Decision.ASK,
}


class PermissionPolicy:
    def __init__(self, overrides: dict[str, Decision] | None = None) -> None:
        self._overrides = dict(overrides or {})
        self._session_allowed: set[str] = set()  # "allow for this session", granted by the user

    def decide(self, tool: Tool) -> Verdict:
        override = self._overrides.get(tool.name)
        if override is not None:
            if tool.risk is Risk.DANGEROUS and override is Decision.ALLOW:
                return Verdict(Decision.ASK, "dangerous tools always ask")  # never auto-allowed
            return Verdict(override, "set in settings")
        if tool.name in self._session_allowed and tool.risk is not Risk.DANGEROUS:
            return Verdict(Decision.ALLOW, "allowed for this session")
        return Verdict(DEFAULT_LEVELS[tool.risk], f"{tool.risk.value} tool")

    def allow_for_session(self, tool: Tool) -> bool:
        """called only when the user chose "allow for this session". dangerous tools refuse."""
        if tool.risk is Risk.DANGEROUS:
            return False
        self._session_allowed.add(tool.name)
        return True

    def forget_session(self) -> None:
        self._session_allowed.clear()
