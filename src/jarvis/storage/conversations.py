"""conversation storage: conversations and their messages, in the sqlite database.

use it from the ui thread only (the connection is not shared across threads). assistant replies
are saved as `streaming` when they start and finished with `update_message`; anything still
`streaming` after a crash is marked `interrupted` by `recover_interrupted()` at startup.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from jarvis.ai.types import ChatMessage
from jarvis.storage.db import StorageUnavailableError

MAX_CONTENT_CHARS = 200_000  # longer text is cut (a reply that long is a runaway)
TITLE_CHARS = 48
STATUSES = ("complete", "streaming", "cancelled", "error", "interrupted")
USABLE = ("complete", "cancelled")  # statuses whose text is sent back to the model as history


@dataclass(frozen=True)
class Conversation:
    id: int
    title: str
    created_at: float
    updated_at: float
    archived: bool
    message_count: int = 0


@dataclass(frozen=True)
class StoredMessage:
    id: int
    conversation_id: int
    role: str
    content: str
    status: str
    tokens: int | None
    created_at: float


def title_from(text: str) -> str:
    """a short title from the first words of a message (the user's own words, case kept)."""
    flat = re.sub(r"\s+", " ", text).strip()
    if len(flat) <= TITLE_CHARS:
        return flat
    cut = flat[:TITLE_CHARS].rsplit(" ", 1)[0] or flat[:TITLE_CHARS]
    return cut.rstrip(" .,;:") + "..."


class ConversationStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    # -- helpers -----------------------------------------------------------------

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            self._conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise StorageUnavailableError(str(exc)) from exc
        try:
            yield
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    @staticmethod
    def _message(row: sqlite3.Row) -> StoredMessage:
        return StoredMessage(row["id"], row["conversation_id"], row["role"], row["content"], row["status"],
                             row["tokens"], row["created_at"])

    @staticmethod
    def _conversation(row: sqlite3.Row) -> Conversation:
        return Conversation(row["id"], row["title"], row["created_at"], row["updated_at"], bool(row["archived"]),
                            row["message_count"] if "message_count" in row.keys() else 0)  # noqa: SIM118

    # -- conversations ---------------------------------------------------------------

    def create(self, title: str = "") -> Conversation:
        now = time.time()
        cur = self._conn.execute(
            "INSERT INTO conversations (title, created_at, updated_at) VALUES (?, ?, ?)", (title.strip(), now, now)
        )
        return Conversation(int(cur.lastrowid), title.strip(), now, now, False, 0)

    def get(self, conversation_id: int) -> Conversation | None:
        row = self._conn.execute(
            """SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
               FROM conversations c WHERE c.id = ?""",
            (conversation_id,),
        ).fetchone()
        return self._conversation(row) if row else None

    def list(self, limit: int = 50, offset: int = 0, include_archived: bool = False) -> list[Conversation]:
        rows = self._conn.execute(
            """SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
               FROM conversations c WHERE (? OR c.archived = 0)
               ORDER BY c.updated_at DESC, c.id DESC LIMIT ? OFFSET ?""",
            (int(include_archived), max(1, limit), max(0, offset)),
        ).fetchall()
        return [self._conversation(r) for r in rows]

    def latest(self) -> Conversation | None:
        found = self.list(limit=1)
        return found[0] if found else None

    def rename(self, conversation_id: int, title: str) -> bool:
        cur = self._conn.execute("UPDATE conversations SET title = ? WHERE id = ?", (title.strip(), conversation_id))
        return cur.rowcount > 0

    def set_archived(self, conversation_id: int, archived: bool) -> bool:
        cur = self._conn.execute("UPDATE conversations SET archived = ? WHERE id = ?",
                                 (int(archived), conversation_id))
        return cur.rowcount > 0

    def delete(self, conversation_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        return cur.rowcount > 0

    def delete_all(self) -> int:
        return self._conn.execute("DELETE FROM conversations").rowcount

    # -- messages -----------------------------------------------------------------------

    def add_message(self, conversation_id: int, role: str, content: str, status: str = "complete",
                    tokens: int | None = None) -> StoredMessage:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status!r}")
        content = content[:MAX_CONTENT_CHARS]
        now = time.time()
        with self._transaction():
            try:
                cur = self._conn.execute(
                    "INSERT INTO messages (conversation_id, role, content, status, tokens, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (conversation_id, role, content, status, tokens, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"cannot add a {role!r} message to conversation {conversation_id}") from exc
            self._conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            if role == "user":  # the first user message names an untitled conversation
                self._conn.execute(
                    "UPDATE conversations SET title = ? WHERE id = ? AND title = ''",
                    (title_from(content), conversation_id),
                )
        return StoredMessage(int(cur.lastrowid), conversation_id, role, content, status, tokens, now)

    def update_message(self, message_id: int, content: str | None = None, status: str | None = None,
                       tokens: int | None = None) -> bool:
        if status is not None and status not in STATUSES:
            raise ValueError(f"unknown status: {status!r}")
        sets, args = [], []
        for column, value in (("content", content[:MAX_CONTENT_CHARS] if content is not None else None),
                              ("status", status), ("tokens", tokens)):
            if value is not None:
                sets.append(f"{column} = ?")
                args.append(value)
        if not sets:
            return False
        with self._transaction():
            cur = self._conn.execute(f"UPDATE messages SET {', '.join(sets)} WHERE id = ?", (*args, message_id))
            if cur.rowcount:
                self._conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = (SELECT conversation_id FROM messages WHERE id = ?)",
                    (time.time(), message_id),
                )
        return cur.rowcount > 0

    def messages(self, conversation_id: int, limit: int | None = None) -> list[StoredMessage]:
        """oldest first. with `limit`, the most recent `limit` messages (still oldest first)."""
        if limit is None:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM (SELECT * FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?) ORDER BY id",
                (conversation_id, max(1, limit)),
            ).fetchall()
        return [self._message(r) for r in rows]

    def chat_history(self, conversation_id: int) -> list[ChatMessage]:
        """what can be sent back to the model: finished or cancelled, non-empty messages."""
        marks = ",".join("?" * len(USABLE))
        rows = self._conn.execute(
            f"SELECT role, content FROM messages WHERE conversation_id = ? AND status IN ({marks})"
            " AND TRIM(content) != '' ORDER BY id",
            (conversation_id, *USABLE),
        ).fetchall()
        return [ChatMessage(r["role"], r["content"]) for r in rows]

    def recover_interrupted(self) -> int:
        """replies that were still streaming when jarvis stopped are marked interrupted."""
        return self._conn.execute("UPDATE messages SET status = 'interrupted' WHERE status = 'streaming'").rowcount

    def message_count(self, conversation_id: int | None = None) -> int:
        if conversation_id is None:
            return int(self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
        return int(self._conn.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?",
                                      (conversation_id,)).fetchone()[0])
