"""name, contacts, shortcuts, tasks: the stores, the chat commands, the pages and the settings."""

import pytest
from PySide6.QtWidgets import QWidget

from jarvis.core import config
from jarvis.core.secrets import GROQ_KEY, MemoryStore
from jarvis.memory.learned import LearnedStore
from jarvis.memory.personal import Personal, PersonalError
from jarvis.memory.personal_commands import PersonalCommands
from jarvis.storage import db
from jarvis.ui.components import Button, Label, TextInput
from jarvis.ui.icon import ICON_SIZES, make_app_icon, make_pixmap
from jarvis.ui.memory_page import MemoryPage
from jarvis.ui.settings_page import SettingsPage
from jarvis.ui.tasks_page import TasksPage
from jarvis.ui.text import is_clean
from test_chat_app import make_app, send, texts  # noqa: F401 - fixture
from test_chat_service import FakeProvider, wait


@pytest.fixture()
def conn():
    connection = db.connect(":memory:")
    db.migrate(connection, db.MIGRATIONS)
    yield connection
    connection.close()


@pytest.fixture()
def personal(conn):
    return Personal(conn)


@pytest.fixture()
def cmd(personal):
    return PersonalCommands(personal)


# -- stores ----------------------------------------------------------------------------------


def test_the_profile_keeps_a_name_and_what_to_call_you(personal):
    personal.profile.set("name", "Anik Sharma")
    personal.profile.set("nickname", "boss")
    assert personal.profile.address_as() == "boss"
    assert "Anik Sharma" in personal.profile.system_addition() and "boss" in personal.profile.system_addition()
    personal.profile.set("nickname", "")
    assert personal.profile.address_as() == "Anik Sharma"
    with pytest.raises(PersonalError):
        personal.profile.set("password", "x")


def test_nothing_known_adds_nothing_to_the_prompt(personal):
    assert personal.profile.system_addition() == ""
    assert personal.contacts.system_addition("email priya") == ""


def test_contacts_are_unique_by_name_and_validated(personal):
    personal.contacts.add("Priya", "priya@example.com")
    again = personal.contacts.add("priya", "new@example.com")
    assert [c.email for c in personal.contacts.all()] == ["new@example.com"] and again.name == "priya"
    for bad in ("nope", "a@b", "two words@x.com"):
        with pytest.raises(PersonalError):
            personal.contacts.add("Bob", bad)


def test_a_contact_is_added_to_the_prompt_only_when_named(personal):
    personal.contacts.add("Priya Rao", "priya@example.com")
    assert "priya@example.com" in personal.contacts.system_addition("please email priya rao about lunch")
    assert personal.contacts.system_addition("what is the weather") == ""
    assert personal.contacts.system_addition("email priya") == ""  # both name parts are needed


def test_shortcuts_expand_once_and_never_chain(personal):
    personal.shortcuts.add("gm", "open gmail")
    personal.shortcuts.add("open gmail", "gm")
    assert personal.shortcuts.expand("GM") == "open gmail"
    assert personal.shortcuts.expand("gm please") == "gm please"
    with pytest.raises(PersonalError):
        personal.shortcuts.add("same", "Same")


def test_secrets_are_never_stored(personal):
    key = "gsk_" + "a" * 40
    for call in (lambda: personal.profile.set("name", key), lambda: personal.shortcuts.add("k", key),
                 lambda: personal.tasks.add(f"use {key}")):
        with pytest.raises(PersonalError):
            call()


def test_tasks_can_be_finished_undone_and_cleared(personal):
    first = personal.tasks.add("buy milk")
    personal.tasks.add("call mum")
    assert personal.tasks.set_done(first.id, True)
    assert [t.done for t in personal.tasks.all()] == [False, True]  # open tasks come first
    assert personal.tasks.clear_done() == 1
    assert [t.text for t in personal.tasks.all()] == ["call mum"]
    assert not personal.tasks.set_done(999, True) and not personal.tasks.delete(999)


def test_stores_are_bounded(personal, monkeypatch):
    monkeypatch.setattr("jarvis.memory.personal.MAX_ROWS", 2)
    personal.tasks.add("a one")
    personal.tasks.add("a two")
    with pytest.raises(PersonalError):
        personal.tasks.add("a three")


def test_migration_4_is_applied_and_old_data_survives(conn):
    assert db.schema_version(conn) == len(db.MIGRATIONS) >= 4
    LearnedStore(conn).add("always reply briefly")
    Personal(conn).profile.set("name", "Ana")
    assert LearnedStore(conn).count() == 1


# -- commands --------------------------------------------------------------------------------


def test_name_commands(cmd, personal):
    assert "Anik Sharma" in cmd.handle("my name is Anik Sharma")
    assert "boss" in cmd.handle("call me boss")
    assert cmd.handle("what's my name") == "your name is Anik Sharma. i call you boss."
    assert personal.profile.get("nickname") == "boss"
    assert cmd.handle("forget my name") == "ok, i forgot your name."
    assert "do not know" in cmd.handle("what is my name?")


