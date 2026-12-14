"""google sign-in for gmail and calendar, with no google library: the standard "installed app"
flow (browser consent, loopback redirect, pkce). only the refresh token is kept, in the windows
credential manager; the short-lived access token stays in memory. the client file is the one
google gives you when you create a desktop oauth client."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets as _random
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from jarvis.core.errors import ErrorCategory, JarvisError
from jarvis.core.lazyhttp import LazyClient
from jarvis.core.secrets import SecretStore

SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",  # read mail
    "https://www.googleapis.com/auth/gmail.send",  # send mail (every send asks the user first); no delete or modify
    "https://www.googleapis.com/auth/calendar.events",
)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REFRESH_KEY = "google_refresh_token"
CONNECT_TIMEOUT = 180.0
PAGE = (b"<html><body style='font-family:sans-serif;background:#030712;color:#f2f8ff;padding:3em'>"
        b"<h3>jarvis is connected to google.</h3><p>you can close this tab.</p></body></html>")


class GoogleNotConnectedError(JarvisError):
    code = "google.not_connected"
    category = ErrorCategory.ENVIRONMENT
    user_message = "google is not connected. say connect google."


class GoogleSetupError(JarvisError):
    code = "google.setup"
    category = ErrorCategory.ENVIRONMENT
    user_message = "google sign-in could not be completed."


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class GoogleAuth:
    def __init__(self, secrets: SecretStore, client_file: Path, http: httpx.Client | None = None) -> None:
        self._secrets = secrets
        self._client_file = client_file
        self._http = http or LazyClient(lambda: httpx.Client(timeout=15.0))
        self._token = ""
        self._expires = 0.0
        self._lock = threading.Lock()

    @property
    def client_file(self) -> Path:
        return self._client_file

    def has_client(self) -> bool:
        try:
            self._client()
        except GoogleSetupError:
            return False
        return True

    def connected(self) -> bool:
        return bool(self._secrets.get(REFRESH_KEY))

    def _client(self) -> tuple[str, str]:
        try:
            data = json.loads(self._client_file.read_text(encoding="utf-8"))
            block = data.get("installed") or data.get("web") or {}
            return str(block["client_id"]), str(block.get("client_secret", ""))
        except (OSError, ValueError, KeyError, AttributeError) as exc:
            raise GoogleSetupError(f"client file unusable: {exc.__class__.__name__}") from exc

    # -- sign in -----------------------------------------------------------------------

    def connect(self, open_url: Callable[[str], object], cancelled: Callable[[], bool] = lambda: False,
                timeout: float = CONNECT_TIMEOUT) -> None:
        """open the consent page and wait for google to send the user back. blocks (worker thread)."""
        client_id, client_secret = self._client()
        verifier = _b64(_random.token_bytes(48))
        state = _b64(_random.token_bytes(16))
        result: dict[str, str] = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                query = parse_qs(urlparse(self.path).query)
                if "code" in query or "error" in query:
                    result.update({k: v[0] for k, v in query.items()})
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(PAGE)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *args):  # nothing is logged: the url carries the code
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        server.timeout = 0.25
        redirect = f"http://127.0.0.1:{server.server_port}"
        try:
            open_url(AUTH_URL + "?" + urlencode({
                "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
                "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
                "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
            }))
            deadline = time.monotonic() + timeout
            while not result and time.monotonic() < deadline and not cancelled():
                server.handle_request()
        finally:
            server.server_close()
        if not result:
            raise GoogleSetupError("sign-in timed out or was cancelled")
        if result.get("error") or result.get("state") != state or not result.get("code"):
            raise GoogleSetupError("google refused the sign-in")
        data = self._post({"code": result["code"], "client_id": client_id, "client_secret": client_secret,
                           "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
        refresh = data.get("refresh_token")
        if not refresh:
            raise GoogleSetupError("google did not return a refresh token")
        self._secrets.set(REFRESH_KEY, str(refresh))
        self._remember(data)

    def disconnect(self) -> bool:
        with self._lock:
            self._token, self._expires = "", 0.0
        return self._secrets.delete(REFRESH_KEY)

    # -- tokens ------------------------------------------------------------------------

    def access_token(self) -> str:
        with self._lock:
            if self._token and time.time() < self._expires - 60:
                return self._token
        refresh = self._secrets.get(REFRESH_KEY)
        if not refresh:
            raise GoogleNotConnectedError()
        client_id, client_secret = self._client()
        data = self._post({"refresh_token": refresh, "client_id": client_id, "client_secret": client_secret,
                           "grant_type": "refresh_token"}, revoked_means_disconnected=True)
        self._remember(data)
        return self._token

    def _remember(self, data: dict) -> None:
        with self._lock:
            self._token = str(data.get("access_token", ""))
            self._expires = time.time() + float(data.get("expires_in", 0) or 0)

    def _post(self, form: dict, revoked_means_disconnected: bool = False) -> dict:
        try:
            response = self._http.post(TOKEN_URL, data=form)
        except httpx.HTTPError as exc:
            raise GoogleSetupError("could not reach google") from exc
        if response.status_code in (400, 401) and revoked_means_disconnected:
            self._secrets.delete(REFRESH_KEY)  # revoked or expired: sign in again
            raise GoogleNotConnectedError("refresh token rejected")
        if response.status_code != 200:
            raise GoogleSetupError(f"token request failed with status {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise GoogleSetupError("token reply was not json") from exc
