"""the user's own style on top of the built-in theme: a plain qt style sheet in the data folder.
jarvis can change it when asked (after the user approves the exact text). a style sheet cannot run
code, it only changes how things look, and it can always be undone: "reset style" in chat,
the reset button in settings, or starting jarvis with --safe-mode."""

from __future__ import annotations

import re
import time
from pathlib import Path

MAX_CHARS = 20_000
KEEP_VERSIONS = 5
BANNED = re.compile(r"@import|url\s*\(|javascript:|<\s*script", re.IGNORECASE)


def validate(css: str) -> str:
    """'' when the style sheet is acceptable, else a lowercase reason."""
    if not css.strip():
        return "the style is empty."
    if len(css) > MAX_CHARS:
        return f"the style is too long. keep it under {MAX_CHARS} characters."
    if BANNED.search(css):
        return "styles cannot import files or load images from addresses."
    if css.count("{") != css.count("}"):
        return "the style has unmatched braces."
    if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in css):
        return "the style has unreadable characters."
    return ""


class ModStore:
    def __init__(self, folder: Path) -> None:
        self._dir = folder
        self.file = folder / "style.qss"
        self._history = folder / "style_history"

    def current(self) -> str:
        try:
            return self.file.read_text(encoding="utf-8")
        except OSError:
            return ""

    @property
    def active(self) -> bool:
        return bool(self.current().strip())

    def save(self, css: str) -> None:
        reason = validate(css)
        if reason:
            raise ValueError(reason)
        self._snapshot()
        self._dir.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(css, encoding="utf-8")
        tmp.replace(self.file)

    def reset(self) -> bool:
        """go back to the built-in look. the old style is kept in the history folder."""
        if not self.file.exists():
            return False
        self._snapshot()
        self.file.unlink(missing_ok=True)
        return True

    def _snapshot(self) -> None:
        if not self.file.exists():
            return
        self._history.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = self._history / f"style-{stamp}.qss"
        counter = 1
        while target.exists():
            target = self._history / f"style-{stamp}-{counter}.qss"
            counter += 1
        target.write_text(self.current(), encoding="utf-8")
        old = sorted(self._history.glob("style-*.qss"))
        for extra in old[: max(0, len(old) - KEEP_VERSIONS)]:
            extra.unlink(missing_ok=True)
