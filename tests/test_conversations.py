from __future__ import annotations

import sqlite3
import time

import pytest

from jarvis.storage import db
from jarvis.storage.conversations import MAX_CONTENT_CHARS, ConversationStore, title_from


@pytest.fixture()
def store(tmp_path):
    result = db.open_database(tmp_path / "jarvis.db", tmp_path / "bk")
    yield ConversationStore(result.connection)
    result.connection.close()


def test_migration_two_creates_the_tables(tmp_path):
    result = db.open_database(tmp_path / "x.db", tmp_path / "bk")
    names = {r[0] for r in result.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"conversations", "messages", "app_meta"} <= names
    assert db.schema_version(result.connection) >= 2
    result.connection.close()


def test_upgrading_a_version_one_database_keeps_its_data_and_backs_it_up(tmp_path):
    path = tmp_path / "old.db"
    conn = db.connect(path)
    db.migrate(conn, db.MIGRATIONS[:1])
    conn.execute("INSERT INTO app_meta VALUES ('k', 'v')")
    conn.close()
    result = db.open_database(path, tmp_path / "bk")
    assert result.connection.execute("SELECT value FROM app_meta WHERE key='k'").fetchone()[0] == "v"
    assert list((tmp_path / "bk").glob("*before-v*"))
    result.connection.close()


def test_create_get_list_order(store):
    a, b = store.create("first"), store.create("second")
    time.sleep(0.01)
    store.add_message(a.id, "user", "hello")  # touching a moves it to the top
    assert [c.id for c in store.list()] == [a.id, b.id]
    assert store.get(a.id).message_count == 1 and store.get(999) is None
    assert store.latest().id == a.id


def test_messages_come_back_oldest_first_and_limit_takes_the_newest(store):
    c = store.create()
    for i in range(6):
        store.add_message(c.id, "user" if i % 2 == 0 else "assistant", f"m{i}")
    assert [m.content for m in store.messages(c.id)] == [f"m{i}" for i in range(6)]
    assert [m.content for m in store.messages(c.id, limit=2)] == ["m4", "m5"]


def test_first_user_message_titles_an_untitled_conversation(store):
    c = store.create()
    store.add_message(c.id, "user", "  what is   the weather\nlike today in delhi, and will it rain this evening?  ")
    title = store.get(c.id).title
    assert title.startswith("what is the weather like today") and title.endswith("...") and len(title) <= 52
    store.add_message(c.id, "user", "another question")
    assert store.get(c.id).title == title  # only the first one names it


def test_an_explicit_title_is_kept_and_rename_works(store):
    c = store.create("my plan")
    store.add_message(c.id, "user", "hello")
    assert store.get(c.id).title == "my plan"
    assert store.rename(c.id, " renamed ") and store.get(c.id).title == "renamed"
    assert not store.rename(999, "x")


def test_title_keeps_the_users_case_and_handles_edges():
    assert title_from("Hello World") == "Hello World"
    assert title_from("") == ""
    assert len(title_from("x" * 200)) <= 51
    assert "  " not in title_from("a  b   c")


def test_delete_cascades_to_messages(store):
    c = store.create()
    store.add_message(c.id, "user", "hi")
    assert store.delete(c.id) and store.message_count() == 0 and not store.delete(c.id)


def test_delete_all(store):
    for _ in range(3):
        store.add_message(store.create().id, "user", "x")
    assert store.delete_all() == 3 and store.list() == [] and store.message_count() == 0


def test_archive_hides_from_the_default_list(store):
    c = store.create("keep")
    assert store.set_archived(c.id, True)
    assert store.list() == [] and [x.id for x in store.list(include_archived=True)] == [c.id]
    assert store.set_archived(c.id, False) and len(store.list()) == 1


def test_pagination(store):
    ids = [store.create(f"c{i}").id for i in range(5)]
    page = store.list(limit=2, offset=2)
    assert len(page) == 2 and {c.id for c in page} <= set(ids)


def test_adding_to_a_missing_conversation_is_a_clear_error(store):
    with pytest.raises(ValueError):
        store.add_message(999, "user", "hi")


