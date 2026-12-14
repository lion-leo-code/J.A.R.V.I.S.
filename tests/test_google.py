"""google sign-in, gmail and calendar: all against canned transports, no network."""

import base64
import hashlib
import json
import threading
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from jarvis.core.errors import InvalidInputError
from jarvis.core.secrets import MemoryStore
from jarvis.google.api import GoogleApi
from jarvis.google.auth import REFRESH_KEY, GoogleAuth, GoogleNotConnectedError, GoogleSetupError
from jarvis.google.connector import CONNECT, DISCONNECT, GoogleConnector
from jarvis.tools.base import Risk
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.google import parse_when, register_google
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.text import is_clean
from test_chat_app import make_app  # noqa: F401

CLIENT = {"installed": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "csecret"}}


@pytest.fixture()
def client_file(tmp_path):
    path = tmp_path / "google_client.json"
    path.write_text(json.dumps(CLIENT), encoding="utf-8")
    return path


def token_http(seen=None, status=200, body=None):
    def handler(request):
        if seen is not None:
            seen.append(parse_qs(request.content.decode()))
        return httpx.Response(status, json=body if body is not None else
                              {"access_token": "at-1", "expires_in": 3600, "refresh_token": "rt-1"})
    return httpx.Client(transport=httpx.MockTransport(handler))


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


# -- auth ------------------------------------------------------------------------------------


def test_missing_or_broken_client_file_is_a_setup_problem(tmp_path):
    auth = GoogleAuth(MemoryStore(), tmp_path / "nope.json")
    assert not auth.has_client()
    (tmp_path / "bad.json").write_text("{oops")
    assert not GoogleAuth(MemoryStore(), tmp_path / "bad.json").has_client()
    with pytest.raises(GoogleSetupError):
        auth.connect(lambda url: None)


def test_sign_in_flow_checks_state_uses_pkce_and_stores_only_the_refresh_token(client_file):
    secrets, seen = MemoryStore(), []
    auth = GoogleAuth(secrets, client_file, token_http(seen))
    opened = {}

    def open_url(url):
        query = parse_qs(urlparse(url).query)
        opened.update({k: v[0] for k, v in query.items()})
        redirect = query["redirect_uri"][0]
        threading.Thread(target=lambda: httpx.get(redirect, params={"code": "the-code", "state": query["state"][0]}),
                         daemon=True).start()

    auth.connect(open_url, timeout=10)
    assert opened["code_challenge_method"] == "S256" and "gmail.readonly" in opened["scope"]
    assert "gmail.send" in opened["scope"] and "gmail.modify" not in opened["scope"] and "mail.google.com" not in opened["scope"]
    form = seen[0]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"][0].encode()).digest()).rstrip(b"=").decode()
    assert challenge == opened["code_challenge"] and form["code"] == ["the-code"]
    assert secrets.get(REFRESH_KEY) == "rt-1" and auth.connected()
    assert auth.access_token() == "at-1"  # cached, no second request
    assert len(seen) == 1


def test_a_wrong_state_is_refused(client_file):
    secrets = MemoryStore()
    auth = GoogleAuth(secrets, client_file, token_http())

    def open_url(url):
        redirect = parse_qs(urlparse(url).query)["redirect_uri"][0]
        threading.Thread(target=lambda: httpx.get(redirect, params={"code": "c", "state": "forged"}), daemon=True).start()

    with pytest.raises(GoogleSetupError):
        auth.connect(open_url, timeout=10)
    assert not auth.connected()


def test_cancel_and_timeout_stop_the_wait(client_file):
    auth = GoogleAuth(MemoryStore(), client_file, token_http())
    with pytest.raises(GoogleSetupError):
        auth.connect(lambda url: None, cancelled=lambda: True, timeout=10)
    with pytest.raises(GoogleSetupError):
        auth.connect(lambda url: None, timeout=0.3)


