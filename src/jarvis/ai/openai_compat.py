"""a cloud provider for any service that speaks the openai chat api (openrouter, groq, openai...).

this sends the conversation off the computer, so it is only ever created through the factory,
which checks the privacy setting first. the api key is read from an environment variable and is
never written to settings, logs or errors. there is no automatic fallback to or from ollama.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import Any

import httpx

from jarvis.ai.errors import (
    ModelNotFoundError,
    ProviderProtocolError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from jarvis.ai.streaming import threaded_stream
from jarvis.ai.types import (
    AUTH,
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
    ToolCall,
    Usage,
)
from jarvis.core.errors import AuthError, NetworkError, RateLimitedError

CONNECT_TIMEOUT = 5.0
QUICK_TIMEOUT = 8.0


def _wire(message: ChatMessage) -> dict[str, Any]:
    """one message in the openai wire format, including tool calls and tool results."""
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    if message.role == "assistant" and message.tool_calls:
        return {
            "role": "assistant",
            "content": message.content or None,
            "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.name, "arguments": json.dumps(c.arguments) if c.arguments is not None else c.raw}}
                for c in message.tool_calls
            ],
        }
    return {"role": message.role, "content": message.content}


def _add_call_piece(calls: dict[int, dict[str, str]], piece: Any) -> None:
    if not isinstance(piece, dict):
        return
    try:
        index = int(piece.get("index", 0))
    except (TypeError, ValueError):
        index = 0
    entry = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
    if piece.get("id"):
        entry["id"] = str(piece["id"])
    function = piece.get("function")
    if isinstance(function, dict):
        if function.get("name"):
            entry["name"] += str(function["name"])
        if function.get("arguments"):
            entry["arguments"] += str(function["arguments"])


def _finish_calls(calls: dict[int, dict[str, str]]) -> tuple[ToolCall, ...]:
    out = []
    for index in sorted(calls):
        entry = calls[index]
        if not entry["name"]:
            continue
        raw = entry["arguments"].strip() or "{}"
        try:
            parsed = json.loads(raw)
            arguments = parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            arguments = None
        out.append(ToolCall(entry["id"] or f"call_{index}", entry["name"], arguments, raw[:2000]))
    return tuple(out)


class OpenAICompatibleProvider:
    name = "cloud"
    supports_tools = True

    def __init__(self, base_url: str, api_key: str, timeout_seconds: float = 120.0,
                 client: httpx.Client | None = None) -> None:
        if not api_key.strip():
            raise AuthError("no api key")
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._headers = {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}
        self._client = client or httpx.Client(trust_env=False, limits=httpx.Limits(max_keepalive_connections=0))
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # -- health and models ---------------------------------------------------------

    def health(self, model: str) -> ProviderStatus:
        try:
            names = tuple(m.name for m in self.list_models())
        except AuthError as exc:
            return ProviderStatus(AUTH, detail=exc.detail)
        except ProviderUnavailableError as exc:
            return ProviderStatus(UNREACHABLE, detail=exc.detail)
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return ProviderStatus(ERROR, detail=exc.__class__.__name__)
        if model and names and model not in names:
            return ProviderStatus(MODEL_MISSING, "", names, f"model {model} not offered")
        return ProviderStatus(READY, "", names)

    def list_models(self) -> list[ModelInfo]:
        try:
            response = self._client.get(self.base_url + "/models", headers=self._headers, timeout=QUICK_TIMEOUT)
        except httpx.HTTPError as exc:
            raise self._translate(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response)
        try:
            data = response.json().get("data", [])
        except (ValueError, AttributeError) as exc:
            raise ProviderProtocolError("the model list was not json") from exc
        return sorted((ModelInfo(name=str(m["id"])) for m in data if isinstance(m, dict) and m.get("id")),
                      key=lambda m: m.name)

    # -- chat ------------------------------------------------------------------------

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions | None = None,
                    cancel: CancelToken | None = None, tools: Sequence[dict] | None = None) -> Iterator[Chunk]:
        if not messages:
            raise ValueError("there is nothing to send")
        if not model.strip():
            raise ValueError("no model selected")
        if cancel is not None and cancel.cancelled:
            return
        yield from threaded_stream(lambda inner: self._stream_blocking(messages, model, options, inner, tools),
                                   cancel, "cloud-stream")

    def _stream_blocking(self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions | None,
                         cancel: CancelToken, tools: Sequence[dict] | None = None) -> Iterator[Chunk]:
        opts = options or GenerationOptions()
        body: dict[str, Any] = {
            "model": model,
            "messages": [_wire(m) for m in messages],
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": opts.temperature,
        }
        if tools:
            body["tools"] = [{"type": "function", "function": dict(t)} for t in tools]
            body["tool_choice"] = "auto"
        if opts.num_predict is not None:
            body["max_tokens"] = opts.num_predict
        timeout = httpx.Timeout(connect=CONNECT_TIMEOUT, read=self.timeout_seconds, write=10.0, pool=CONNECT_TIMEOUT)
        try:
            with self._client.stream("POST", self.base_url + "/chat/completions", json=body,
                                     headers=self._headers, timeout=timeout) as response:
                withdraw = cancel.on_cancel(response.close)
                try:
                    yield from self._read_stream(response, cancel)
                finally:
                    withdraw()
        except (AuthError, RateLimitedError, ModelNotFoundError, ProviderProtocolError,
                ProviderUnavailableError, ProviderTimeoutError, NetworkError):
            raise
        except httpx.HTTPError as exc:
            if cancel.cancelled:
                return
            raise self._translate(exc) from exc
        except (OSError, ValueError) as exc:
            if cancel.cancelled:
                return
            raise ProviderProtocolError(exc.__class__.__name__) from exc

    def _read_stream(self, response: httpx.Response, cancel: CancelToken) -> Iterator[Chunk]:
        if response.status_code != 200:
            response.read()
            raise self._status_error(response)
        usage: Usage | None = None
        calls: dict[int, dict[str, str]] = {}  # tool calls arrive in pieces, keyed by index
        for line in response.iter_lines():
            if cancel.cancelled:
                return
            line = line.strip()
            if not line or line.startswith(":"):  # blank lines and sse comments (keep-alives)
                continue
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                yield Chunk(done=True, usage=usage, tool_calls=_finish_calls(calls))
                return
            try:
                obj = json.loads(payload)
            except json.JSONDecodeError as exc:
                raise ProviderProtocolError("an event of the reply was not json") from exc
            if not isinstance(obj, dict):
                raise ProviderProtocolError("an event of the reply was not an object")
            if "error" in obj:
                raise ProviderProtocolError("the service reported an error in the stream")
            if isinstance(obj.get("usage"), dict):
                u = obj["usage"]
                usage = Usage(int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
            for choice in obj.get("choices") or []:
                delta = choice.get("delta") if isinstance(choice, dict) else None
                text = delta.get("content") if isinstance(delta, dict) else None
                if text:
                    yield Chunk(text=str(text))
                for piece in (delta.get("tool_calls") or []) if isinstance(delta, dict) else []:
                    _add_call_piece(calls, piece)
        if not cancel.cancelled:
            raise ProviderProtocolError("the reply ended before it was complete")

    # -- helpers -----------------------------------------------------------------------

    @staticmethod
    def _translate(exc: httpx.HTTPError) -> Exception:
        detail = exc.__class__.__name__  # never the message: urls and headers can hold secrets
        if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
            return ProviderUnavailableError(f"the cloud service is not reachable ({detail})")
        if isinstance(exc, httpx.TimeoutException):
            return ProviderTimeoutError(detail)
        return NetworkError(detail)

    @staticmethod
    def _status_error(response: httpx.Response) -> Exception:
        code = response.status_code
        if code in (401, 403):
            return AuthError(f"cloud service answered {code}")
        if code == 404:
            return ModelNotFoundError("cloud service answered 404")
        if code == 429:
            return RateLimitedError("cloud service answered 429")
        if code in (500, 502, 503, 504):
            return ProviderUnavailableError(f"cloud service answered {code}")
        return ProviderProtocolError(f"cloud service answered {code}")