@pytest.mark.parametrize("text", ["call me later", "call me back", "hello there", "my name is", "who are you",
                                  "what is the capital of france", "add contact bob", "shortcut", "add task"])
def test_ordinary_chat_is_not_taken_for_a_command(cmd, text):
    assert cmd.handle(text) is None


def test_contact_commands(cmd, personal):
    assert cmd.handle("save contact Priya priya@x.com") == "saved Priya (priya@x.com)."
    assert cmd.handle("Dr Rao's email is rao@clinic.co.in.") == "saved Dr Rao (rao@clinic.co.in)."
    assert "Priya: priya@x.com" in cmd.handle("list contacts")
    assert cmd.handle("forget contact priya") == "forgot priya."
    assert cmd.handle("forget contact nobody") == "i have no contact by that name."
    assert [c.name for c in personal.contacts.all()] == ["Dr Rao"]
    assert cmd.handle("save contact Bob bob@") is None  # not an address: left to the chat


def test_shortcut_commands(cmd, personal):
    assert "when you say gm" in cmd.handle("shortcut gm = open gmail")
    assert "when you say morning" in cmd.handle('when i say "morning", list tasks')
    assert {s.phrase for s in personal.shortcuts.all()} == {"gm", "morning"}
    assert cmd.handle("forget shortcut gm") == "forgot shortcut gm."
    assert "morning -> list tasks" in cmd.handle("list shortcuts")


def test_task_commands(cmd, personal):
    assert cmd.handle("add task buy milk") == "added task 1. say done 1 when it is finished."
    assert cmd.handle("list tasks").endswith("1. [ ] buy milk")
    assert cmd.handle("done 1") == "marked task 1 as done."
    assert cmd.handle("done 9") == "i have no task 9."
    assert cmd.handle("clear finished tasks") == "cleared 1 finished tasks."
    assert cmd.handle("list tasks") == "your task list is empty. say: add task ..."


def test_a_locked_data_file_is_reported_not_raised(cmd, conn):
    conn.close()
    assert "locked" in cmd.handle("add task a thing")


# -- the pages -------------------------------------------------------------------------------


def test_the_memory_page_shows_edits_and_deletes(qapp, conn, personal):
    learned = LearnedStore(conn)
    learned.add("always answer briefly")
    personal.contacts.add("Priya", "priya@x.com")
    personal.shortcuts.add("gm", "open gmail")
    page = MemoryPage(personal, learned)
    page.name_input.setText("Anik Sharma")
    page.nick_input.setText("boss")
    page.save_about.click()
    assert personal.profile.get("name") == "Anik Sharma" and personal.profile.get("nickname") == "boss"
    assert (page.notes_list.count, page.contacts_list.count, page.shortcuts_list.count) == (1, 1, 1)

    page.notes_add.inputs[0].setText("remember me fondly")
    page.notes_add.button.click()
    assert learned.count() == 2 and page.notes_add.inputs[0].text() == ""
    page.contacts_add.inputs[0].setText("Bob")
    page.contacts_add.inputs[1].setText("not-an-email")
    page.contacts_add.button.click()
    assert "email" in page.status.text() and len(personal.contacts.all()) == 1  # kept the typed text, said why
    page.contacts_add.inputs[1].setText("bob@x.com")
    page.contacts_add.button.click()
    assert len(personal.contacts.all()) == 2

    personal.shortcuts.delete(personal.shortcuts.all()[0].id)
    page.refresh()
    assert page.shortcuts_list.count == 0


def test_the_memory_page_shows_user_text_exactly_as_written(qapp, conn, personal):
    personal.contacts.add("McDonald", "Mc.Donald@Example.COM")
    page = MemoryPage(personal, LearnedStore(conn))
    shown = [w.text() for w in page.contacts_list.findChildren(QWidget) if hasattr(w, "text") and w.text()]
    assert "McDonald" in shown and "Mc.Donald@Example.COM" in shown


def test_the_tasks_page_works(qapp, personal):
    page = TasksPage(personal.tasks)
    page.adder.inputs[0].setText("write report")
    page.adder.button.click()
    assert page.todo_list.count == 1 and page.done_list.count == 0
    task = personal.tasks.all()[0]
    page._set(task.id, True)
    assert page.todo_list.count == 0 and page.done_list.count == 1 and page.clear_button.isEnabled()
    page.clear_button.click()
    assert personal.tasks.all() == [] and not page.clear_button.isEnabled()


def test_page_words_are_lowercase(qapp, conn, personal):
    pages = (MemoryPage(personal, LearnedStore(conn)), TasksPage(personal.tasks),
             SettingsPage(config.Settings(), dict))
    seen = 0
    for page in pages:
        for widget in page.findChildren(Label) + page.findChildren(Button):
            if widget.text():
                seen += 1
                assert is_clean(widget.text()), widget.text()
        for field in page.findChildren(TextInput):
            assert is_clean(field.placeholderText()), field.placeholderText()
    assert seen > 40