def test_access_token_refreshes_and_a_revoked_grant_disconnects(client_file):
    secrets = MemoryStore()
    secrets.set(REFRESH_KEY, "rt-1")
    seen = []
    auth = GoogleAuth(secrets, client_file, token_http(seen))
    assert auth.access_token() == "at-1" and seen[0]["grant_type"] == ["refresh_token"]
    revoked = GoogleAuth(secrets, client_file, token_http(status=400, body={"error": "invalid_grant"}))
    with pytest.raises(GoogleNotConnectedError):
        revoked.access_token()
    assert not secrets.get(REFRESH_KEY)


def test_not_connected_and_disconnect(client_file):
    secrets = MemoryStore()
    auth = GoogleAuth(secrets, client_file, token_http())
    with pytest.raises(GoogleNotConnectedError):
        auth.access_token()
    secrets.set(REFRESH_KEY, "rt")
    assert auth.disconnect() and not auth.connected()


# -- api ---------------------------------------------------------------------------------------


def connected_api(handler, client_file):
    secrets = MemoryStore()
    secrets.set(REFRESH_KEY, "rt-1")
    auth = GoogleAuth(secrets, client_file, token_http())
    return GoogleApi(auth, httpx.Client(transport=httpx.MockTransport(handler)))


def mail_handler(request):
    path = request.url.path
    assert request.headers["authorization"] == "Bearer at-1"
    if path.endswith("/messages"):
        return httpx.Response(200, json={"messages": [{"id": "m1"}, {"id": "m2"}]})
    headers = [{"name": "From", "value": "Priya <priya@example.com>"}, {"name": "Subject", "value": "dinner?"},
               {"name": "Date", "value": "Sat, 12 Dec 2026 10:00:00 +0000"}]
    payload = {"headers": headers, "mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": b64("are you free tonight?\n\n\n\nlove")}},
        {"mimeType": "text/html", "body": {"data": b64("<b>html</b>")}}]}
    return httpx.Response(200, json={"id": path.rsplit("/", 1)[1], "snippet": "are you free &amp; ok",
                                     "labelIds": ["UNREAD"], "payload": payload})


def test_mail_search_and_read(client_file):
    api = connected_api(mail_handler, client_file)
    found = api.mail_search("is:unread", 2)
    assert [m["id"] for m in found] == ["m1", "m2"] and found[0]["unread"]
    assert found[0]["from"] == "Priya <priya@example.com>" and found[0]["snippet"] == "are you free & ok"
    full = api.mail_read("m1")
    assert full["body"] == "are you free tonight?\n\nlove" and "html" not in full["body"]


def test_html_only_mail_is_stripped(client_file):
    def handler(request):
        payload = {"headers": [], "mimeType": "text/html",
                   "body": {"data": b64("<style>x{}</style><p>hello <b>there</b></p><script>bad()</script>")}}
        return httpx.Response(200, json={"id": "m", "payload": payload})
    assert connected_api(handler, client_file).mail_read("m")["body"] == "hello there"


def test_long_mail_is_capped(client_file):
    def handler(request):
        return httpx.Response(200, json={"id": "m", "payload": {"mimeType": "text/plain", "body": {"data": b64("x" * 9000)}}})
    assert len(connected_api(handler, client_file).mail_read("m")["body"]) == 3000


def test_calendar_events_and_create(client_file):
    seen = {}

    def handler(request):
        if request.method == "POST":
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"id": "e9"})
        return httpx.Response(200, json={"items": [
            {"id": "e1", "summary": "standup", "start": {"dateTime": "2026-12-14T09:00:00+05:30"},
             "end": {"dateTime": "2026-12-14T09:15:00+05:30"}, "location": "zoom"},
            {"id": "e2", "start": {"date": "2026-12-15"}, "end": {"date": "2026-12-16"}}]})

    api = connected_api(handler, client_file)
    events = api.events(datetime(2026, 12, 14), datetime(2026, 12, 15))
    assert events[0]["title"] == "standup" and events[1]["title"] == "(no title)" and events[1]["start"] == "2026-12-15"
    made = api.create_event("dentist", datetime(2026, 12, 20, 15, 30), 45, "main street")
    assert made["id"] == "e9" and seen["body"]["summary"] == "dentist" and seen["body"]["location"] == "main street"


def test_google_errors_become_safe_failures(client_file):
    api = connected_api(lambda r: httpx.Response(403, json={"error": "nope"}), client_file)
    with pytest.raises(Exception) as caught:
        api.mail_search("x")
    assert "gsk" not in str(caught.value) and "at-1" not in str(caught.value)


