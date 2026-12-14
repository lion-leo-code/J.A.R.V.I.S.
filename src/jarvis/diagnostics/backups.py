"""backups and restore for the things that cannot be rebuilt: chats, learned notes (the database)
and the settings file. a restore always makes a safety copy of what it replaces first."""

from __future__ import annotations

import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from jarvis.core import config
from jarvis.core.errors import ErrorCategory, JarvisError
from jarvis.storage import db

AUTO_KEEP = 7
AUTO_EVERY_SECONDS = 20 * 3600
KEEP_ALL = 10_000  # safety copies are never pruned by the restore that makes them


class RestoreError(JarvisError):
    code = "backup.restore"
    category = ErrorCategory.INPUT
    user_message = "that backup could not be restored."


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    label: str
    size: int
    created: float


def list_backups(folder: Path) -> list[BackupInfo]:
    """newest first."""
    if not folder.is_dir():
        return []
    out = []
    for path in folder.glob("jarvis-*.db"):
        try:
            stat = path.stat()
        except OSError:
            continue
        parts = path.stem.split("-")
        out.append(BackupInfo(path, parts[1] if len(parts) > 1 else "", stat.st_size, stat.st_mtime))
    return sorted(out, key=lambda b: (b.created, b.path.name), reverse=True)


def make_backup(conn: sqlite3.Connection, folder: Path, label: str = "manual", keep: int = AUTO_KEEP) -> Path:
    return db.backup_database(conn, folder, label=label, keep=keep)


def ensure_recent_backup(conn: sqlite3.Connection, folder: Path, now: float | None = None) -> Path | None:
    """called at startup: one automatic backup a day, so there is always a recent copy to go back to."""
    latest = list_backups(folder)
    if latest and (now or time.time()) - latest[0].created < AUTO_EVERY_SECONDS:
        return None
    return make_backup(conn, folder, "auto")


def verify_backup(path: Path) -> int:
    """checks that a backup is a healthy database this version can read. returns its schema version."""
    try:
        src = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise RestoreError("cannot open the backup") from exc
    try:
        if not db.quick_check(src):
            raise RestoreError("the backup is damaged")
        version = db.schema_version(src)
    except sqlite3.Error as exc:
        raise RestoreError("the backup is not a database") from exc
    finally:
        src.close()
    if version > len(db.MIGRATIONS):
        raise RestoreError("the backup is from a newer version of jarvis")
    return version


def restore_backup(conn: sqlite3.Connection, backup: Path, folder: Path) -> Path:
    """replace the live database with `backup`. returns the safety copy of what was replaced."""
    verify_backup(backup)
    safety = make_backup(conn, folder, "before-restore", keep=KEEP_ALL)
    src = sqlite3.connect(f"file:{backup.as_posix()}?mode=ro", uri=True)
    try:
        src.backup(conn)
    except sqlite3.Error as exc:
        raise RestoreError("the restore failed; your data was not changed beyond the safety copy") from exc
    finally:
        src.close()
    db.migrate(conn, backup_dir=folder)  # an older backup is brought up to date
    return safety


def settings_backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def restore_settings(path: Path) -> bool:
    """put the last good settings back. false when there is no usable copy."""
    saved = settings_backup_path(path)
    if not saved.exists():
        return False
    try:
        config.Settings.model_validate_json(saved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".replaced"))
    shutil.copy2(saved, path)
    return True
