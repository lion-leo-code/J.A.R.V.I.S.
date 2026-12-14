"""sqlite storage: safe connections, versioned migrations, backups, corruption recovery.

- schema version is stored in sqlite's own PRAGMA user_version
- each migration runs in its own transaction; a failure rolls it back
- an existing database is backed up before pending migrations run
- a corrupt database file is moved aside (never deleted) and a fresh one is created
- a connection belongs to the thread that opened it; open one per thread
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from jarvis.core import paths
from jarvis.core.errors import ErrorCategory, JarvisError

_log = logging.getLogger("jarvis.storage")

Migration = tuple[int, str, Callable[[sqlite3.Connection], None]]


class DatabaseTooNewError(JarvisError):
    code = "storage.too_new"
    category = ErrorCategory.ENVIRONMENT
    user_message = "the data was created by a newer version of jarvis. update jarvis to use it."


class MigrationError(JarvisError):
    code = "storage.migration_failed"
    category = ErrorCategory.DEFECT
    user_message = "the data could not be upgraded. nothing was changed. details were logged."


class StorageUnavailableError(JarvisError):
    code = "storage.unavailable"
    category = ErrorCategory.ENVIRONMENT
    user_message = "the data file is locked or unavailable. close other copies of jarvis."


def _m1_app_meta(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def _m2_conversations(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE conversations (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))
        )"""
    )
    conn.execute(
        """CREATE TABLE messages (
            id INTEGER PRIMARY KEY,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'complete'
                CHECK (status IN ('complete', 'streaming', 'cancelled', 'error', 'interrupted')),
            tokens INTEGER,
            created_at REAL NOT NULL
        )"""
    )
    conn.execute("CREATE INDEX idx_messages_conversation ON messages(conversation_id, id)")
    conn.execute("CREATE INDEX idx_conversations_updated ON conversations(archived, updated_at DESC)")


def _m3_learned(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE learned (
            id INTEGER PRIMARY KEY,
            text TEXT NOT NULL,
            pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
            created_at REAL NOT NULL,
            last_used REAL,
            uses INTEGER NOT NULL DEFAULT 0
        )"""
    )


def _m4_personal(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE profile (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute(
        """CREATE TABLE contacts (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            email TEXT NOT NULL,
            created_at REAL NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE shortcuts (
            id INTEGER PRIMARY KEY,
            phrase TEXT NOT NULL COLLATE NOCASE UNIQUE,
            target TEXT NOT NULL,
            created_at REAL NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE tasks (
            id INTEGER PRIMARY KEY,
            text TEXT NOT NULL,
            done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
            created_at REAL NOT NULL,
            done_at REAL
        )"""
    )


# append new migrations here with the next version number. never edit or reorder old ones.
MIGRATIONS: list[Migration] = [
    (1, "create app_meta", _m1_app_meta),
    (2, "create conversations and messages", _m2_conversations),
    (3, "create learned instructions", _m3_learned),
    (4, "create profile, contacts, shortcuts and tasks", _m4_personal),
]


def connect(path: Path | str) -> sqlite3.Connection:
    # isolation_level=None: we manage transactions explicitly (needed for migrations)
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
    except BaseException:
        conn.close()  # never leak a handle: windows cannot move or delete an open file
        raise
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def quick_check(conn: sqlite3.Connection) -> bool:
    return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"


def backup_database(
    conn: sqlite3.Connection, backup_dir: Path, label: str = "manual", keep: int = 5
) -> Path:
    """consistent copy of a live database. keeps the newest `keep` backups in the folder."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = backup_dir / f"jarvis-{label}-{stamp}.db"
    counter = 1
    while dest.exists():
        dest = backup_dir / f"jarvis-{label}-{stamp}-{counter}.db"
        counter += 1
    target = sqlite3.connect(str(dest))
    try:
        conn.backup(target)
    finally:
        target.close()
    others = sorted(
        (f for f in backup_dir.glob("jarvis-*.db") if f != dest),
        key=lambda f: (f.stat().st_mtime_ns, f.name),
    )
    for old in others[: max(0, len(others) - max(keep - 1, 0))]:
        old.unlink(missing_ok=True)
    return dest


def migrate(
    conn: sqlite3.Connection,
    migrations: Sequence[Migration] = MIGRATIONS,
    backup_dir: Path | None = None,
) -> list[int]:
    """apply pending migrations in order. returns the versions applied."""
    if [m[0] for m in migrations] != list(range(1, len(migrations) + 1)):
        raise ValueError("migration versions must be consecutive, starting at 1")
    current = schema_version(conn)
    if current > len(migrations):
        raise DatabaseTooNewError(f"database version {current}, this build supports {len(migrations)}")
    pending = [m for m in migrations if m[0] > current]
    if not pending:
        return []
    if current > 0 and backup_dir is not None:
        backup_database(conn, backup_dir, label=f"before-v{pending[-1][0]}")
    applied: list[int] = []
    for version, name, run in pending:
        try:
            conn.execute("BEGIN IMMEDIATE")
            run(conn)
            conn.execute(f"PRAGMA user_version={int(version)}")
            conn.execute("COMMIT")
        except Exception as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(
                f"migration {version} ({name}) failed: {exc}", version=version
            ) from exc
        applied.append(version)
        _log.info("applied migration", extra={"version": version, "migration": name})
    return applied


@dataclass(frozen=True)
class DatabaseResult:
    connection: sqlite3.Connection
    warning: str | None = None  # set when a corrupt database was replaced
    corrupt_copy: Path | None = None


def _move_aside(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.stem}.corrupt-{stamp}{path.suffix}")
    for suffix in ("", "-wal", "-shm"):  # stale wal/shm files must never pair with a new db
        src = Path(str(path) + suffix)
        if src.exists():
            src.replace(Path(str(target) + suffix))
    return target


def _has_sqlite_header(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(16) == b"SQLite format 3\x00"


def open_database(path: Path | None = None, backup_dir: Path | None = None) -> DatabaseResult:
    path = path or paths.database_file()
    backup_dir = backup_dir or paths.backup_dir()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn: sqlite3.Connection | None = None
    try:
        # a non-empty file without sqlite's header is not a database: do not let sqlite open it
        # (opening and closing could delete a -wal file that we want to keep for inspection)
        if path.exists() and path.stat().st_size > 0 and not _has_sqlite_header(path):
            raise sqlite3.DatabaseError("file is not a database")
        conn = connect(path)
        if path.stat().st_size > 0 and not quick_check(conn):
            raise sqlite3.DatabaseError("quick_check reported problems")
        migrate(conn, backup_dir=backup_dir)
        return DatabaseResult(conn)
    except sqlite3.OperationalError as exc:  # locked, unreadable, disk error: not corruption
        if conn:
            conn.close()
        raise StorageUnavailableError(str(exc)) from exc
    except sqlite3.DatabaseError as exc:  # not a database / malformed: treat as corrupt
        if conn:
            conn.close()
        corrupt = _move_aside(path)
        _log.error("database corrupt; moved aside", extra={"moved_to": str(corrupt)})
        fresh = connect(path)
        migrate(fresh)
        return DatabaseResult(
            fresh,
            warning=f"the data file was damaged ({exc.__class__.__name__}); a new one was created",
            corrupt_copy=corrupt,
        )
    except Exception:
        if conn:
            conn.close()
        raise
