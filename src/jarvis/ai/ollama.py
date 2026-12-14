"""the ollama provider: talks to a local ollama server over its http api.

streaming replies use ollama's line-delimited json. every failure becomes a jarvis error with
a safe message; raw exception text only goes to the log. by default the server must be on this
computer (loopback), because prompts contain the user's data.
"""

from __future__ import annotations

import ipaddress
import json
import socket
from collections.abc import Iterator, Sequence
from typing import Any
from urllib.parse import urlparse

import httpx

from jarvis.ai.errors import (
    ModelNotFoundError,
    ProviderProtocolError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RemoteProviderBlockedError,
)
from jarvis.ai.streaming import threaded_stream
from jarvis.ai.types import (
    ERROR,
    MODEL_MISSING,
    READY,
    UNREACHABLE,
    CancelToken,
    ChatMessage,
    Chunk,
    GenerationOptions,
    ModelInfo,
    ProviderStatus,
    Usage,
)
from jarvis.core.errors import NetworkError
from jarvis.core.logging_setup import get_logger

log = get_logger("ai.ollama")

DEFAULT_URL = "http://127.0.0.1:11434"
CONNECT_TIMEOUT = 3.0
QUICK_TIMEOUT = 3.0  # health checks and model lists must be fast


def is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _same_model(wanted: str, installed: str) -> bool:
    def norm(name: str) -> str:
        return name if ":" in name else f"{name}:latest"

    return norm(wanted.strip()) == norm(installed.strip())


class _SocketTracker:
    """httpx trace hook: finds the chat connection's socket as soon as it opens, so a cancel
    can shut it down even while the server is still loading the model and has sent no data."""

    def __init__(self, cancel: CancelToken | None) -> None:
        self._cancel = cancel
        self._withdraw = lambda: None

    def __call__(self, event_name: str, info: dict[str, Any]) -> None:
        if self._cancel is None or event_name != "connection.connect_tcp.complete":
            return
        stream = info.get("return_value")
        sock = stream.get_extra_info("socket") if stream is not None else None
        if sock is not None:
            self._withdraw = self._cancel.on_cancel(lambda: _abort(sock))

    def done(self) -> None:
        self._withdraw()


