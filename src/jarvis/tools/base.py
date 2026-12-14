"""what a tool is: a name, a description for the model, typed parameters, a risk level and a
function. tools never talk to the ui; they take validated arguments and return a ToolResult."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from jarvis.core.errors import InvalidInputError

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
PARAM_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
PARAM_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}
MAX_STRING = 20_000
MAX_OUTPUT = 20_000


class Risk(str, Enum):
    """how much harm a tool could do; the permission policy turns this into allow / ask / deny."""

    SAFE = "safe"  # reads harmless local facts (the time, jarvis's own state)
    READ = "read"  # reads the user's data (files, mail, calendar)
    WRITE = "write"  # changes the user's data or the system (write a file, send a mail)
    DANGEROUS = "dangerous"  # hard to undo (delete, run commands, spend money)


@dataclass(frozen=True)
class Param:
    name: str
    type: str = "string"
    description: str = ""
    required: bool = True
    enum: tuple[Any, ...] | None = None
    default: Any = None

    def __post_init__(self) -> None:
        if self.type not in PARAM_TYPES:
            raise ValueError(f"unknown parameter type: {self.type!r}")
        if not PARAM_NAME_RE.match(self.name):
            raise ValueError(f"bad parameter name: {self.name!r}")


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: str = ""  # what the model (and the user) get to read
    data: Any = None  # structured data for code that wants it
    error: str = ""  # a safe, lowercase message when ok is False

    @staticmethod
    def success(output: str = "", data: Any = None) -> ToolResult:
        return ToolResult(True, output[:MAX_OUTPUT], data)

    @staticmethod
    def failure(error: str) -> ToolResult:
        return ToolResult(False, error=error)


@dataclass
class ToolContext:
    """what a running tool may use. grows over time (settings, stores); tools never import the app."""

    cancelled: Callable[[], bool] = lambda: False


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    run: Callable[[dict[str, Any], ToolContext], ToolResult]
    params: tuple[Param, ...] = ()
    risk: Risk = Risk.SAFE
    timeout_seconds: float = 30.0
    summary: Callable[[dict[str, Any]], str] | None = field(default=None, compare=False)
    check: Callable[[dict[str, Any]], None] | None = field(default=None, compare=False)  # raises InvalidInputError
    detail: Callable[[dict[str, Any]], str] | None = field(default=None, compare=False)  # long text shown for review

    def __post_init__(self) -> None:
        if not NAME_RE.match(self.name):
            raise ValueError(f"bad tool name: {self.name!r} (lowercase letters, digits and underscores)")
        if not self.description.strip():
            raise ValueError("a tool needs a description")
        names = [p.name for p in self.params]
        if len(names) != len(set(names)):
            raise ValueError("duplicate parameter names")

    def validate(self, args: dict[str, Any]) -> dict[str, Any]:
        """check the model's arguments against the declared parameters and return clean ones.
        models make mistakes, so this is strict: unknown, missing or mistyped values are refused."""
        if not isinstance(args, dict):
            raise InvalidInputError("arguments must be an object")
        known = {p.name: p for p in self.params}
        unknown = sorted(set(args) - set(known))
        if unknown:
            raise InvalidInputError(f"unknown arguments: {', '.join(unknown)}")
        clean: dict[str, Any] = {}
        for param in self.params:
            if param.name not in args or args[param.name] is None:
                if param.required and param.default is None:
                    raise InvalidInputError(f"missing argument: {param.name}")
                if param.default is not None:
                    clean[param.name] = param.default
                continue
            value = args[param.name]
            expected = PARAM_TYPES[param.type]
            if isinstance(value, bool) and param.type != "boolean":  # bool is an int in python
                raise InvalidInputError(f"argument {param.name} must be {param.type}")
            if not isinstance(value, expected):
                raise InvalidInputError(f"argument {param.name} must be {param.type}")
            if isinstance(value, str) and len(value) > MAX_STRING:
                raise InvalidInputError(f"argument {param.name} is too long")
            if param.enum is not None and value not in param.enum:
                raise InvalidInputError(f"argument {param.name} must be one of: {', '.join(map(str, param.enum))}")
            clean[param.name] = value
        return clean

    def describe_args(self, args: dict[str, Any]) -> str:
        """a short human-readable line about a call, for the approval prompt and the audit log."""
        if self.summary is not None:
            with contextlib.suppress(Exception):  # a broken summary must never block the call
                return self.summary(args)[:2000]
        parts = [f"{k}={str(v)[:60]!r}" for k, v in args.items()]
        return ", ".join(parts)[:200]
