"""the cloud provider and the privacy gate, against canned transports (no network)."""

import json
import threading
import time

import httpx
import pytest

from jarvis.ai.errors import (
    ModelNotFoundError,
    ProviderProtocolError,
    ProviderUnavailableError,
    RemoteProviderBlockedError,
)
from jarvis.ai.factory import CloudKeyMissingError, create_provider
from jarvis.ai.ollama import OllamaProvider
from jarvis.ai.openai_compat import OpenAICompatibleProvider
from jarvis.ai.types import AUTH, MODEL_MISSING, READY, UNREACHABLE, CancelToken, ChatMessage
from jarvis.core.config import Settings
from jarvis.core.errors import AuthError, RateLimitedError, classify
from jarvis.ui.text import is_clean

HELLO = [ChatMessage("user", "hello")]
KEY = "sk-test-0123456789abcdef0123"


def sse(*events):
    return "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events).encode()


def delta(text):
    return {"choices": [{"delta": {"content": text}}]}


GOOD = sse(delta("hel"), delta("lo"), {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}}, "[DONE]")


def provider(handler):
    return OpenAICompatibleProvider("https://api.example.com/v1", KEY, 5.0,
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))


def ok(body=GOOD):
    return lambda request: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


def test_streams_text_and_usage():
    chunks = list(provider(ok()).stream_chat(HELLO, "m"))
    assert "".join(c.text for c in chunks) == "hello"
    assert chunks[-1].done and chunks[-1].usage.completion_tokens == 2 and chunks[-1].usage.prompt_tokens == 9


def test_request_shape_and_key_header():
    seen = {}

    def handler(request):
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        return httpx.Response(200, content=GOOD)

    list(provider(handler).stream_chat(HELLO, "some/model"))
    assert seen["url"] == "https://api.example.com/v1/chat/completions"
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["model"] == "some/model" and seen["body"]["stream"] is True
    assert seen["body"]["messages"] == [{"role": "user", "content": "hello"}]


def test_keepalive_comments_and_blank_lines_are_ignored():
    body = b": ping\n\n" + GOOD
    assert "".join(c.text for c in provider(ok(body)).stream_chat(HELLO, "m")) == "hello"


@pytest.mark.parametrize(("status", "error"), [(401, AuthError), (403, AuthError), (429, RateLimitedError),
                                                 (404, ModelNotFoundError), (503, ProviderUnavailableError),
                                                 (418, ProviderProtocolError)])
def test_http_errors_map_to_friendly_errors(status, error):
    p = provider(lambda r: httpx.Response(status, json={"error": {"message": "secret " + KEY}}))
    with pytest.raises(error) as info:
        list(p.stream_chat(HELLO, "m"))
    assert KEY not in str(info.value) and KEY not in classify(info.value).detail
    assert is_clean(classify(info.value).user_message)


def test_a_cut_stream_and_bad_events_are_protocol_errors():
    with pytest.raises(ProviderProtocolError):
        list(provider(ok(sse(delta("x")))).stream_chat(HELLO, "m"))
    with pytest.raises(ProviderProtocolError):
        list(provider(ok(b"data: {nope\n\n")).stream_chat(HELLO, "m"))
    with pytest.raises(ProviderProtocolError):
        list(provider(ok(sse({"error": {"message": "x"}}))).stream_chat(HELLO, "m"))


def test_connection_failure_is_unavailable_and_hides_details():
    def boom(request):
        raise httpx.ConnectError("dial " + KEY)

    with pytest.raises(ProviderUnavailableError) as info:
        list(provider(boom).stream_chat(HELLO, "m"))
    assert KEY not in str(info.value)


def test_cancel_returns_at_once_while_the_server_is_silent():
    release = threading.Event()

    def slow(request):
        release.wait(5)
        return httpx.Response(200, content=GOOD)

    token = CancelToken()
    threading.Timer(0.2, token.cancel).start()
    start = time.monotonic()
    assert list(provider(slow).stream_chat(HELLO, "m", cancel=token)) == []
    assert time.monotonic() - start < 1.5
    release.set()


def test_empty_inputs_are_rejected():
    with pytest.raises(ValueError):
        list(provider(ok()).stream_chat([], "m"))
    with pytest.raises(ValueError):
        list(provider(ok()).stream_chat(HELLO, " "))


def test_an_empty_key_is_refused():
    with pytest.raises(AuthError):
        OpenAICompatibleProvider("https://x/v1", "  ")


def models(*ids):
    return lambda r: httpx.Response(200, json={"data": [{"id": i} for i in ids]})


def test_health_states():
    assert provider(models("a", "b")).health("a").state == READY
    assert provider(models("a", "b")).health("zzz").state == MODEL_MISSING
    assert provider(models()).health("a").state == READY  # an empty list proves nothing
    assert provider(lambda r: httpx.Response(401)).health("a").state == AUTH
    assert provider(lambda r: httpx.Response(503)).health("a").state == UNREACHABLE

    def boom(request):
        raise httpx.ConnectError("x")

    assert provider(boom).health("a").state == UNREACHABLE


# -- the privacy gate ----------------------------------------------------------------------


def settings(**ai):
    s = Settings()
    for key, value in ai.items():
        setattr(s.ai, key, value)
    return s


def test_default_is_groq_behind_the_privacy_gate():
    assert Settings().ai.provider == "cloud" and "groq" in Settings().ai.cloud_url
    assert Settings().ai.cloud_model == "openai/gpt-oss-20b" and Settings().ai.cloud_key_env == "GROQ_API_KEY"
    with pytest.raises(RemoteProviderBlockedError):
        create_provider(Settings())


def test_ollama_is_still_available_when_chosen():
    assert isinstance(create_provider(settings(provider="ollama")), OllamaProvider)


def test_cloud_is_blocked_until_allowed():
    with pytest.raises(RemoteProviderBlockedError):
        create_provider(settings(provider="cloud"))


def test_cloud_needs_a_key(monkeypatch):
    s = settings(provider="cloud")
    s.privacy.allow_cloud_providers = True
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(CloudKeyMissingError):
        create_provider(s)
    assert is_clean(CloudKeyMissingError.user_message)


def test_cloud_is_created_only_when_chosen_allowed_and_keyed(monkeypatch):
    s = settings(provider="cloud")
    s.privacy.allow_cloud_providers = True
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    made = create_provider(s)
    assert isinstance(made, OpenAICompatibleProvider)
    assert s.ai.active_model == s.ai.cloud_model
    made.close()


def test_a_remote_ollama_url_is_still_blocked_by_default():
    with pytest.raises(RemoteProviderBlockedError):
        create_provider(settings(provider="ollama", ollama_url="http://example.com:11434"))


def test_the_key_never_lands_in_settings(monkeypatch, tmp_path):
    from jarvis.core import config

    monkeypatch.setenv("GROQ_API_KEY", KEY)
    path = config.save(settings(provider="cloud"), tmp_path / "s.json")
    assert KEY not in path.read_text(encoding="utf-8")
