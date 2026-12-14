"""self-diagnosis: a quick, read-only health check of jarvis itself. it changes nothing, makes no
network calls, and is safe to run from any thread (it opens its own read-only database handle).
every problem comes with a plain next step, so jarvis (or the user) can fix it."""

from __future__ import annotations

import contextlib
import importlib.util
import shutil
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from jarvis.core import config
from jarvis.core.secrets import GROQ_KEY, SecretStore
from jarvis.diagnostics.backups import list_backups
from jarvis.google.auth import GoogleAuth
from jarvis.storage import db

OK, WARN, FAIL = "ok", "warn", "fail"
RAM_WARN_MB = 700
DISK_WARN_MB = 500
DISK_FAIL_MB = 100
LOG_WARN_MB = 100
BACKUP_STALE_DAYS = 7


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""


@dataclass
class Env:
    db_path: Path
    backup_dir: Path
    settings_path: Path
    log_dir: Path
    pictures_dir: Callable[[], Path]
    settings: Callable[[], config.Settings]
    secrets: SecretStore
    provider_status: Callable[[], object | None] = lambda: None
    google: GoogleAuth | None = None
    modules: list[str] = field(default_factory=lambda: ["keyring", "httpx", "psutil", "pydantic", "PySide6"]
                               + (["pycaw", "cv2"] if sys.platform == "win32" else []))


def _database(env: Env) -> Check:
    if not env.db_path.exists():
        return Check("database", WARN, "no data file yet (it is created on first use)")
    try:
        conn = sqlite3.connect(f"file:{env.db_path.as_posix()}?mode=ro", uri=True, timeout=3)
    except sqlite3.Error:
        return Check("database", FAIL, "the data file cannot be opened", "close other copies of jarvis, then restart")
    try:
        if not db.quick_check(conn):
            return Check("database", FAIL, "the data file is damaged", "say restore backup to go back to a good copy")
        version = db.schema_version(conn)
        chats = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] if version >= 2 else 0
        notes = conn.execute("SELECT COUNT(*) FROM learned").fetchone()[0] if version >= 3 else 0
    except sqlite3.Error:
        return Check("database", FAIL, "the data file could not be read", "say restore backup")
    finally:
        conn.close()
    if version != len(db.MIGRATIONS):
        return Check("database", WARN, f"data version {version}, expected {len(db.MIGRATIONS)}", "restart jarvis to upgrade it")
    return Check("database", OK, f"healthy: {chats} messages, {notes} notes")


def _backups(env: Env) -> Check:
    found = list_backups(env.backup_dir)
    if not found:
        return Check("backups", WARN, "no backups yet", "say back up now")
    age_days = (time.time() - found[0].created) / 86400
    if age_days > BACKUP_STALE_DAYS:
        return Check("backups", WARN, f"{len(found)} backups, the newest is {age_days:.0f} days old", "say back up now")
    return Check("backups", OK, f"{len(found)} backups, newest {age_days * 24:.0f} hours old")


def _settings(env: Env) -> Check:
    if not env.settings_path.exists():
        return Check("settings", OK, "using defaults (no settings file yet)")
    try:
        config.Settings.model_validate_json(env.settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Check("settings", FAIL, "the settings file is unreadable", "say restore my settings")
    return Check("settings", OK, "readable")


def _ai(env: Env) -> Check:
    settings = env.settings()
    if settings.ai.provider != "cloud":
        status = env.provider_status()
        state = getattr(status, "state", "unknown")
        return Check("ai", OK if state == "ready" else WARN, f"local model, state {state}")
    if not settings.privacy.allow_cloud_providers:
        return Check("ai", WARN, "the cloud ai is switched off", "paste your groq key (gsk_...) to turn it on")
    if not env.secrets.get(GROQ_KEY):
        return Check("ai", WARN, "no groq key is saved", "paste your groq key (gsk_...) into the chat")
    status = env.provider_status()
    state = getattr(status, "state", "unknown")
    if state == "ready":
        return Check("ai", OK, "groq is connected")
    fixes = {"auth": "the key was rejected: paste a new groq key", "unreachable": "check your internet connection",
             "model_missing": "the chosen model is not available: it will switch to another by itself"}
    return Check("ai", WARN, f"groq state: {state}", fixes.get(state, "send a message to retry"))


def _google(env: Env) -> Check:
    if env.google is None:
        return Check("google", OK, "not set up")
    if env.google.connected():
        return Check("google", OK, "connected (mail and calendar)")
    if env.google.has_client():
        return Check("google", WARN, "set up but not signed in", "say connect google")
    return Check("google", OK, "not set up (optional): say connect google for the steps")


def _pictures(env: Env) -> Check:
    folder = env.pictures_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".jarvis-write-test-"):
            pass
    except OSError:
        return Check("pictures folder", FAIL, f"cannot write to {folder}", "choose another: save pictures in <folder>")
    return Check("pictures folder", OK, "writable")


def _disk(env: Env) -> Check:
    folder = env.db_path.parent if env.db_path.parent.exists() else Path.home()
    free_mb = shutil.disk_usage(folder).free // (1024 * 1024)
    if free_mb < DISK_FAIL_MB:
        return Check("disk space", FAIL, f"only {free_mb} mb free", "free some space on this drive")
    if free_mb < DISK_WARN_MB:
        return Check("disk space", WARN, f"{free_mb} mb free", "free some space soon")
    return Check("disk space", OK, f"{free_mb // 1024} gb free" if free_mb >= 2048 else f"{free_mb} mb free")


def _memory(env: Env) -> Check:
    mb = psutil.Process().memory_info().rss // (1024 * 1024)
    if mb > RAM_WARN_MB:
        return Check("memory", WARN, f"jarvis is using {mb} mb of ram", "restart jarvis; if it repeats, tell me")
    return Check("memory", OK, f"jarvis is using {mb} mb of ram")


def _logs(env: Env) -> Check:
    total = 0
    if env.log_dir.is_dir():
        for path in env.log_dir.glob("*"):
            with contextlib.suppress(OSError):
                total += path.stat().st_size
    mb = total // (1024 * 1024)
    if mb > LOG_WARN_MB:
        return Check("logs", WARN, f"{mb} mb of logs", "delete old files in the logs folder")
    return Check("logs", OK, f"{mb} mb")


def _modules(env: Env) -> Check:
    missing = [m for m in env.modules if importlib.util.find_spec(m) is None]
    if missing:
        return Check("components", FAIL, "missing: " + ", ".join(missing), "reinstall with: pip install -e .")
    return Check("components", OK, "all required packages are present")


CHECKS: tuple[Callable[[Env], Check], ...] = (_database, _backups, _settings, _ai, _google, _pictures, _disk, _memory,
                                              _logs, _modules)


def run_checks(env: Env) -> list[Check]:
    out = []
    for check in CHECKS:
        try:
            out.append(check(env))
        except Exception as exc:  # noqa: BLE001 - a broken check must never hide the others
            out.append(Check(check.__name__.lstrip("_"), WARN, f"this check could not run ({exc.__class__.__name__})"))
    return out


def format_report(checks: list[Check]) -> str:
    mark = {OK: "ok", WARN: "warn", FAIL: "fail"}
    lines = [f"{mark[c.status]:4} {c.name}: {c.detail}" + (f"  ->  {c.fix}" if c.fix else "") for c in checks]
    bad = sum(c.status != OK for c in checks)
    head = "everything looks healthy." if not bad else f"{bad} thing{'s' if bad != 1 else ''} need attention."
    return head + "\n" + "\n".join(lines)
