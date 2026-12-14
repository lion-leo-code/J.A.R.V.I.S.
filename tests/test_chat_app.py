"""the app with a fake provider: the ui, the service and the state working together."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.ai.errors import ProviderUnavailableError
from jarvis.ai.types import UNREACHABLE, ProviderStatus
from jarvis.app import Application
from jarvis.core.secrets import GROQ_KEY, MemoryStore
from jarvis.core.state import AssistantState as S
from jarvis.ui.text import is_clean
from test_chat_service import FakeProvider, wait
from test_commands import FakeHardware


@pytest.fixture()
def make_app(qapp, tmp_path, monkeypatch):
    from jarvis.core import config

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    local = config.Settings()
    local.ai.provider = "ollama"  # these tests drive a fake local-style provider
    config.save(local)
    built = []

    def factory(provider):
        app = Application(qapp, provider=provider, hardware=FakeHardware(), secrets=MemoryStore())
        app.chat_service.COMPLETED_PULSE_MS = 20
        app.chat_service.ERROR_HOLD_MS = 20
        app.window.show()
        qapp.processEvents()
        built.append(app)
        return app

    yield factory
    for app in built:
        app.shutdown()
        app.window.close()


def send(app, text):
    app.window.chat.input.set_text(text)
    QTest.keyClick(app.window.chat.input.editor, Qt.Key.Key_Return)


def texts(app):
    return [m.text for m in app.window.conversation.messages]


def test_a_message_gets_a_streamed_reply(qapp, make_app):
    app = make_app(FakeProvider())
    send(app, "Hi There")
    assert wait(qapp, lambda: not app.chat_service.busy and "hello there" in texts(app))
    assert texts(app)[0] == "Hi There"
    assert not app.window.chat.input.busy
    assert app.window.chat.input.send_button.text() == "send"
    assert wait(qapp, lambda: app.state.state is S.IDLE)


def test_stop_button_appears_while_busy_and_stops(qapp, make_app):
    app = make_app(FakeProvider(block=True))
    send(app, "go")
    assert wait(qapp, lambda: app.window.chat.input.stoppable)
    assert app.window.chat.input.send_button.text() == "stop"
    assert app.window.conversation.messages[-1].text == "..."
    app.window.chat.input.send_button.click()
    assert wait(qapp, lambda: not app.chat_service.busy)
    assert not app.window.chat.input.busy
    assert texts(app)[-1] == "stopped." and "..." not in texts(app)
    assert app.state.state is S.IDLE


def test_ollama_down_shows_note_and_model_row(qapp, make_app):
    app = make_app(FakeProvider(error=ProviderUnavailableError("x"), status=ProviderStatus(UNREACHABLE)))
    send(app, "hi")
    assert wait(qapp, lambda: any("ollama is not running" in t for t in texts(app)))
    assert "..." not in texts(app)
    assert wait(qapp, lambda: app.window.system_panel.model.value.text() == "ollama offline")
    assert app.state.state is S.OFFLINE


def test_chat_is_restored_on_the_next_launch(qapp, make_app):
    app = make_app(FakeProvider())
    send(app, "remember me")
    assert wait(qapp, lambda: not app.chat_service.busy and len(texts(app)) == 2)
    app.shutdown()
    app.window.close()
    again = make_app(FakeProvider())
    assert texts(again) == ["remember me", "hello there"]


def test_new_chat_clears_the_view(qapp, make_app):
    app = make_app(FakeProvider())
    send(app, "a")
    assert wait(qapp, lambda: not app.chat_service.busy and len(texts(app)) == 2)
    app.window.chat.new_chat_requested.emit()
    assert texts(app) == [] and app.chat_service.conversation_id is None


def test_app_written_text_stays_lowercase(qapp, make_app):
    app = make_app(FakeProvider(error=ProviderUnavailableError("x"), status=ProviderStatus(UNREACHABLE)))
    send(app, "Hi")
    assert wait(qapp, lambda: len(texts(app)) == 2)
    assert is_clean(texts(app)[1])


def test_remove_last_and_stop_button_on_widgets(qapp):
    from jarvis.ui.chat_page import ChatPage

    page = ChatPage()
    page.begin_reply(waiting=True)
    page.append_reply("x")
    assert [m.text for m in page.conversation.messages] == ["x"]
    page.begin_reply(waiting=True)
    page.end_reply()
    assert len(page.conversation) == 1
    page.input.set_busy(True, stoppable=True)
    assert page.input.send_button.isEnabled()
    page.input.set_busy(False)
    assert page.input.send_button.text() == "send"


def test_cloud_not_allowed_means_no_ai_but_commands_still_work(qapp, tmp_path, monkeypatch):
    from jarvis.core import config

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = config.Settings()  # groq by default, cloud providers still off
    config.save(settings)
    app = Application(qapp, hardware=FakeHardware(), secrets=MemoryStore())
    try:
        assert app.window.system_panel.model.value.text() == "ai is off"
        notes = [m.text for m in app.window.conversation.messages]
        assert notes and "gsk_" in notes[0] and "console.groq.com/keys" in notes[0]
        send(app, "why is the sky blue")  # needs a model: nothing is sent anywhere
        assert wait(qapp, lambda: len(texts(app)) == 3)
        assert "paste your groq api key" in texts(app)[-1] and app.state.state is S.IDLE
        send(app, "set volume to 40")  # an offline command: no model needed
        assert wait(qapp, lambda: "volume set to 40%." in texts(app))
    finally:
        app.shutdown()
        app.window.close()


def test_cloud_model_is_labelled_in_the_panel(qapp, tmp_path, monkeypatch):
    from jarvis.core import config

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = config.Settings()
    settings.ai.provider = "cloud"
    settings.privacy.allow_cloud_providers = True
    config.save(settings)
    app = Application(qapp, provider=FakeProvider(), secrets=MemoryStore())
    try:
        assert app.window.system_panel.model.value.text().endswith("(cloud)")
    finally:
        app.shutdown()
        app.window.close()


def test_usage_shows_in_the_system_panel(qapp, make_app):
    app = make_app(FakeProvider(prompt_tokens=300))
    panel = app.window.system_panel
    assert panel.context.value.text() == "--"
    send(app, "hi")
    assert wait(qapp, lambda: panel.context.value.text() != "--")
    assert panel.context.value.text() == "307 / 4.1k"
    app.window.chat.new_chat_requested.emit()
    assert wait(qapp, lambda: panel.context.value.text() == "--")


def test_panel_usage_tones_and_speed(qapp):
    from jarvis.ui.system_panel import SystemPanel

    panel = SystemPanel()
    panel.show_usage(1000, 4096, 12.34)
    assert panel.context.value.text() == "1.0k / 4.1k" and panel.speed.value.text() == "12.3 tok/s"
    assert panel.context.value.property("tone") == "text"
    panel.show_usage(3300, 4096)
    assert panel.context.value.property("tone") == "accent"
    panel.show_usage(4000, 4096)
    assert panel.context.value.property("tone") == "error"
    panel.show_usage(0, 4096)
    assert panel.context.value.text() == "--" and panel.speed.value.text() == "--"


def test_offline_commands_never_reach_the_model(qapp, make_app):
    provider = FakeProvider()
    app = make_app(provider)
    app.tools.registry.get("volume_get")  # the tools are registered
    app.chat_service  # noqa: B018
    send(app, "volume up")
    assert wait(qapp, lambda: not app.chat_service.busy and len(texts(app)) == 2)
    assert provider.seen == []
    assert wait(qapp, lambda: app.state.state is S.IDLE)


KEY = "gsk_" + "a1B2c3D4" * 5


def test_pasting_a_groq_key_turns_the_ai_on_by_itself(qapp, tmp_path, monkeypatch):
    from jarvis.core import config

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    config.save(config.Settings())
    secrets = MemoryStore()
    app = Application(qapp, hardware=FakeHardware(), secrets=secrets)
    monkeypatch.setattr("jarvis.app.create_provider", lambda settings, secrets=None: FakeProvider())
    try:
        assert app.window.system_panel.model.value.text() == "ai is off"
        send(app, KEY)
        assert wait(qapp, lambda: "groq key saved. the ai is on." in texts(app))
        assert KEY not in " ".join(texts(app)) and "api key hidden" in texts(app)
        assert secrets.get(GROQ_KEY) == KEY
        saved = config.load().settings
        assert saved.privacy.allow_cloud_providers and saved.ai.provider == "cloud"
        assert app.window.system_panel.model.value.text().endswith("(cloud)")
        # the key is in no message of the saved conversation, and not in the settings file
        store = app.chat_service._store
        everything = " ".join(m.content for c in store.list() for m in store.messages(c.id))
        assert KEY not in everything and KEY not in config.paths.settings_file().read_text(encoding="utf-8")
    finally:
        app.shutdown()
        app.window.close()


def test_forgetting_the_key_turns_the_ai_off(qapp, tmp_path, monkeypatch):
    from jarvis.core import config

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    secrets = MemoryStore()
    secrets.set(GROQ_KEY, KEY)
    settings = config.Settings()
    settings.privacy.allow_cloud_providers = True
    config.save(settings)
    monkeypatch.setattr("jarvis.app.create_provider", lambda settings, secrets=None: FakeProvider())
    app = Application(qapp, hardware=FakeHardware(), secrets=secrets)
    try:
        assert app.chat_service is not None and app.window.system_panel.model.value.text().endswith("(cloud)")
        send(app, "forget my api key")
        assert wait(qapp, lambda: any("key removed" in t for t in texts(app)))
        assert secrets.get(GROQ_KEY) is None and not config.load().settings.privacy.allow_cloud_providers
        assert app.window.system_panel.model.value.text() == "ai is off"
        send(app, "hello there")
        assert wait(qapp, lambda: any("ai is off" in t for t in texts(app)[-2:]))
    finally:
        app.shutdown()
        app.window.close()


def test_a_failing_credential_manager_is_reported(qapp, tmp_path, monkeypatch):
    from jarvis.core import config
    from jarvis.core.secrets import SecretStoreError

    class Broken(MemoryStore):
        def set(self, name, value):
            raise SecretStoreError("nope")

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    config.save(config.Settings())
    app = Application(qapp, hardware=FakeHardware(), secrets=Broken())
    try:
        send(app, KEY)
        assert wait(qapp, lambda: any("credential manager" in t for t in texts(app)))
        assert not config.load().settings.privacy.allow_cloud_providers
    finally:
        app.shutdown()
        app.window.close()


def test_pictures_folder_can_be_chosen_from_the_chat(qapp, make_app, tmp_path):
    from jarvis.core import config

    app = make_app(FakeProvider())
    target = tmp_path / "My Pictures"
    send(app, f"save pictures in {target}")
    assert wait(qapp, lambda: any("will be saved in" in t for t in texts(app)))
    assert target.is_dir() and config.load().settings.storage.pictures_dir == str(target)
    assert app.pictures_dir() == target
    send(app, "save pictures in somewhere")
    assert wait(qapp, lambda: any("full folder path" in t for t in texts(app)))
    assert app.pictures_dir() == target


def test_the_default_pictures_folder_is_documents_pictures(monkeypatch, tmp_path):
    from jarvis.core import paths

    monkeypatch.delenv("JARVIS_HOME", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert paths.screenshots_dir() == tmp_path / "Documents" / "Pictures"
