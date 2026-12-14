"""what jarvis knows about the user besides taught notes: name, contacts, shortcuts and tasks.
everything lives in the sqlite file on disk and is read only when needed. ui thread only."""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass

from jarvis.core.secrets import looks_like_api_key
from jarvis.storage.db import StorageUnavailableError

MAX_NAME_CHARS = 40
MAX_TEXT_CHARS = 300
MAX_ROWS = 500
EMAIL = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+$")


class PersonalError(ValueError):
    """the change cannot be stored; the message is a lowercase reason for the user."""


def _clean(text: str, limit: int, what: str) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        raise PersonalError(f"the {what} cannot be empty.")
    if len(clean) > limit:
        raise PersonalError(f"the {what} is too long. keep it under {limit} characters.")
    if any(looks_like_api_key(token) for token in clean.split()):
        raise PersonalError("i will not store api keys or passwords.")
    return clean


def _guard(fn):
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except sqlite3.Error as exc:
            raise StorageUnavailableError(str(exc)) from exc

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


@dataclass(frozen=True)
class Contact:
    id: int
    name: str
    email: str


@dataclass(frozen=True)
class Shortcut:
    id: int
    phrase: str
    target: str


@dataclass(frozen=True)
class Task:
    id: int
    text: str
    done: bool


class ProfileStore:
    """small facts about the user: `name` (full name) and `nickname` (what to call them)."""

    KEYS = ("name", "nickname")

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @_guard
    def get(self, key: str) -> str:
        row = self._conn.execute("SELECT value FROM profile WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    @_guard
    def set(self, key: str, value: str) -> None:
        if key not in self.KEYS:
            raise PersonalError("i do not keep that detail.")
        if not value.strip():
            self.delete(key)
            return
        clean = _clean(value, MAX_NAME_CHARS, key)
        with self._conn:
            self._conn.execute("INSERT INTO profile(key, value) VALUES (?,?) "
                               "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, clean))

    @_guard
    def delete(self, key: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM profile WHERE key = ?", (key,))

    def address_as(self) -> str:
        """what to call the user: the nickname if set, else the name."""
        return self.get("nickname") or self.get("name")

    def system_addition(self) -> str:
        name, nick = self.get("name"), self.get("nickname")
        if not (name or nick):
            return ""
        parts = []
        if name:
            parts.append(f"the user's name is {name}.")
        if nick:
            parts.append(f"call the user {nick}.")
        return "\n\n" + " ".join(parts)


class ContactStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @_guard
    def all(self) -> list[Contact]:
        rows = self._conn.execute("SELECT id, name, email FROM contacts ORDER BY name").fetchall()
        return [Contact(r[0], r[1], r[2]) for r in rows]

    @_guard
    def add(self, name: str, email: str) -> Contact:
        """add a contact, or update the email of an existing one with the same name."""
        clean_name = _clean(name, MAX_NAME_CHARS, "name")
        clean_email = email.strip()
        if not EMAIL.match(clean_email) or len(clean_email) > 200:
            raise PersonalError("that does not look like an email address.")
        existing = self._conn.execute("SELECT id FROM contacts WHERE name = ?", (clean_name,)).fetchone()
        with self._conn:
            if existing:
                self._conn.execute("UPDATE contacts SET email = ? WHERE id = ?", (clean_email, existing[0]))
                return Contact(existing[0], clean_name, clean_email)
            if self._conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0] >= MAX_ROWS:
                raise PersonalError("my contact list is full. delete some first.")
            cur = self._conn.execute("INSERT INTO contacts(name, email, created_at) VALUES (?,?,?)",
                                     (clean_name, clean_email, time.time()))
        return Contact(int(cur.lastrowid), clean_name, clean_email)

    @_guard
    def delete(self, contact_id: int) -> bool:
        with self._conn:
            return self._conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,)).rowcount > 0

    @_guard
    def delete_named(self, name: str) -> bool:
        with self._conn:
            return self._conn.execute("DELETE FROM contacts WHERE name = ?", (name.strip(),)).rowcount > 0

    def mentioned(self, text: str) -> list[Contact]:
        """contacts whose name appears as a word in `text` (so "email priya" finds priya)."""
        lowered = set(re.findall(r"[a-z0-9']+", text.lower()))
        out = []
        for c in self.all():
            parts = [p for p in re.findall(r"[a-z0-9]+", c.name.lower())]
            if parts and all(p in lowered for p in parts):
                out.append(c)
        return out[:5]

    def system_addition(self, text: str) -> str:
        found = self.mentioned(text)
        if not found:
            return ""
        lines = "\n".join(f"- {c.name}: {c.email}" for c in found)
        return "\n\nthe user's saved contacts mentioned in this message (use these email addresses):\n" + lines