def _abort(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        timeout_seconds: float = 120.0,
        allow_remote: bool = False,
        client: httpx.Client | None = None,
        keep_alive: str = "30m",
    ) -> None:
        self.keep_alive = keep_alive
        self.base_url = base_url.rstrip("/")
        if not allow_remote and not is_local_url(self.base_url):
            raise RemoteProviderBlockedError(f"ollama url is not local: {urlparse(self.base_url).hostname}")
        self.timeout_seconds = timeout_seconds
        # never route prompts via a proxy; no keep-alive, so every chat has its own connection to abort
        self._client = client or httpx.Client(trust_env=False, limits=httpx.Limits(max_keepalive_connections=0))
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def warm_up(self, model: str) -> bool:
        """load the model into memory without generating anything. never raises; returns success."""
        if not model.strip():
            return False
        timeout = httpx.Timeout(connect=CONNECT_TIMEOUT, read=self.timeout_seconds, write=10.0, pool=CONNECT_TIMEOUT)
        try:
            response = self._client.post(
                self.base_url + "/api/generate", json={"model": model, "keep_alive": self.keep_alive}, timeout=timeout
            )
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    # -- health and models ---------------------------------------------------------

    def health(self, model: str) -> ProviderStatus:
        try:
            version = self._get_json("/api/version").get("version", "")
            names = tuple(m.name for m in self.list_models())
        except ProviderUnavailableError as exc:
            return ProviderStatus(UNREACHABLE, detail=exc.detail)
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return ProviderStatus(ERROR, detail=f"{exc.__class__.__name__}: {exc}")
        if model and not any(_same_model(model, n) for n in names):
            return ProviderStatus(MODEL_MISSING, str(version), names, f"model {model} not installed")
        return ProviderStatus(READY, str(version), names)

    def list_models(self) -> list[ModelInfo]:
        data = self._get_json("/api/tags")
        models = []
        for item in data.get("models", []):
            if not isinstance(item, dict) or not item.get("name"):
                continue
            details = item.get("details") or {}
            models.append(
                ModelInfo(
                    name=str(item["name"]),
                    size_bytes=int(item.get("size") or 0),
                    parameter_size=str(details.get("parameter_size") or ""),
                    quantization=str(details.get("quantization_level") or ""),
                )
            )
        return sorted(models, key=lambda m: m.name)

    # -- chat ------------------------------------------------------------------------

    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        model: str,
        options: GenerationOptions | None = None,
        cancel: CancelToken | None = None,
        tools: Sequence[dict] | None = None,  # accepted and ignored: local models are not given tools
    ) -> Iterator[Chunk]:
        """the request runs on its own thread and the caller polls a queue, so a cancel returns
        at once on every platform, even while the server is still loading the model and a
        blocked socket read cannot be interrupted. the connection is aborted in the background
        so the server stops working too."""
        if not messages:
            raise ValueError("there is nothing to send")
        if not model.strip():
            raise ValueError("no model selected")
        if cancel is not None and cancel.cancelled:
            return
        yield from threaded_stream(
            lambda inner: self._stream_blocking(messages, model, options, inner), cancel, "ollama-stream"
        )

    def _stream_blocking(
        self,
        messages: Sequence[ChatMessage],
        model: str,
        options: GenerationOptions | None,
        cancel: CancelToken | None,
    ) -> Iterator[Chunk]:
        if not messages:
            raise ValueError("there is nothing to send")
        if not model.strip():
            raise ValueError("no model selected")
        opts = options or GenerationOptions()
        model_options: dict[str, Any] = {"temperature": opts.temperature, "num_ctx": opts.num_ctx}
        if opts.num_predict is not None:
            model_options["num_predict"] = opts.num_predict
        body = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            "keep_alive": self.keep_alive,
            "options": model_options,
        }
        timeout = httpx.Timeout(connect=CONNECT_TIMEOUT, read=self.timeout_seconds, write=10.0, pool=CONNECT_TIMEOUT)
        if cancel is not None and cancel.cancelled:
            return
        tracker = _SocketTracker(cancel)
        try:
            with self._client.stream(
                "POST", self.base_url + "/api/chat", json=body, timeout=timeout, extensions={"trace": tracker}
            ) as response:
                withdraw = cancel.on_cancel(response.close) if cancel else (lambda: None)
                try:
                    yield from self._read_stream(response, model, cancel)
                finally:
                    withdraw()
        except (ModelNotFoundError, ProviderProtocolError, ProviderUnavailableError, ProviderTimeoutError):
            raise
        except httpx.HTTPError as exc:
            if cancel is not None and cancel.cancelled:
                return  # we closed the connection ourselves
            raise self._translate(exc) from exc
        except (OSError, ValueError) as exc:
            if cancel is not None and cancel.cancelled:
                return
            raise ProviderProtocolError(f"{exc.__class__.__name__}: {exc}") from exc
        finally:
            tracker.done()

    def _read_stream(self, response: httpx.Response, model: str, cancel: CancelToken | None) -> Iterator[Chunk]:
        if response.status_code != 200:
            response.read()
            raise self._status_error(response, model)
        finished = False
        for line in response.iter_lines():
            if cancel is not None and cancel.cancelled:
                return
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ProviderProtocolError("a line of the reply was not json") from exc
            if not isinstance(obj, dict):
                raise ProviderProtocolError("a line of the reply was not an object")
            if "error" in obj:
                raise self._error_from_message(str(obj["error"]), model)
            message = obj.get("message") or {}
            text = message.get("content", "") if isinstance(message, dict) else ""
            if obj.get("done"):
                finished = True
                yield Chunk(text=str(text), done=True, usage=self._usage(obj))
                return
            if text:
                yield Chunk(text=str(text))
        if not finished and not (cancel is not None and cancel.cancelled):
            raise ProviderProtocolError("the reply ended before it was complete")

    # -- helpers -----------------------------------------------------------------------

    @staticmethod
    def _usage(obj: dict[str, Any]) -> Usage:
        def number(key: str) -> int:
            value = obj.get(key)
            return int(value) if isinstance(value, int | float) else 0

        return Usage(number("prompt_eval_count"), number("eval_count"), number("total_duration") / 1e9)

    def _get_json(self, path: str) -> dict[str, Any]:
        try:
            response = self._client.get(self.base_url + path, timeout=QUICK_TIMEOUT)
        except httpx.HTTPError as exc:
            raise self._translate(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response, "")
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderProtocolError("the reply was not json") from exc
        if not isinstance(data, dict):
            raise ProviderProtocolError("the reply was not an object")
        return data

    @staticmethod
    def _translate(exc: httpx.HTTPError) -> Exception:
        detail = f"{exc.__class__.__name__}"
        if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
            return ProviderUnavailableError(f"ollama is not reachable ({detail})")
        if isinstance(exc, httpx.TimeoutException):
            return ProviderTimeoutError(detail)
        return NetworkError(f"{detail}: {exc}")

    def _status_error(self, response: httpx.Response, model: str) -> Exception:
        message = ""
        try:
            data = response.json()
            message = str(data.get("error", "")) if isinstance(data, dict) else ""
        except ValueError:
            pass
        if response.status_code == 404 or "not found" in message.lower():
            return ModelNotFoundError(message or f"model {model} not found")
        if response.status_code in (502, 503, 504):
            return ProviderUnavailableError(f"ollama answered {response.status_code}")
        return ProviderProtocolError(f"ollama answered {response.status_code}: {message[:200]}")

    @staticmethod
    def _error_from_message(message: str, model: str) -> Exception:
        if "not found" in message.lower():
            return ModelNotFoundError(message)
        return ProviderProtocolError(f"ollama reported an error: {message[:200]}")
