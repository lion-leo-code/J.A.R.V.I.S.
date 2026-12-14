# ruff: noqa: F811
"""jarvis's on-disk memory of what the user told it: storage, plain-words commands, and use in chat."""

import sqlite3

import pytest

from jarvis.core.config import AI
from jarvis.memory.commands import MemoryCommands
from jarvis.memory.learned import MAX_NOTE_CHARS, LearnedStore, NoteRejectedError, system_addition
from jarvis.services.chat_service import ChatService
from jarvis.storage import db
from jarvis.ui.text import is_clean
from test_chat_service import FakeProvider, parts, record, wait  # noqa: F401


@pytest.fixture()
def store(tmp_path):
    conn = sqlite3.connect(tmp_path / "n.db")
    db.migrate(conn)
    yield LearnedStore(conn)
    conn.close()


def test_notes_are_saved_deduplicated_and_listed(store):
    note, created = store.add("my screenshots go in the work folder")
    again, created_again = store.add("My screenshots go in the WORK folder")
    assert created and not created_again and again.id == note.id
    assert [n.text for n in store.all()] == ["my screenshots go in the work folder"]


def test_rules_with_always_or_never_are_pinned(store):
    assert store.add("always reply in short sentences")[0].pinned
    assert store.add("from now on call me boss")[0].pinned
    assert not store.add("my sister's name is priya")[0].pinned


def test_bad_notes_are_rejected(store):
    for text in ("", "   ", "x" * (MAX_NOTE_CHARS + 1), "my key is gsk_" + "a1B2c3D4" * 5):
        with pytest.raises(NoteRejectedError):
            store.add(text)
    assert store.count() == 0


def test_only_relevant_notes_are_picked(store):
    store.add("my sister's name is priya")
    store.add("the work printer is called hp-office")
    store.add("always reply in short sentences")
    texts = [n.text for n in store.relevant("what is my sister called")]
    assert "my sister's name is priya" in texts and "always reply in short sentences" in texts
    assert "the work printer is called hp-office" not in texts
    assert [n.text for n in store.relevant("hello")] == ["always reply in short sentences"]


def test_plurals_match_and_size_is_capped(store):
    store.add("save screenshots in the pictures folder")
    assert store.relevant("take a screenshot")
    for i in range(30):
        store.add(f"always rule number {i} " + "word " * 40)
    assert sum(len(n.text) for n in store.relevant("anything")) <= 900


def test_touch_counts_use(store):
    note, _ = store.add("my sister's name is priya")
    store.touch([note])
    assert store.all()[0].uses == 1


def test_system_addition_is_empty_without_notes_and_keeps_case(store):
    assert system_addition([]) == ""
    note, _ = store.add("My Sister Is Priya")
    assert "- My Sister Is Priya" in system_addition([note])


# -- plain-words commands ----------------------------------------------------------------


def test_teaching_listing_and_forgetting(store):
    cmd = MemoryCommands(store)
    reply = cmd.handle("Remember that my sister is Priya")
    assert reply and is_clean(reply.split("(")[0]) and store.all()[0].text == "my sister is Priya"
    assert "my sister is Priya" in cmd.handle("what do you remember?")
    cmd.handle("remember: the printer is hp-office")
    assert "forgot note" in cmd.handle("forget the printer")
    assert [n.text for n in store.all()] == ["my sister is Priya"]
    assert "forgot note" in cmd.handle(f"forget {store.all()[0].id}")
    assert "no notes" in cmd.handle("what do you remember")


def test_from_now_on_is_taught_and_pinned(store):
    MemoryCommands(store).handle("from now on call me boss")
    assert store.all()[0].pinned and store.all()[0].text == "from now on call me boss"


def test_chat_and_questions_are_not_taken_for_teaching(store):
    cmd = MemoryCommands(store)
    for text in ("do you remember when we met?", "remember me?", "hello there", "forget it", "what is the capital of france",
                 "forget my groq api key", "remember", "tell me a joke"):
        assert cmd.handle(text) is None, text
    assert store.count() == 0


def test_forgetting_everything_needs_a_yes(store):
    cmd = MemoryCommands(store)
    cmd.handle("remember that apples are red")
    cmd.handle("remember that pears are green")
    assert "say yes" in cmd.handle("forget everything")
    assert cmd.handle("tell me a joke") is None and store.count() == 2  # anything else cancels
    cmd.handle("forget everything")
    assert "forgot all 2" in cmd.handle("yes")
    assert store.count() == 0
    assert cmd.handle("yes") is None  # a stray yes does nothing


def test_ambiguous_forget_asks_for_more(store):
    cmd = MemoryCommands(store)
    for i in range(6):
        cmd.handle(f"remember that the blue box number {i}")
    assert "more specific" in cmd.handle("forget blue box")
    assert store.count() == 6


def test_rejected_notes_give_a_reason_not_a_crash(store):
    reply = MemoryCommands(store).handle("remember that gsk_" + "a1B2c3D4" * 5)
    assert reply and "api keys" in reply and store.count() == 0


# -- in the chat service ----------------------------------------------------------------------


def service_with(parts, provider, store):
    state, chats = parts
    service = ChatService(provider, chats, state, AI(provider="ollama"), learned=store)
    service.COMPLETED_PULSE_MS = 20
    service.ERROR_HOLD_MS = 20
    return service


def test_teaching_in_chat_needs_no_model(qapp, parts, store):
    provider = FakeProvider()
    service = service_with(parts, provider, store)
    log = record(service)
    service.submit("remember that my sister is priya")
    assert wait(qapp, lambda: bool(log["finished"]))
    assert provider.seen == [] and store.count() == 1
    assert "ok, i will remember" in "".join(log["chunks"])


def test_teaching_works_even_with_no_ai_connected(qapp, parts, store):
    service = service_with(parts, None, store)
    log = record(service)
    service.submit("remember that my sister is priya")
    assert wait(qapp, lambda: bool(log["finished"])) and store.count() == 1 and not log["failed"]


def test_relevant_notes_reach_the_model_in_the_system_prompt(qapp, parts, store):
    store.add("my sister is Priya")
    store.add("the garage code is for later")
    provider = FakeProvider()
    service = service_with(parts, provider, store)
    log = record(service)
    service.submit("what is my sister called")
    assert wait(qapp, lambda: bool(log["finished"]))
    system = provider.seen[0][0]
    assert system.role == "system" and "my sister is Priya" in system.content
    assert "garage" not in system.content
    assert store.all()[0].uses == 1


def test_no_notes_means_the_plain_system_prompt(qapp, parts, store):
    from jarvis.ai.context import DEFAULT_SYSTEM_PROMPT
    provider = FakeProvider()
    service = service_with(parts, provider, store)
    log = record(service)
    service.submit("hello")
    assert wait(qapp, lambda: bool(log["finished"]))
    assert provider.seen[0][0].content == DEFAULT_SYSTEM_PROMPT