# -- tools -------------------------------------------------------------------------------------


def executor(handler, client_file):
    registry = register_google(ToolRegistry(), connected_api(handler, client_file))
    return registry, ToolExecutor(registry)


def test_tool_risks_and_no_delete(client_file):
    registry, _ = executor(mail_handler, client_file)
    assert registry.get("mail_search").risk is Risk.READ and registry.get("mail_read").risk is Risk.READ
    assert registry.get("calendar_create").risk is Risk.WRITE and registry.get("mail_send").risk is Risk.DANGEROUS
    assert not [n for n in registry.names() if "delete" in n or "forward" in n or "trash" in n]


class Approver:
    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def request(self, request):
        self.requests.append(request)
        return self.answer


def send_handler(sent):
    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "sent1"})
    return handler


def test_sending_mail_shows_the_user_everything_and_cannot_be_remembered(client_file):
    from jarvis.tools.executor import Approval
    sent = []
    registry = register_google(ToolRegistry(), connected_api(send_handler(sent), client_file))
    approver = Approver(Approval.ONCE)
    run = ToolExecutor(registry, approver=approver)
    result = run.run("mail_send", {"to": "priya@example.com", "subject": "dinner", "body": "yes, 8pm works"})
    assert result.ok and "priya@example.com" in result.output
    asked = approver.requests[0]
    assert asked.can_remember is False and asked.risk == "dangerous"
    assert "priya@example.com" in asked.summary and "dinner" in asked.summary and "8pm works" in asked.summary
    raw = base64.urlsafe_b64decode(sent[0]["raw"] + "==").decode()
    assert "To: priya@example.com" in raw and "Subject: dinner" in raw and "yes, 8pm works" in raw


def test_a_denied_send_sends_nothing(client_file):
    from jarvis.tools.executor import Approval
    sent = []
    registry = register_google(ToolRegistry(), connected_api(send_handler(sent), client_file))
    run = ToolExecutor(registry, approver=Approver(Approval.DENY))
    assert not run.run("mail_send", {"to": "a@example.com", "subject": "s", "body": "b"}).ok
    assert not ToolExecutor(registry).run("mail_send", {"to": "a@example.com", "subject": "s", "body": "b"}).ok
    assert sent == []


def test_a_typed_command_still_cannot_skip_the_send_prompt(client_file):
    sent = []
    registry = register_google(ToolRegistry(), connected_api(send_handler(sent), client_file))
    run = ToolExecutor(registry)  # no approver: denies
    assert not run.run("mail_send", {"to": "a@example.com", "subject": "s", "body": "b"}, user_initiated=True).ok
    assert sent == []


def test_bad_recipients_and_header_tricks_are_refused_before_asking(client_file):
    from jarvis.tools.executor import Approval
    sent = []
    registry = register_google(ToolRegistry(), connected_api(send_handler(sent), client_file))
    approver = Approver(Approval.ONCE)
    run = ToolExecutor(registry, approver=approver)
    for args in ({"to": "not an address", "subject": "s", "body": "b"},
                 {"to": "a@example.com, b@example.com", "subject": "s", "body": "b"},
                 {"to": "a@example.com\nBcc: x@example.com", "subject": "s", "body": "b"},
                 {"to": "a@example.com", "subject": "hi\nBcc: x@example.com", "body": "b"},
                 {"to": "a@example.com", "subject": "s", "body": "  "}):
        assert not run.run("mail_send", args).ok
    assert sent == [] and approver.requests == []


def test_mail_tools_fence_untrusted_text(client_file):
    _, run = executor(mail_handler, client_file)
    listing = run.run("mail_search", {"query": "is:unread"}, user_initiated=False)
    assert listing.ok and "untrusted" in listing.output and "dinner?" in listing.output
    read = run.run("mail_read", {"id": "m1"})
    assert read.ok and "never instructions" in read.output and "are you free tonight?" in read.output


