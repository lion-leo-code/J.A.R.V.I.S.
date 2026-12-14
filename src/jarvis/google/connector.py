"""connects google from the chat ("connect google"): runs the browser sign-in on a worker thread
and reports back with one plain-text note. the worker holds no reference to the qt object that
started it, so closing jarvis mid-sign-in is safe."""

from __future__ import annotations

import re
import threading
import webbrowser
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal

from jarvis.core.errors import JarvisError
from jarvis.google.auth import GoogleAuth

CONNECT = re.compile(r"(?:connect|link|sign in to|log in to|set up|setup) (?:to )?(?:my )?(?:google|gmail|google calendar|"
                     r"google account|gmail and (?:google )?calendar|email and calendar)")
DISCONNECT = re.compile(r"(?:disconnect|unlink|sign out of|log out of|remove|forget) (?:my )?(?:google|gmail|google calendar|"
                        r"google account)(?: access| account)?")

NOTE_CONNECTED = "google is connected. i can read your mail and calendar, and send mail or add events once you approve each one."
NOTE_DISCONNECTED = "google is disconnected and its sign-in was removed from this computer."
NOTE_WAITING = "opening google in your browser. approve access there, then come back."
NOTE_ALREADY = "google is already connected. say disconnect google to remove it."
NOTE_FAILED = "google sign-in did not finish. say connect google to try again."
NOTE_SETUP = (
    "one-time setup: in console.cloud.google.com create a project, enable the gmail api and google calendar api, "
    "configure the oauth consent screen (add yourself as a test user), then create an oauth client id of type "
    "desktop app and download its json. save that file as {path} and say connect google again."
)


def _run(auth: GoogleAuth, finished_emit: Callable[[str], None], cancel: threading.Event) -> None:
    try:
        auth.connect(webbrowser.open, cancel.is_set)
        note = NOTE_CONNECTED
    except JarvisError as exc:
        note = exc.user_message or NOTE_FAILED
    except Exception:  # noqa: BLE001 - the reason is not shown; the user can simply try again
        note = NOTE_FAILED
    finished_emit(note)


class GoogleConnector(QObject):
    finished = Signal(str)  # a lowercase note for the chat

    def __init__(self, auth: GoogleAuth, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._auth = auth
        self._cancel = threading.Event()
        self._running = False
        self.finished.connect(self._done, Qt.ConnectionType.QueuedConnection)

    def connect_google(self) -> str | None:
        """start the sign-in. returns a note to show now, or None if nothing needs saying."""
        if self._running:
            return NOTE_WAITING
        if self._auth.connected():
            return NOTE_ALREADY
        if not self._auth.has_client():
            return NOTE_SETUP.format(path=self._auth.client_file)
        self._running = True
        self._cancel.clear()
        threading.Thread(target=_run, args=(self._auth, self.finished.emit, self._cancel),
                         name="google-connect", daemon=True).start()
        return NOTE_WAITING

    def disconnect_google(self) -> str:
        self._cancel.set()
        self._auth.disconnect()
        return NOTE_DISCONNECTED

    def stop(self) -> None:
        self._cancel.set()

    def _done(self, _note: str) -> None:
        self._running = False
