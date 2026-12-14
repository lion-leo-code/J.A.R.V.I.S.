"""jarvis's own memory of what the user told it to remember. it lives in the sqlite file on disk,
not in ram: nothing is loaded until a message arrives, and then only the few notes that match it
are read and sent along with the question. use it from the ui thread only (shared connection)."""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass

from jarvis.core.secrets import looks_like_api_key
from jarvis.storage.db import StorageUnavailableError

MAX_NOTE_CHARS = 500
MAX_NOTES = 500
MAX_PINNED_SENT = 5
MAX_RELEVANT_SENT = 4
MAX_SENT_CHARS = 900  # total size of notes added to one request
PIN_WORDS = ("always ", "never ", "from now on", "whenever ", "every time ", "each time ")
STOP = frozenset(
    ["a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "for", "with", "is", "are", "was", "be", "it", "i", "me", "my", "you", "your", "that", "this", "do", "does", "did", "can", "could", "would", "should", "please", "what", "how", "when", "where", "which", "who", "why", "not", "no", "yes", "called", "named", "name"]
)


class NoteRejectedError(ValueError):
    """the note cannot be stored; the message is a lowercase reason for the user."""


@dataclass(frozen=True)
class Note:
    id: int
    text: str
    pinned: bool
    created_at: float
    uses: int = 0


def words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if len(w) < 2 or w in STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]  # "screenshots" matches "screenshot"
        out.add(w)
    return out


def is_pinned_text(text: str) -> bool:
    return text.lower().lstrip().startswith(PIN_WORDS)


class LearnedStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, text: str) -> tuple[Note, bool]:
        """store a note. returns (note, created); an identical note is not stored twice."""
        clean = re.sub(r"\s+", " ", text).strip()
        if not clean:
            raise NoteRejectedError("there is nothing to remember in that.")
        if len(clean) > MAX_NOTE_CHARS:
            raise NoteRejectedError(f"that is too long to remember. keep it under {MAX_NOTE_CHARS} characters.")
        if any(looks_like_api_key(token) for token in clean.split()):
            raise NoteRejectedError("i will not store api keys or passwords as notes.")
        try:
            for note in self.all():
                if note.text.lower() == clean.lower():
                    return note, False
            if self.count() >= MAX_NOTES:
                raise NoteRejectedError("my memory of instructions is full. ask me to forget some first.")
            now = time.time()
            pinned = is_pinned_text(clean)
            with self._conn:
                cur = self._conn.execute("INSERT INTO learned(text, pinned, created_at) VALUES (?,?,?)",
                                         (clean, int(pinned), now))
        except sqlite3.Error as exc:
            raise StorageUnavailableError(str(exc)) from exc
        return Note(int(cur.lastrowid), clean, pinned, now), True

    def all(self) -> list[Note]:
        rows = self._conn.execute("SELECT id, text, pinned, created_at, uses FROM learned ORDER BY id").fetchall()
        return [Note(r[0], r[1], bool(r[2]), r[3], r[4]) for r in rows]

    def count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM learned").fetchone()[0])

    def get(self, note_id: int) -> Note | None:
        return next((n for n in self.all() if n.id == note_id), None)

    def delete(self, note_ids: list[int]) -> int:
        if not note_ids:
            return 0
        with self._conn:
            cur = self._conn.executemany("DELETE FROM learned WHERE id = ?", [(i,) for i in note_ids])
        return cur.rowcount

    def clear(self) -> int:
        with self._conn:
            return self._conn.execute("DELETE FROM learned").rowcount

    def find(self, query: str) -> list[Note]:
        """notes the user most likely means by `query`: the phrase itself, else all its words."""
        q = query.strip().lower()
        if not q:
            return []
        notes = self.all()
        exact = [n for n in notes if q in n.text.lower()]
        if exact:
            return exact
        wanted = words(q)
        if not wanted:
            return []
        return [n for n in notes if wanted <= words(n.text)]

    def relevant(self, text: str) -> list[Note]:
        """pinned rules plus the notes that share words with `text`, best first, within a size budget."""
        notes = self.all()
        if not notes:
            return []
        asked = words(text)
        pinned = [n for n in notes if n.pinned][-MAX_PINNED_SENT:]
        scored = []
        for n in notes:
            if n.pinned:
                continue
            overlap = len(asked & words(n.text))
            if overlap:
                scored.append((overlap, n.id, n))
        scored.sort(key=lambda t: (-t[0], -t[1]))
        chosen = pinned + [n for _o, _i, n in scored[:MAX_RELEVANT_SENT]]
        out, used = [], 0
        for n in chosen:
            if used + len(n.text) > MAX_SENT_CHARS:
                break
            out.append(n)
            used += len(n.text)
        return out

    def touch(self, notes: list[Note]) -> None:
        if not notes:
            return
        with self._conn:
            self._conn.executemany("UPDATE learned SET uses = uses + 1, last_used = ? WHERE id = ?",
                                   [(time.time(), n.id) for n in notes])


def system_addition(notes: list[Note]) -> str:
    """the lines added to the system prompt. what the user told jarvis, kept as they said it."""
    if not notes:
        return ""
    lines = "\n".join(f"- {n.text}" for n in notes)
    return ("\n\nthe user asked you to remember these. follow them when they apply, "
            "unless they conflict with safety:\n" + lines)