# -- the icon ----------------------------------------------------------------------------------


def test_the_icon_has_every_size_and_is_not_blank(qapp):
    icon = make_app_icon()
    assert not icon.isNull()
    assert {s.width() for s in icon.availableSizes()} >= set(ICON_SIZES)
    image = make_pixmap(64).toImage()
    assert image.pixelColor(32, 32).alpha() > 0 and image.pixelColor(0, 0).alpha() == 0
    assert image.pixelColor(32, 32).lightness() > image.pixelColor(10, 32).lightness()  # the core glows


# -- the app ---------------------------------------------------------------------------------


def test_the_app_installs_all_pages_and_the_icon(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    assert isinstance(app.window._pages["memory"], MemoryPage)
    assert isinstance(app.window._pages["tasks"], TasksPage)
    assert isinstance(app.window._pages["settings"], SettingsPage)
    assert not qapp.windowIcon().isNull()


def test_commands_in_chat_answer_without_the_model_and_feed_the_prompt(qapp, make_app):  # noqa: F811
    provider = FakeProvider()
    app = make_app(provider)
    send(app, "my name is Anik Sharma")
    assert wait(qapp, lambda: any("nice to meet you" in t for t in texts(app)))
    assert app.personal.profile.get("name") == "Anik Sharma"
    assert provider.seen == []  # answered locally: the model was never called


def test_the_name_and_a_named_contact_reach_the_model(qapp, make_app):  # noqa: F811
    provider = FakeProvider()
    app = make_app(provider)
    app.personal.profile.set("nickname", "boss")
    app.personal.contacts.add("Priya", "priya@x.com")
    send(app, "write a note to priya about lunch")
    assert wait(qapp, lambda: provider.seen != [] and not app.chat_service.busy)
    system = provider.seen[0][0].content
    assert "call the user boss" in system and "priya@x.com" in system
    assert wait(qapp, lambda: not app.window.chat.input.busy)
    send(app, "what is two plus two")
    assert wait(qapp, lambda: len(provider.seen) == 2 and not app.chat_service.busy)
    assert "priya@x.com" not in provider.seen[1][0].content


def test_a_shortcut_runs_its_command(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    app.personal.shortcuts.add("tt", "add task from shortcut")
    send(app, "tt")
    assert wait(qapp, lambda: len(app.personal.tasks.all()) == 1)
    assert app.personal.tasks.all()[0].text == "from shortcut"


# -- settings ----------------------------------------------------------------------------------


def test_a_toggle_changes_saves_and_applies(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    page = app.settings_page
    page._toggles["appearance.reduce_motion"].click()
    assert app.settings.appearance.reduce_motion is True and app.window.motion_enabled is False
    assert config.load().settings.appearance.reduce_motion is True
    page._toggles["performance.low_memory"].click()
    assert app.settings.performance.low_memory is False


def test_a_bad_setting_is_refused_and_reverted(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    note = app.apply_setting("hotkeys.overlay", "space")
    assert app.settings.hotkeys.overlay == "ctrl+space" and note
    assert app.apply_setting("nothing.here", True) == "that setting does not exist."
    assert app.apply_setting("hotkeys.nothing", True) == "that setting does not exist."


def test_the_pictures_folder_can_be_set_and_reset(qapp, make_app, tmp_path):  # noqa: F811
    app = make_app(FakeProvider())
    target = tmp_path / "pics"
    assert str(target) in app.apply_setting("storage.pictures_dir", str(target))
    assert app.settings.storage.pictures_dir == str(target) and target.is_dir()
    assert "full folder path" in app.apply_setting("storage.pictures_dir", "relative/path")
    app.apply_setting("storage.pictures_dir", "")
    assert app.settings.storage.pictures_dir == ""


def test_cloud_permission_cannot_be_turned_on_without_a_key(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    app.secrets.delete(GROQ_KEY)
    app.settings.ai.provider = "cloud"
    note = app.apply_setting("privacy.allow_cloud_providers", True)
    assert "no groq key" in note and app.settings.privacy.allow_cloud_providers is False


def test_the_settings_page_reports_the_key_without_showing_it(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    app.secrets.set(GROQ_KEY, "gsk_" + "b" * 40)
    info = app._settings_info()
    assert info["ai_key"] == "saved" and all("gsk_" not in v for v in info.values())
    app.settings_page.refresh()
    assert app.settings_page.remove_key.isEnabled()
    app.settings_page.action_requested.emit("remove_key")
    assert app.secrets.get(GROQ_KEY) is None and not app.settings_page.remove_key.isEnabled()


def test_settings_actions_report_back(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    app.settings_page.action_requested.emit("diagnostics")
    assert app.settings_page.status.text()
    app.settings_page.action_requested.emit("backup")
    assert "back" in app.settings_page.status.text()
    assert isinstance(app.secrets, MemoryStore)
