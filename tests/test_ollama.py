"""the ollama provider, against a small fake ollama server and against canned transports."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from jarvis.ai.errors import (
    ModelNotFoundError,
    ProviderProtocolError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RemoteProviderBlockedError,
)
from jarvis.ai.ollama import OllamaProvider, is_local_url
from jarvis.ai.types import CancelToken, ChatMessage, GenerationOptions
from jarvis.core.errors import ErrorCategory, classify

HELLO = [ChatMessage("user", "hello")]


def lines(*objs, raw=()):
    return [json.dumps(o) for o in objs] + list(raw)


def reply(*words, extra=None):
    out = [{"message": {"role": "assistant", "content": w}, "done": False} for w in words]
    out.append({"message": {"role": "assistant", "content": ""}, "done": True, "prompt_eval_count": 12,
                "eval_count": len(words), "total_duration": 2_500_000_000, **(extra or {})})
    return out


# -- a real (fake) server ----------------------------------------------------------------


class FakeOllama:
    def __init__(self):
        self.models = [{"name": "llama3.2:3b", "size": 2_000_000_000,
                        "details": {"parameter_size": "3.2B", "quantization_level": "Q4_K_M"}}]
        self.script = reply("hel", "lo")
        self.delay = 0.0  # seconds between lines
        self.pre_delay = 0.0  # before the first line
        self.header_delay = 0.0  # before even the headers (real ollama while it loads a model)
        self.requests = []
        self.status = 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/api/version":
                    self._send(200, {"version": "0.5.1"})
                elif self.path == "/api/tags":
                    self._send(200, {"models": outer.models})
                else:
                    self._send(404, {"error": "no"})

            def do_POST(self):
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(size))
                outer.requests.append(body)
                if outer.status != 200:
                    self._send(outer.status, {"error": f"model '{body['model']}' not found"})
                    return
                time.sleep(outer.header_delay)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                time.sleep(outer.pre_delay)
                try:
                    for obj in outer.script:
                        data = (json.dumps(obj) + "\n").encode()
                        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                        self.wfile.flush()
                        time.sleep(outer.delay)
                    self.wfile.write(b"0\r\n\r\n")
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):  # aborted connections are expected here
                pass

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def server():
    s = FakeOllama()
    yield s
    s.stop()


@pytest.fixture()
def provider(server):
    p = OllamaProvider(server.url, timeout_seconds=5)
    yield p
    p.close()


def test_streams_a_reply_piece_by_piece(provider):
    chunks = list(provider.stream_chat(HELLO, "llama3.2:3b"))
    assert "".join(c.text for c in chunks) == "hello"
    assert [c.done for c in chunks] == [False, False, True]
    usage = chunks[-1].usage
    assert (usage.prompt_tokens, usage.completion_tokens, usage.seconds) == (12, 2, 2.5)


def test_sends_the_model_messages_and_options(provider, server):
    msgs = [ChatMessage("system", "be brief"), ChatMessage("user", "Hello")]
    list(provider.stream_chat(msgs, "llama3.2:3b", GenerationOptions(temperature=0.2, num_ctx=2048, num_predict=64)))
    sent = server.requests[0]
    assert sent["model"] == "llama3.2:3b" and sent["stream"] is True
    assert sent["messages"] == [{"role": "system", "content": "be brief"}, {"role": "user", "content": "Hello"}]
    assert sent["options"] == {"temperature": 0.2, "num_ctx": 2048, "num_predict": 64}


def test_num_predict_is_omitted_by_default(provider, server):
    list(provider.stream_chat(HELLO, "m"))
    assert "num_predict" not in server.requests[0]["options"]


def test_tokens_arrive_before_the_reply_is_finished(provider, server):
    server.script = reply("a", "b", "c", "d")
    server.delay = 0.15
    started = time.monotonic()
    first = next(iter(provider.stream_chat(HELLO, "m")))
    assert first.text == "a" and time.monotonic() - started < 0.45  # not buffered until the end


def test_health_ready(provider):
    status = provider.health("llama3.2:3b")
    assert status.ready and status.version == "0.5.1" and status.models == ("llama3.2:3b",)


def test_health_matches_latest_tag(provider, server):
    server.models = [{"name": "tiny:latest"}]
    assert provider.health("tiny").ready


def test_health_model_missing(provider):
    status = provider.health("not-installed:7b")
    assert status.state == "model_missing" and not status.ready and status.models == ("llama3.2:3b",)


def test_list_models(provider, server):
    server.models.append({"name": "another:1b"})
    models = provider.list_models()
    assert [m.name for m in models] == ["another:1b", "llama3.2:3b"]
    big = next(m for m in models if m.name == "llama3.2:3b")
    assert (big.size_bytes, big.parameter_size, big.quantization) == (2_000_000_000, "3.2B", "Q4_K_M")


def test_nothing_listening_health_is_unreachable():
    p = OllamaProvider("http://127.0.0.1:9", timeout_seconds=2)  # the discard port: refused
    status = p.health("m")
    assert status.state == "unreachable" and not status.ready
    p.close()


def test_nothing_listening_chat_raises_a_friendly_error():
    p = OllamaProvider("http://127.0.0.1:9", timeout_seconds=2)
    with pytest.raises(ProviderUnavailableError) as info:
        list(p.stream_chat(HELLO, "m"))
    assert classify(info.value).category is ErrorCategory.ENVIRONMENT
    assert "ollama" not in classify(info.value).user_message  # safe generic text
    p.close()


def test_unknown_model_is_a_clear_error(provider, server):
    server.status = 404
    with pytest.raises(ModelNotFoundError):
        list(provider.stream_chat(HELLO, "nope:1b"))


def test_slow_model_times_out(server):
    server.pre_delay = 1.5
    p = OllamaProvider(server.url, timeout_seconds=0.4)
    with pytest.raises(ProviderTimeoutError) as info:
        list(p.stream_chat(HELLO, "m"))
    assert classify(info.value).category is ErrorCategory.TRANSIENT
    p.close()


def test_cancel_stops_a_stream_quickly(provider, server):
    server.script = reply(*[f"w{i}" for i in range(50)])
    server.delay = 0.1
    token, seen = CancelToken(), []
    started = time.monotonic()
    for chunk in provider.stream_chat(HELLO, "m", cancel=token):
        seen.append(chunk.text)
        if len(seen) == 3:
            token.cancel()
    assert 3 <= len(seen) <= 5 and time.monotonic() - started < 1.5
    assert not any(c == "" for c in seen)  # no done chunk after a cancel


def test_cancel_from_another_thread_unblocks_a_waiting_read(server):
    server.pre_delay = 3.0  # model "loading"
    p = OllamaProvider(server.url, timeout_seconds=10)
    token = CancelToken()
    threading.Timer(0.3, token.cancel).start()
    started = time.monotonic()
    assert list(p.stream_chat(HELLO, "m", cancel=token)) == []
    assert time.monotonic() - started < 1.5
    p.close()


def test_cancel_works_even_before_the_server_has_sent_headers(server):
    server.header_delay = 3.0  # ollama sends nothing at all while it loads a model
    p = OllamaProvider(server.url, timeout_seconds=10)
    token = CancelToken()
    threading.Timer(0.3, token.cancel).start()
    started = time.monotonic()
    assert list(p.stream_chat(HELLO, "m", cancel=token)) == []
    assert time.monotonic() - started < 1.5
    p.close()


def test_stopping_early_releases_the_worker(provider, server):
    server.script = reply(*[f"w{i}" for i in range(40)])
    server.delay = 0.05
    stream = provider.stream_chat(HELLO, "m")
    assert next(stream).text == "w0"
    stream.close()  # the caller walks away without cancelling
    time.sleep(0.3)
    assert not any(t.name == "ollama-stream" and t.is_alive() for t in threading.enumerate())


def test_errors_cross_the_thread_boundary_intact(server):
    server.status = 404
    p = OllamaProvider(server.url)
    with pytest.raises(ModelNotFoundError):
        list(p.stream_chat(HELLO, "nope"))
    p.close()


def test_already_cancelled_sends_nothing(provider, server):
    token = CancelToken()
    token.cancel()
    assert list(provider.stream_chat(HELLO, "m", cancel=token)) == []
    assert server.requests == []


def test_a_truncated_stream_is_an_error(provider, server):
    server.script = reply("part")[:1]  # no done line
    with pytest.raises(ProviderProtocolError):
        list(provider.stream_chat(HELLO, "m"))


def test_empty_inputs_are_rejected_before_any_request(provider, server):
    with pytest.raises(ValueError):
        list(provider.stream_chat([], "m"))
    with pytest.raises(ValueError):
        list(provider.stream_chat(HELLO, "  "))
    assert server.requests == []


# -- canned transports (odd responses) ----------------------------------------------------------


def provider_for(handler):
    return OllamaProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))


def ndjson(body_lines, status=200):
    return httpx.Response(status, content=("\n".join(body_lines) + "\n").encode())


def test_blank_lines_are_ignored():
    p = provider_for(lambda r: ndjson(["", *lines(*reply("hi")), ""]))
    assert "".join(c.text for c in p.stream_chat(HELLO, "m")) == "hi"


def test_malformed_json_is_a_protocol_error():
    p = provider_for(lambda r: ndjson(["{not json"]))
    with pytest.raises(ProviderProtocolError):
        list(p.stream_chat(HELLO, "m"))


def test_non_object_line_is_a_protocol_error():
    p = provider_for(lambda r: ndjson(["[1, 2]"]))
    with pytest.raises(ProviderProtocolError):
        list(p.stream_chat(HELLO, "m"))


def test_error_line_in_the_stream():
    p = provider_for(lambda r: ndjson(lines({"error": "model 'x' not found"})))
    with pytest.raises(ModelNotFoundError):
        list(p.stream_chat(HELLO, "x"))
    p = provider_for(lambda r: ndjson(lines({"error": "out of memory"})))
    with pytest.raises(ProviderProtocolError) as info:
        list(p.stream_chat(HELLO, "x"))
    assert "out of memory" not in classify(info.value).user_message


@pytest.mark.parametrize(("status", "error"), [(503, ProviderUnavailableError), (500, ProviderProtocolError),
                                               (404, ModelNotFoundError)])
def test_http_status_errors(status, error):
    p = provider_for(lambda r: httpx.Response(status, json={"error": "boom"}))
    with pytest.raises(error):
        list(p.stream_chat(HELLO, "m"))


def test_health_survives_garbage():
    p = provider_for(lambda r: httpx.Response(200, content=b"<html>"))
    assert p.health("m").state == "error"
    p = provider_for(lambda r: httpx.Response(500))
    assert p.health("m").state == "error"


def test_models_with_missing_fields_are_skipped():
    p = provider_for(lambda r: httpx.Response(200, json={"models": [{"name": "ok"}, {"size": 1}, "junk"]}))
    assert [m.name for m in p.list_models()] == ["ok"]


def test_missing_usage_numbers_default_to_zero():
    p = provider_for(lambda r: ndjson(lines({"message": {"content": "x"}, "done": True})))
    last = list(p.stream_chat(HELLO, "m"))[-1]
    assert last.done and last.usage.total_tokens == 0


# -- privacy --------------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434",
                                 "http://127.5.5.5:1"])
def test_loopback_urls_are_local(url):
    assert is_local_url(url)
    OllamaProvider(url).close()


@pytest.mark.parametrize("url", ["http://192.168.1.20:11434", "https://api.example.com", "http://10.0.0.2:11434",
                                 "http://localhost.evil.com:80"])
def test_non_local_urls_are_blocked_by_default(url):
    assert not is_local_url(url)
    with pytest.raises(RemoteProviderBlockedError) as info:
        OllamaProvider(url)
    assert classify(info.value).category is ErrorCategory.PERMISSION


def test_remote_is_possible_only_when_explicitly_allowed():
    OllamaProvider("http://192.168.1.20:11434", allow_remote=True).close()


# -- keep-alive and warm-up ---------------------------------------------------------------


def _mock(handler, **kw):
    return OllamaProvider(client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


def test_chat_asks_ollama_to_keep_the_model_loaded():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content="\n".join(lines(*reply("hi"))).encode())

    list(_mock(handler, keep_alive="10m").stream_chat(HELLO, "llama3.2:3b"))
    assert seen["body"]["keep_alive"] == "10m"


def test_warm_up_loads_the_model_without_generating():
    seen = {}

    def handler(request):
        seen["url"], seen["body"] = request.url.path, json.loads(request.content)
        return httpx.Response(200, json={"done": True})

    assert _mock(handler).warm_up("llama3.2:3b") is True
    assert seen["url"] == "/api/generate"
    assert seen["body"] == {"model": "llama3.2:3b", "keep_alive": "30m"}


def test_warm_up_never_raises():
    def boom(request):
        raise httpx.ConnectError("x")

    assert _mock(boom).warm_up("m") is False
    assert _mock(lambda r: httpx.Response(404, json={"error": "not found"})).warm_up("m") is False
    assert _mock(boom).warm_up("  ") is False