def test_bad_role_and_status_are_rejected(store):
    c = store.create()
    with pytest.raises(ValueError):
        store.add_message(c.id, "robot", "hi")
    with pytest.raises(ValueError):
        store.add_message(c.id, "user", "hi", status="weird")
    m = store.add_message(c.id, "assistant", "x")
    with pytest.raises(ValueError):
        store.update_message(m.id, status="weird")
    assert store.message_count() == 1  # the failed inserts left nothing behind


def test_streaming_reply_lifecycle(store):
    c = store.create()
    store.add_message(c.id, "user", "question")
    reply = store.add_message(c.id, "assistant", "", status="streaming")
    assert store.chat_history(c.id)[-1].role == "user"  # the unfinished reply is not history
    assert store.update_message(reply.id, content="the answer", status="complete", tokens=42)
    last = store.messages(c.id)[-1]
    assert (last.content, last.status, last.tokens) == ("the answer", "complete", 42)
    assert [m.content for m in store.chat_history(c.id)] == ["question", "the answer"]


def test_update_with_nothing_to_change_or_a_missing_message(store):
    c = store.create()
    m = store.add_message(c.id, "user", "x")
    assert not store.update_message(m.id)
    assert not store.update_message(999, content="y")


def test_history_excludes_errors_interrupted_and_blank_messages(store):
    c = store.create()
    store.add_message(c.id, "user", "one")
    store.add_message(c.id, "assistant", "partial", status="cancelled")
    store.add_message(c.id, "assistant", "boom", status="error")
    store.add_message(c.id, "assistant", "lost", status="interrupted")
    store.add_message(c.id, "user", "   ")
    store.add_message(c.id, "user", "two")
    assert [(m.role, m.content) for m in store.chat_history(c.id)] == [
        ("user", "one"), ("assistant", "partial"), ("user", "two")]


def test_recover_interrupted_marks_unfinished_replies(store):
    c = store.create()
    store.add_message(c.id, "assistant", "half", status="streaming")
    store.add_message(c.id, "assistant", "done")
    assert store.recover_interrupted() == 1
    assert [m.status for m in store.messages(c.id)] == ["interrupted", "complete"]
    assert store.recover_interrupted() == 0


def test_runaway_text_is_capped(store):
    c = store.create()
    m = store.add_message(c.id, "assistant", "x" * (MAX_CONTENT_CHARS + 50))
    assert len(store.messages(c.id)[0].content) == MAX_CONTENT_CHARS
    store.update_message(m.id, content="y" * (MAX_CONTENT_CHARS + 5))
    assert len(store.messages(c.id)[0].content) == MAX_CONTENT_CHARS


def test_text_with_odd_characters_survives(store):
    c = store.create()
    text = "ünïcode ✓ 日本語 'quotes' \"double\" ; DROP TABLE messages; --\n\ttabs"
    store.add_message(c.id, "user", text)
    assert store.messages(c.id)[0].content == text and store.message_count() == 1


def test_a_locked_database_is_reported_cleanly(tmp_path):
    path = tmp_path / "locked.db"
    first = db.open_database(path, tmp_path / "bk").connection
    second = sqlite3.connect(str(path), isolation_level=None, timeout=0.1)
    second.row_factory = sqlite3.Row
    s2 = ConversationStore(second)
    c = ConversationStore(first).create()
    first.execute("BEGIN IMMEDIATE")
    with pytest.raises(db.StorageUnavailableError):
        s2.add_message(c.id, "user", "x")
    first.execute("ROLLBACK")
    first.close()
    second.close()


def test_data_survives_reopening(tmp_path):
    first = db.open_database(tmp_path / "j.db", tmp_path / "bk").connection
    s = ConversationStore(first)
    c = s.create("persisted")
    s.add_message(c.id, "user", "remember me")
    first.close()
    second = db.open_database(tmp_path / "j.db", tmp_path / "bk").connection
    s2 = ConversationStore(second)
    assert s2.get(c.id).title == "persisted" and s2.messages(c.id)[0].content == "remember me"
    second.close()