class ShortcutStore:
    """a phrase the user types that stands for a longer command."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @_guard
    def all(self) -> list[Shortcut]:
        rows = self._conn.execute("SELECT id, phrase, target FROM shortcuts ORDER BY phrase").fetchall()
        return [Shortcut(r[0], r[1], r[2]) for r in rows]

    @_guard
    def add(self, phrase: str, target: str) -> Shortcut:
        clean_phrase = _clean(phrase, MAX_NAME_CHARS, "shortcut")
        clean_target = _clean(target, MAX_TEXT_CHARS, "command")
        if clean_phrase.lower() == clean_target.lower():
            raise PersonalError("a shortcut cannot stand for itself.")
        existing = self._conn.execute("SELECT id FROM shortcuts WHERE phrase = ?", (clean_phrase,)).fetchone()
        with self._conn:
            if existing:
                self._conn.execute("UPDATE shortcuts SET target = ? WHERE id = ?", (clean_target, existing[0]))
                return Shortcut(existing[0], clean_phrase, clean_target)
            if self._conn.execute("SELECT COUNT(*) FROM shortcuts").fetchone()[0] >= MAX_ROWS:
                raise PersonalError("my shortcut list is full. delete some first.")
            cur = self._conn.execute("INSERT INTO shortcuts(phrase, target, created_at) VALUES (?,?,?)",
                                     (clean_phrase, clean_target, time.time()))
        return Shortcut(int(cur.lastrowid), clean_phrase, clean_target)

    @_guard
    def delete(self, shortcut_id: int) -> bool:
        with self._conn:
            return self._conn.execute("DELETE FROM shortcuts WHERE id = ?", (shortcut_id,)).rowcount > 0

    @_guard
    def delete_named(self, phrase: str) -> bool:
        with self._conn:
            return self._conn.execute("DELETE FROM shortcuts WHERE phrase = ?", (phrase.strip(),)).rowcount > 0

    @_guard
    def expand(self, text: str) -> str:
        """the stored command when `text` is exactly a shortcut phrase (once, never chained)."""
        row = self._conn.execute("SELECT target FROM shortcuts WHERE phrase = ?",
                                 (text.strip().strip(".!"),)).fetchone()
        return row[0] if row else text


class TaskStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @_guard
    def all(self) -> list[Task]:
        rows = self._conn.execute("SELECT id, text, done FROM tasks ORDER BY done, id").fetchall()
        return [Task(r[0], r[1], bool(r[2])) for r in rows]

    @_guard
    def add(self, text: str) -> Task:
        clean = _clean(text, MAX_TEXT_CHARS, "task")
        with self._conn:
            if self._conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] >= MAX_ROWS:
                raise PersonalError("my task list is full. clear the finished ones first.")
            cur = self._conn.execute("INSERT INTO tasks(text, created_at) VALUES (?,?)", (clean, time.time()))
        return Task(int(cur.lastrowid), clean, False)

    @_guard
    def get(self, task_id: int) -> Task | None:
        row = self._conn.execute("SELECT id, text, done FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return Task(row[0], row[1], bool(row[2])) if row else None

    @_guard
    def set_done(self, task_id: int, done: bool) -> bool:
        with self._conn:
            return self._conn.execute("UPDATE tasks SET done = ?, done_at = ? WHERE id = ?",
                                      (int(done), time.time() if done else None, task_id)).rowcount > 0

    @_guard
    def delete(self, task_id: int) -> bool:
        with self._conn:
            return self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,)).rowcount > 0

    @_guard
    def clear_done(self) -> int:
        with self._conn:
            return self._conn.execute("DELETE FROM tasks WHERE done = 1").rowcount


class Personal:
    """the four stores on one connection."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.profile = ProfileStore(conn)
        self.contacts = ContactStore(conn)
        self.shortcuts = ShortcutStore(conn)
        self.tasks = TaskStore(conn)