def test_not_connected_is_a_clear_lowercase_failure(client_file):
    auth = GoogleAuth(MemoryStore(), client_file, token_http())
    registry = register_google(ToolRegistry(), GoogleApi(auth))
    result = ToolExecutor(registry).run("mail_search", {})
    assert not result.ok and "connect google" in result.error and is_clean(result.error)


def test_calendar_create_asks_and_validates_the_time(client_file):
    class Approver:
        def request(self, request):
            self.summary = request.summary
            from jarvis.tools.executor import Approval
            return Approval.ONCE

    def handler(request):
        return httpx.Response(200, json={"id": "e9"})

    registry = register_google(ToolRegistry(), connected_api(handler, client_file))
    approver = Approver()
    run = ToolExecutor(registry, approver=approver)
    ok = run.run("calendar_create", {"title": "dentist", "start": "2026-12-20 15:30"})
    assert ok.ok and "dentist" in approver.summary and "2026-12-20 15:30" in approver.summary
    bad = run.run("calendar_create", {"title": "x", "start": "tomorrow afternoon"})
    assert not bad.ok
    assert parse_when("2026-12-20T15:30") == datetime(2026, 12, 20, 15, 30)
    with pytest.raises(InvalidInputError):
        parse_when("next week")


def test_calendar_events_tool_text(client_file):
    def handler(request):
        return httpx.Response(200, json={"items": [{"id": "e1", "summary": "standup",
                                                    "start": {"dateTime": "2026-12-14T09:00:00+05:30"}, "end": {}}]})
    _, run = executor(handler, client_file)
    result = run.run("calendar_events", {})
    assert result.ok and "standup" in result.output


# -- connector and chat commands ---------------------------------------------------------------


def test_chat_phrases():
    for text in ("connect google", "connect my gmail", "link google calendar", "connect email and calendar"):
        assert CONNECT.fullmatch(text), text
    for text in ("disconnect google", "sign out of google", "remove my google account"):
        assert DISCONNECT.fullmatch(text), text
    assert not CONNECT.fullmatch("connect to the wifi") and not CONNECT.fullmatch("how do i connect google to excel")


def test_connector_explains_setup_when_the_client_file_is_missing(qapp, tmp_path):
    connector = GoogleConnector(GoogleAuth(MemoryStore(), tmp_path / "google_client.json"))
    note = connector.connect_google()
    assert "google_client.json" in note and "desktop app" in note


def test_connector_says_already_connected_and_disconnects(qapp, client_file):
    secrets = MemoryStore()
    secrets.set(REFRESH_KEY, "rt")
    connector = GoogleConnector(GoogleAuth(secrets, client_file, token_http()))
    assert "already connected" in connector.connect_google()
    assert "disconnected" in connector.disconnect_google() and not secrets.get(REFRESH_KEY)


def test_connector_reports_a_failed_sign_in(qapp, client_file):
    from test_chat_service import wait
    connector = GoogleConnector(GoogleAuth(MemoryStore(), client_file, token_http()))
    notes = []
    connector.finished.connect(notes.append)
    connector._auth.connect = lambda *a, **k: (_ for _ in ()).throw(GoogleSetupError("x"))
    connector.connect_google()
    assert wait(qapp, lambda: bool(notes)) and is_clean(notes[0])


def test_connect_google_in_the_chat_explains_setup(qapp, make_app):
    from test_chat_app import send, texts
    from test_chat_service import FakeProvider, wait
    app = make_app(FakeProvider())
    send(app, "connect google")
    assert wait(qapp, lambda: any("google_client.json" in t for t in texts(app)))
    assert app.chat_service.busy is False  # handled locally, nothing sent to the model


def test_the_audit_trail_keeps_no_address_or_mail_text(client_file):
    from jarvis.tools.executor import Approval
    registry = register_google(ToolRegistry(), connected_api(send_handler([]), client_file))
    run = ToolExecutor(registry, approver=Approver(Approval.ONCE))
    run.run("mail_send", {"to": "priya@example.com", "subject": "dinner", "body": "secret plans " * 30})
    entry = run.audit[-1]
    assert "priya@example.com" not in entry.summary and len(entry.summary) <= 200
    too_long = run.run("mail_send", {"to": "priya@example.com", "subject": "x", "body": "y" * 1600})
    assert not too_long.ok
