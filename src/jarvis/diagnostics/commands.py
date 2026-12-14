"""self-care in plain words, with no model: "run diagnostics", "back up now", "list backups",
"restore backup", "restore my settings". restoring asks for a yes first, because it replaces data."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from datetime import datetime

from jarvis.commands.router import normalise
from jarvis.core.errors import JarvisError
from jarvis.diagnostics import backups
from jarvis.diagnostics.checks import Env, format_report, run_checks

DIAGNOSE = re.compile(r"(?:run |do |start )?(?:a |an |the )?(?:self[ -]?check|self[ -]?diagnosis|self[ -]?diagnostics?|diagnostics?|"
                      r"health check|system check|check up)|diagnose (?:yourself|jarvis)|check yourself|check your health")
BACKUP = re.compile(r"(?:back ?up|make a backup|create a backup|take a backup)(?: now| my data| yourself| everything)?|backup now")
LIST = re.compile(r"(?:list|show|what are)(?: me)?(?: all)?(?: my| the| your)? backups|what backups (?:do you|are there).*|backups")
RESTORE = re.compile(r"restore(?: from)?(?: the| my| a)?(?: (latest|last|newest|previous))?(?: (?:good )?(?:backup|copy))(?: (?:number |no |#)?(\d{1,3}))?")
RESTORE_SETTINGS = re.compile(r"restore (?:my |the )?(?:settings|preferences|config|configuration)|reset settings to (?:the )?(?:last|previous) (?:good )?(?:copy|version)")
YES = frozenset({"yes", "y", "confirm", "yes restore", "confirm restore"})


def _when(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).strftime("%d %b %H:%M")


class SelfCommands:
    def __init__(self, env: Env, connection: Callable[[], sqlite3.Connection | None], busy: Callable[[], bool],
                 after_restore: Callable[[], None]) -> None:
        self.env = env
        self._connection = connection
        self._busy = busy
        self._after_restore = after_restore
        self._pending: Callable[[], str] | None = None

    def handle(self, text: str) -> str | None:
        t = normalise(text)
        if not t or len(t) > 80:
            self._pending = None
            return None
        pending, self._pending = self._pending, None
        if pending is not None and t in YES:
            return pending()
        if DIAGNOSE.fullmatch(t):
            return format_report(run_checks(self.env))
        if BACKUP.fullmatch(t):
            return self._backup()
        if LIST.fullmatch(t):
            return self._list()
        if RESTORE_SETTINGS.fullmatch(t):
            return self._ask_settings()
        m = RESTORE.fullmatch(t)
        if m:
            return self._ask_restore(m.group(1), m.group(2))
        return None

    # -- actions -----------------------------------------------------------------------------

    def _backup(self) -> str:
        conn = self._connection()
        if conn is None:
            return "the data file is not open, so there is nothing to back up."
        try:
            path = backups.make_backup(conn, self.env.backup_dir, "manual")
        except (sqlite3.Error, OSError) as exc:
            return f"the backup failed ({exc.__class__.__name__}). check that the drive has space."
        return f"backed up your chats and notes to {path.name}."

    def _list(self) -> str:
        found = backups.list_backups(self.env.backup_dir)
        if not found:
            return "there are no backups yet. say back up now."
        lines = [f"{i}. {_when(b.created)} ({b.label}, {max(1, b.size // 1024)} kb)" for i, b in enumerate(found[:10], 1)]
        return "your backups, newest first:\n" + "\n".join(lines) + "\nsay restore backup 2 to go back to one."

    def _ask_restore(self, which: str | None, number: str | None) -> str:
        found = backups.list_backups(self.env.backup_dir)
        if not found:
            return "there are no backups to restore."
        index = int(number) - 1 if number else 0
        if not 0 <= index < len(found):
            return f"there is no backup number {number}. say list backups."
        chosen = found[index]
        try:
            backups.verify_backup(chosen.path)
        except JarvisError as exc:
            return f"that backup cannot be used: {exc.detail}. say list backups and choose another."
        self._pending = lambda: self._restore(chosen)
        return (f"this replaces your current chats and notes with the copy from {_when(chosen.created)}. "
                "a safety copy of what you have now is made first. say yes to restore.")

    def _restore(self, chosen: backups.BackupInfo) -> str:
        conn = self._connection()
        if conn is None:
            return "the data file is not open, so i cannot restore."
        if self._busy():
            return "i am busy with a reply. try again when it has finished."
        try:
            safety = backups.restore_backup(conn, chosen.path, self.env.backup_dir)
        except JarvisError as exc:
            return f"the restore did not happen: {exc.detail}."
        except (sqlite3.Error, OSError) as exc:
            return f"the restore failed ({exc.__class__.__name__}); nothing was changed."
        self._after_restore()
        return f"restored the copy from {_when(chosen.created)}. what you had before is saved as {safety.name}."

    def _ask_settings(self) -> str:
        saved = backups.settings_backup_path(self.env.settings_path)
        if not saved.exists():
            return "there is no earlier copy of your settings yet."
        self._pending = self._restore_settings
        return (f"this puts back the settings from {_when(saved.stat().st_mtime)}. "
                "your current ones are kept as a .replaced file. say yes to continue.")

    def _restore_settings(self) -> str:
        if not backups.restore_settings(self.env.settings_path):
            return "the earlier settings copy could not be read, so nothing was changed."
        return "settings restored. restart jarvis for them to take effect."

