"""gmail and calendar over plain https. mail can be read and sent (jarvis cannot delete or change it),
and events can be listed or added to the calendar. everything that comes back from google is
returned as short plain text; email text is untrusted data and is capped."""

from __future__ import annotations

import base64
import html
import re
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr

import httpx

from jarvis.core.errors import ErrorCategory, JarvisError, RateLimitedError
from jarvis.core.lazyhttp import LazyClient
from jarvis.google.auth import GoogleAuth

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
MAX_BODY = 3000
MAX_RESULTS = 15


class GoogleApiError(JarvisError):
    code = "google.api"
    category = ErrorCategory.TRANSIENT
    user_message = "google did not answer that request. try again."


class GoogleApi:
    def __init__(self, auth: GoogleAuth, http: httpx.Client | None = None) -> None:
        self._auth = auth
        self._http = http or LazyClient(lambda: httpx.Client(timeout=15.0))

    def _call(self, method: str, url: str, **kwargs) -> dict:
        headers = {"Authorization": f"Bearer {self._auth.access_token()}"}
        try:
            response = self._http.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise GoogleApiError("network error") from exc
        if response.status_code == 429:
            raise RateLimitedError("google rate limit")
        if response.status_code in (401, 403):
            raise GoogleApiError(f"google refused the request ({response.status_code}); the api may be switched off "
                                 "for your project, or this sign-in lacks permission: say disconnect google, then connect google")
        if response.status_code >= 400:
            raise GoogleApiError(f"status {response.status_code}")
        try:
            return response.json() if response.content else {}
        except ValueError as exc:
            raise GoogleApiError("reply was not json") from exc

    # -- gmail -------------------------------------------------------------------------

    def mail_search(self, query: str, limit: int = 5) -> list[dict]:
        limit = max(1, min(MAX_RESULTS, limit))
        listing = self._call("GET", f"{GMAIL}/messages", params={"q": query, "maxResults": limit})
        out = []
        for ref in listing.get("messages", [])[:limit]:
            msg = self._call("GET", f"{GMAIL}/messages/{ref['id']}", params=[
                ("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject"),
                ("metadataHeaders", "Date")])
            out.append(_summary(msg))
        return out

    def mail_read(self, message_id: str) -> dict:
        msg = self._call("GET", f"{GMAIL}/messages/{message_id}", params={"format": "full"})
        info = _summary(msg)
        info["body"] = _body(msg.get("payload", {}))[:MAX_BODY]
        return info

    def mail_send(self, to: str, subject: str, body: str) -> str:
        """send a plain-text email from the user's own account. returns the new message id."""
        message = EmailMessage()
        message["To"], message["Subject"] = to, subject
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        return str(self._call("POST", f"{GMAIL}/messages/send", json={"raw": raw}).get("id", ""))

    # -- calendar ----------------------------------------------------------------------

    def events(self, start: datetime, end: datetime, limit: int = 10) -> list[dict]:
        data = self._call("GET", CALENDAR, params={
            "timeMin": _iso(start), "timeMax": _iso(end), "singleEvents": "true", "orderBy": "startTime",
            "maxResults": max(1, min(MAX_RESULTS * 2, limit))})
        return [{"id": e.get("id", ""), "title": e.get("summary", "(no title)"),
                 "start": e.get("start", {}).get("dateTime") or e.get("start", {}).get("date", ""),
                 "end": e.get("end", {}).get("dateTime") or e.get("end", {}).get("date", ""),
                 "where": e.get("location", "")} for e in data.get("items", [])]

    def create_event(self, title: str, start: datetime, minutes: int = 60, where: str = "") -> dict:
        end = start + timedelta(minutes=max(5, min(24 * 60, minutes)))
        body = {"summary": title, "start": {"dateTime": _iso(start)}, "end": {"dateTime": _iso(end)}}
        if where:
            body["location"] = where
        made = self._call("POST", CALENDAR, json=body)
        return {"id": made.get("id", ""), "title": title, "start": _iso(start), "end": _iso(end)}


def _iso(moment: datetime) -> str:
    return moment.astimezone().isoformat() if moment.tzinfo is None else moment.isoformat()


def _summary(msg: dict) -> dict:
    headers = {h.get("name", "").lower(): h.get("value", "") for h in msg.get("payload", {}).get("headers", [])}
    name, address = parseaddr(headers.get("from", ""))
    return {"id": msg.get("id", ""), "from": f"{name} <{address}>" if name else address,
            "subject": headers.get("subject", "(no subject)"), "date": headers.get("date", ""),
            "snippet": html.unescape(msg.get("snippet", ""))[:200], "unread": "UNREAD" in msg.get("labelIds", [])}


def _decode(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    except ValueError:
        return ""


def _body(payload: dict) -> str:
    """the plain-text body: text/plain if there is one, otherwise the html with its tags removed."""
    plain, rich = [], []

    def walk(part: dict) -> None:
        mime, data = part.get("mimeType", ""), part.get("body", {}).get("data", "")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            rich.append(_decode(data))
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    text = "\n".join(plain) or re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", "\n".join(rich)))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", html.unescape(text))).strip()
