import sqlite3

import pytest

from jarvis.core.errors import ErrorCategory, classify
from jarvis.storage import db


def _v2(conn):
    conn.execute("ALTER TABLE notes ADD COLUMN tag TEXT DEFAULT 'none'")


def _v1_notes(conn):
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")


TWO = [(1, "notes", _v1_notes), (2, "tag", _v2)]


def test_connect_sets_row_factory_and_foreign_keys(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        row = conn.execute("SELECT 1 AS one").fetchone()
        assert row["one"] == 1
    finally:
        conn.close()


def test_fresh_database_is_migrated_without_a_backup(tmp_path):
    result = db.open_database(tmp_path / "d.db", tmp_path / "bk")
    try:
        assert result.warning is None
        assert db.schema_version(result.connection) == len(db.MIGRATIONS)
        tables = {r[0] for r in result.connection.execute("SELECT name FROM sqlite_master")}
        assert "app_meta" in tables
        assert not (tmp_path / "bk").exists()
    finally:
        result.connection.close()


def test_migrate_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    try:
        assert db.migrate(conn, TWO) == [1, 2]
        assert db.migrate(conn, TWO) == []
    finally:
        conn.close()


def test_upgrade_backs_up_first_and_preserves_data(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    try:
        db.migrate(conn, TWO[:1])
        conn.execute("INSERT INTO notes (body) VALUES ('keep me')")
        assert db.migrate(conn, TWO, backup_dir=tmp_path / "bk") == [2]
        assert conn.execute("SELECT body, tag FROM notes").fetchone()["tag"] == "none"
    finally:
        conn.close()
    backups = list((tmp_path / "bk").glob("jarvis-before-v2-*.db"))
    assert len(backups) == 1
    old = sqlite3.connect(str(backups[0]))
    try:
        assert old.execute("SELECT body FROM notes").fetchone()[0] == "keep me"
        assert old.execute("PRAGMA user_version").fetchone()[0] == 1  # backup predates upgrade
    finally:
        old.close()


def test_failed_migration_rolls_back_completely(tmp_path):
    def bad(conn):
        conn.execute("CREATE TABLE half_done (x)")
        raise RuntimeError("boom")

    conn = db.connect(tmp_path / "d.db")
    try:
        db.migrate(conn, TWO[:1])
        with pytest.raises(db.MigrationError) as caught:
            db.migrate(conn, [TWO[0], (2, "bad", bad)])
        assert db.schema_version(conn) == 1
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        assert "half_done" not in tables
        assert not conn.in_transaction
        assert classify(caught.value).category is ErrorCategory.DEFECT
    finally:
        conn.close()


def test_non_consecutive_versions_are_rejected(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    try:
        with pytest.raises(ValueError):
            db.migrate(conn, [(1, "a", _v1_notes), (3, "c", _v2)])
    finally:
        conn.close()


def test_database_from_a_newer_version_is_refused(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    try:
        conn.execute("PRAGMA user_version=99")
        with pytest.raises(db.DatabaseTooNewError):
            db.migrate(conn)
    finally:
        conn.close()


def test_backup_is_a_valid_copy_and_old_ones_are_pruned(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    try:
        db.migrate(conn, TWO)
        conn.execute("INSERT INTO notes (body) VALUES ('x')")
        made = [db.backup_database(conn, tmp_path / "bk", keep=3) for _ in range(5)]
    finally:
        conn.close()
    remaining = list((tmp_path / "bk").glob("jarvis-*.db"))
    assert len(remaining) == 3
    assert made[-1] in remaining
    copy = sqlite3.connect(str(made[-1]))
    try:
        assert copy.execute("SELECT body FROM notes").fetchone()[0] == "x"
    finally:
        copy.close()


def test_corrupt_database_is_moved_aside_with_sidecars_and_replaced(tmp_path):
    path = tmp_path / "jarvis.db"
    path.write_bytes(b"this is definitely not a sqlite database " * 200)
    (tmp_path / "jarvis.db-wal").write_bytes(b"stale wal")
    result = db.open_database(path, tmp_path / "bk")
    try:
        assert result.warning
        assert result.corrupt_copy and result.corrupt_copy.exists()
        assert result.corrupt_copy.read_bytes().startswith(b"this is definitely")
        moved_wal = list(tmp_path.glob("*.corrupt-*-wal"))
        assert len(moved_wal) == 1 and moved_wal[0].read_bytes() == b"stale wal"
        assert db.schema_version(result.connection) == len(db.MIGRATIONS)
    finally:
        result.connection.close()


def test_damaged_inside_with_valid_header_is_recovered(tmp_path):
    path = tmp_path / "jarvis.db"
    first = db.open_database(path, tmp_path / "bk")
    first.connection.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, body TEXT)")
    first.connection.executemany(
        "INSERT INTO big (body) VALUES (?)", [("row " * 50,) for _ in range(500)]
    )
    first.connection.close()
    data = bytearray(path.read_bytes())
    assert len(data) > 12288
    data[4096:12288] = b"\xff" * 8192  # keep the header, destroy later pages
    path.write_bytes(bytes(data))
    result = db.open_database(path, tmp_path / "bk")
    try:
        assert result.warning
        assert result.corrupt_copy and result.corrupt_copy.exists()
        assert db.schema_version(result.connection) == len(db.MIGRATIONS)
    finally:
        result.connection.close()


def test_connect_closes_the_handle_when_setup_fails(tmp_path, monkeypatch):
    path = tmp_path / "bad.db"
    path.write_bytes(b"not a database " * 300)
    closed = []

    class Tracking(sqlite3.Connection):
        def close(self):
            closed.append(True)
            super().close()

    real_connect = sqlite3.connect
    monkeypatch.setattr(
        db.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=Tracking, **k)
    )
    with pytest.raises(sqlite3.DatabaseError):
        db.connect(path)
    assert closed == [True]


def test_quick_check_passes_on_healthy_database(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    try:
        assert db.quick_check(conn) is True
    finally:
        conn.close()


def test_reopening_existing_database_keeps_data(tmp_path):
    first = db.open_database(tmp_path / "d.db", tmp_path / "bk")
    first.connection.execute("INSERT INTO app_meta VALUES ('k', 'v')")
    first.connection.close()
    second = db.open_database(tmp_path / "d.db", tmp_path / "bk")
    try:
        assert second.connection.execute("SELECT value FROM app_meta").fetchone()[0] == "v"
        assert second.warning is None
    finally:
        second.connection.close()