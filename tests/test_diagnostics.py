# ruff: noqa: F811
"""self-diagnosis, backups and restore."""

import os
import sqlite3
import threading
import time

import pytest

from jarvis.ai.types import AUTH, READY, UNREACHABLE, ProviderStatus
from jarvis.core import config
from jarvis.core.secrets import GROQ_KEY, MemoryStore
from jarvis.diagnostics import backups
from jarvis.diagnostics.checks import FAIL, OK, WARN, Env, format_report, run_checks
from jarvis.diagnostics.commands import SelfCommands
from jarvis.storage import db
from jarvis.storage.conversations import ConversationStore
from jarvis.tools.diagnose import register_diagnose
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.text import is_clean
from test_chat_app import make_app  # noqa: F401


@pytest.fixture()
def home(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    conn = db.connect(folder / "jarvis.db")
    db.migrate(conn)
    ConversationStore(conn).create("hello")
    yield folder, conn
    conn.close()


def make_env(folder, secrets=None, settings=None, status=None, pictures=None):
    settings = settings or config.Settings()
    return Env(folder / "jarvis.db", folder / "backups", folder / "settings.json", folder / "logs",
               lambda: pictures or folder / "pics", lambda: settings, secrets or MemoryStore(), lambda: status)


def by_name(checks):
    return {c.name: c for c in checks}


# -- checks --------------------------------------------------------------------------------


def test_a_healthy_install_has_no_failures(home):
    folder, _ = home
    backups.make_backup(home[1], folder / "backups")
    checks = by_name(run_checks(make_env(folder)))
    assert checks["database"].status == OK and "healthy" in checks["database"].detail
    assert checks["backups"].status == OK and checks["pictures folder"].status == OK
    assert checks["components"].status == OK and checks["memory"].status == OK
    assert not [c for c in checks.values() if c.status == FAIL]


def test_a_damaged_database_is_reported_with_the_fix(home):
    folder, conn = home
    conn.close()
    (folder / "jarvis.db").write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
    check = by_name(run_checks(make_env(folder)))["database"]
    assert check.status == FAIL and "restore backup" in check.fix


def test_a_missing_or_stale_backup_is_a_warning(home):
    folder, conn = home
    assert by_name(run_checks(make_env(folder)))["backups"].status == WARN
    path = backups.make_backup(conn, folder / "backups")
    old = time.time() - 9 * 86400
    os.utime(path, (old, old))
    check = by_name(run_checks(make_env(folder)))["backups"]
    assert check.status == WARN and "9 days" in check.detail


def test_unreadable_settings_fail_with_the_fix(home):
    folder, _ = home
    (folder / "settings.json").write_text("{nope")
    check = by_name(run_checks(make_env(folder)))["settings"]
    assert check.status == FAIL and "restore my settings" in check.fix


def test_ai_check_explains_each_state(home):
    folder, _ = home
    cloud = config.Settings()
    cloud.ai.provider = "cloud"
    secrets = MemoryStore()
    off = by_name(run_checks(make_env(folder, secrets, cloud)))["ai"]
    assert off.status == WARN and "switched off" in off.detail
    cloud.privacy.allow_cloud_providers = True
    assert "no groq key" in by_name(run_checks(make_env(folder, secrets, cloud)))["ai"].detail
    secrets.set(GROQ_KEY, "gsk_" + "a1B2c3D4" * 5)
    for status, expect in ((ProviderStatus(READY), OK), (ProviderStatus(AUTH), WARN), (ProviderStatus(UNREACHABLE), WARN)):
        assert by_name(run_checks(make_env(folder, secrets, cloud, status)))["ai"].status == expect
    report = format_report(run_checks(make_env(folder, secrets, cloud, ProviderStatus(AUTH))))
    assert "gsk_" not in report  # the key is never in a report


def test_an_unwritable_pictures_folder_fails(home, tmp_path):
    folder, _ = home
    blocker = tmp_path / "file"
    blocker.write_text("x")
    check = by_name(run_checks(make_env(folder, pictures=blocker / "sub")))["pictures folder"]
    assert check.status == FAIL


def test_low_disk_and_missing_packages(home, monkeypatch):
    folder, _ = home
    from collections import namedtuple
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr("jarvis.diagnostics.checks.shutil.disk_usage", lambda p: usage(10**12, 10**12 - 50 * 2**20, 50 * 2**20))
    env = make_env(folder)
    env.modules = ["definitely_not_installed_pkg"]
    checks = by_name(run_checks(env))
    assert checks["disk space"].status == FAIL and checks["components"].status == FAIL
    assert "definitely_not_installed_pkg" in checks["components"].detail


def test_a_broken_check_does_not_hide_the_others(home, monkeypatch):
    folder, _ = home
    from jarvis.diagnostics import checks as module
    monkeypatch.setattr(module, "CHECKS", (lambda env: 1 / 0, module._memory))
    checks = run_checks(make_env(folder))
    assert len(checks) == 2 and checks[0].status == WARN and "could not run" in checks[0].detail


def test_checks_are_safe_on_another_thread(home):
    folder, _ = home
    box = {}
    thread = threading.Thread(target=lambda: box.update(result=run_checks(make_env(folder))))
    thread.start()
    thread.join(10)
    assert "result" in box and by_name(box["result"])["database"].status == OK


def test_report_text_is_lowercase_and_summarises(home):
    folder, _ = home
    text = format_report(run_checks(make_env(folder)))
    assert is_clean(text.split("\n")[0]) and text.splitlines()[0].endswith(("healthy.", "attention."))


# -- backups ---------------------------------------------------------------------------------


def test_backup_list_and_daily_rule(home):
    folder, conn = home
    target = folder / "backups"
    assert backups.list_backups(target) == []
    first = backups.ensure_recent_backup(conn, target)
    assert first is not None and backups.ensure_recent_backup(conn, target) is None  # one a day
    assert backups.ensure_recent_backup(conn, target, now=time.time() + 25 * 3600) is not None
    assert len(backups.list_backups(target)) == 2


def test_restore_brings_back_chats_and_keeps_a_safety_copy(home):
    folder, conn = home
    target = folder / "backups"
    store = ConversationStore(conn)
    store.add_message(store.create("keep me").id, "user", "important")
    good = backups.make_backup(conn, target)
    conn.execute("DELETE FROM messages")
    conn.execute("DELETE FROM conversations")
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    safety = backups.restore_backup(conn, good, target)
    assert conn.execute("SELECT content FROM messages").fetchone()[0] == "important"
    assert safety.exists() and "before-restore" in safety.name
    assert ConversationStore(conn).create("works after restore").id  # the connection is still usable


def test_restore_refuses_damaged_and_newer_backups(home, tmp_path):
    folder, conn = home
    bad = tmp_path / "jarvis-manual-x.db"
    bad.write_bytes(b"not a database at all")
    with pytest.raises(backups.RestoreError):
        backups.restore_backup(conn, bad, folder / "backups")
    newer = tmp_path / "jarvis-manual-y.db"
    other = sqlite3.connect(newer)
    other.execute(f"PRAGMA user_version={len(db.MIGRATIONS) + 5}")
    other.execute("CREATE TABLE t(x)")
    other.commit()
    other.close()
    with pytest.raises(backups.RestoreError):
        backups.verify_backup(newer)
    assert ConversationStore(conn).list()  # nothing was touched


def test_restoring_an_older_backup_upgrades_it(home, tmp_path):
    folder, conn = home
    old = tmp_path / "jarvis-manual-old.db"
    oldconn = db.connect(old)
    db.migrate(oldconn, db.MIGRATIONS[:2])
    oldconn.close()
    backups.restore_backup(conn, old, folder / "backups")
    assert db.schema_version(conn) == len(db.MIGRATIONS)


def test_settings_are_kept_and_can_be_restored(tmp_path):
    path = tmp_path / "settings.json"
    good = config.Settings()
    good.storage.pictures_dir = "C:/good"
    config.save(good, path)
    config.save(config.Settings(), path)  # the first copy was kept as .bak
    assert backups.settings_backup_path(path).exists()
    path.write_text("{broken")
    assert backups.restore_settings(path)
    assert config.load(path).settings.storage.pictures_dir == "C:/good"
    assert (tmp_path / "settings.json.replaced").exists()


def test_settings_restore_without_a_good_copy_is_false(tmp_path):
    path = tmp_path / "settings.json"
    assert not backups.restore_settings(path)
    backups.settings_backup_path(path).write_text("{bad")
    assert not backups.restore_settings(path)


# -- plain-words commands ----------------------------------------------------------------------


def commands(home, busy=False):
    folder, conn = home
    after = []
    cmd = SelfCommands(make_env(folder), lambda: conn, lambda: busy, lambda: after.append(1))
    return cmd, after


def test_diagnose_backup_and_list_phrases(home):
    cmd, _ = commands(home)
    assert "healthy" in cmd.handle("run diagnostics") or "attention" in cmd.handle("run diagnostics")
    assert cmd.handle("check yourself") and cmd.handle("self check")
    assert "there are no backups" in cmd.handle("list backups")
    assert "backed up" in cmd.handle("back up now")
    assert "1." in cmd.handle("show my backups")


def test_chat_is_not_taken_for_commands(home):
    cmd, _ = commands(home)
    for text in ("how do i back up my phone to the cloud", "restore my faith in humanity", "diagnose my cough",
                 "what is a backup strategy", "hello"):
        assert cmd.handle(text) is None, text


    conn = home[1]
    folder, conn = home
    cmd, after = commands(home)
    cmd.handle("back up now")
    store = ConversationStore(conn)
    store.add_message(store.create("later").id, "user", "added after the backup")
    reply = cmd.handle("restore backup")
    assert "say yes" in reply and after == []
    assert "restored" in cmd.handle("yes") and after == [1]
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE content='added after the backup'").fetchone()[0] == 0


def test_anything_but_yes_cancels_a_restore(home):
    cmd, after = commands(home)
    cmd.handle("back up now")
    cmd.handle("restore the latest backup")
    assert cmd.handle("what time is it") is None
    assert cmd.handle("yes") is None and after == []  # a stray yes later does nothing


def test_restore_with_no_backups_says_so(home):
    assert "no backups to restore" in commands(home)[0].handle("restore backup")


def test_restore_is_refused_while_busy_and_for_missing_numbers(home):
    cmd, after = commands(home, busy=True)
    cmd.handle("back up now")
    cmd.handle("restore backup")
    assert "busy" in cmd.handle("yes") and after == []
    assert "no backup number 9" in cmd.handle("restore backup 9")


def test_restore_settings_flow(home):
    folder = home[0]
    cmd, _ = commands(home)
    assert "no earlier copy" in cmd.handle("restore my settings")
    config.save(config.Settings(), folder / "settings.json")
    config.save(config.Settings(), folder / "settings.json")
    backups.settings_backup_path(folder / "settings.json").write_text(config.Settings().model_dump_json())
    assert "say yes" in cmd.handle("restore my settings")
    assert "settings restored" in cmd.handle("yes")


# -- the tool and the app -------------------------------------------------------------------------


def test_the_model_can_run_a_self_check(home):
    folder, _ = home
    registry = register_diagnose(ToolRegistry(), make_env(folder))
    result = ToolExecutor(registry).run("self_check", {})
    assert result.ok and "database" in result.output and registry.get("self_check").risk.value == "safe"


def test_self_check_in_the_chat_needs_no_model(qapp, make_app):
    from test_chat_app import send, texts
    from test_chat_service import FakeProvider, wait
    provider = FakeProvider()
    app = make_app(provider)
    send(app, "run diagnostics")
    assert wait(qapp, lambda: any("database:" in t for t in texts(app)))
    assert provider.seen == []
