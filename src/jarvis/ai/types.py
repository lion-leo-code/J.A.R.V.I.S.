"""plain data shared by every provider. no network, no qt."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

Role = Literal["system", "user", "assistant", "tool"]
ROLES = ("system", "user", "assistant", "tool")


@dataclass(frozen=True)
class ToolCall:
    """a request from the model to run a tool. `arguments` is None when the model sent broken json."""

    id: str
    name: str
    arguments: dict | None = None
    raw: str = ""


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str
    tool_calls: tuple[ToolCall, ...] = ()  # on an assistant message: the tools it asked for
    tool_call_id: str = ""  # on a tool message: which call it answers

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"unknown role: {self.role!r}")


@dataclass(frozen=True)
class GenerationOptions:
    temperature: float = 0.7
    num_ctx: int = 4096  # the context window requested from the model, in tokens
    num_predict: int | None = None  # cap on generated tokens; None lets the model decide

    def __post_init__(self) -> None:
        if not 0.0 <= self.temperature <= 2.0:
            raise ValueError("temperature must be between 0 and 2")
        if self.num_ctx < 256:
            raise ValueError("num_ctx must be at least 256")
        if self.num_predict is not None and self.num_predict < 1:
            raise ValueError("num_predict must be positive")


@dataclass(frozen=True)
class ModelInfo:
    name: str
    size_bytes: int = 0
    parameter_size: str = ""
    quantization: str = ""


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class Chunk:
    """one piece of a streamed reply. the last chunk has done=True and carries the usage."""

    text: str = ""
    done: bool = False
    usage: Usage | None = None
    tool_calls: tuple[ToolCall, ...] = ()  # set on the final chunk when the model wants tools run


# why a provider is or is not ready; the ui turns these into lowercase sentences
READY = "ready"
UNREACHABLE = "unreachable"  # nothing is listening (ollama is not running)
MODEL_MISSING = "model_missing"  # running, but the chosen model is not installed
ERROR = "error"  # reachable but misbehaving
AUTH = "auth"  # the cloud service rejected the api key


@dataclass(frozen=True)
class ProviderStatus:
    state: str
    version: str = ""
    models: tuple[str, ...] = ()
    detail: str = ""  # technical, for the log only

    @property
    def ready(self) -> bool:
        return self.state == READY


@dataclass
class CancelToken:
    """lets another thread stop a streaming reply. callbacks run once, on cancel."""

    _event: threading.Event = field(default_factory=threading.Event)
    _callbacks: list[Callable[[], None]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks, self._callbacks = self._callbacks, []
        for callback in callbacks:
            try:
                callback()
            except Exception:  # noqa: BLE001, S110 - closing a dying connection must never raise
                pass

    def on_cancel(self, callback: Callable[[], None]) -> Callable[[], None]:
        """run `callback` if the token is cancelled; returns a function that withdraws it."""
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(callback)
                return lambda: self._withdraw(callback)
        callback()
        return lambda: None

    def _withdraw(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)
