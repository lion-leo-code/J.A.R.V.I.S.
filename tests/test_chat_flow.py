import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.app import Application
from jarvis.core.state import AssistantState, StateChanged
from jarvis.mock_backend import MockBackend, mock_reply
from jarvis.ui.text import is_clean


def wait_until(qapp, predicate, ms=4000):
    for _ in range(ms // 10):
        qapp.processEvents()
        if predicate():
            return True
        QTest.qWait(10)
    return predicate()


@pytest.fixture()
def app(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    built = Application(qapp, mock=True)
    built.COMPLETED_PULSE_MS = 30
    built._mock._delay = 10
    built._mock._chunk_ms = 1
    built.window.conversation.clear()
    built.show()
    qapp.processEvents()
    yield built
    built.shutdown()
    built.window.close()


def send(app, text):
    app.window.chat.input.set_text(text)
    QTest.keyClick(app.window.chat.input.editor, Qt.Key.Key_Return)


def test_full_round_trip_in_mock_mode(app, qapp):
    states = []
    app.bus.subscribe(StateChanged, lambda e: states.append(e.new))
    send(app, "Hello There")
    assert app.window.chat.input.busy
    assert app.state.state is AssistantState.THINKING
    assert wait_until(qapp, lambda: app.state.state is AssistantState.IDLE and not app.window.chat.input.busy)
    roles = [m.role for m in app.window.conversation.messages]
    assert roles == ["user", "assistant"]
    assert app.window.conversation.messages[0].text == "Hello There"
    assert app.window.conversation.messages[1].text == mock_reply("Hello There")
    assert states == [AssistantState.THINKING, AssistantState.COMPLETED, AssistantState.IDLE]
    assert wait_until(qapp, lambda: app.window.state_label.text() == "idle")


def test_second_message_while_busy_is_not_sent(app, qapp):
    send(app, "first")
    send(app, "second")
    assert app.window.chat.input.text() == "second"  # kept as a draft
    assert wait_until(qapp, lambda: not app.window.chat.input.busy)
    assert len(app.window.conversation) == 2


def test_input_is_focused_when_chat_is_shown(app, qapp):
    app.window.nav_panel.select("tasks")
    app.window.nav_panel.select("chat")
    qapp.processEvents()
    assert app.window.chat.input.editor.hasFocus() or app.window.chat.focusProxy() is app.window.chat.input.editor


def test_without_a_model_a_lowercase_note_is_shown(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    app = Application(qapp, use_ai=False)
    try:
        send(app, "Anyone There")
        qapp.processEvents()
        messages = app.window.conversation.messages
        assert [m.role for m in messages] == ["user", "system"]
        assert is_clean(messages[1].text)
        assert app.state.state is AssistantState.IDLE
        assert not app.window.chat.input.busy
    finally:
        app.shutdown()
        app.window.close()


def test_mock_backend_streams_then_finishes(qapp):
    backend = MockBackend(delay_ms=5, chunk_ms=1, chunk_size=3)
    seen, events = [], []
    backend.started.connect(lambda: events.append("started"))
    backend.chunk.connect(seen.append)
    backend.finished.connect(lambda: events.append("finished"))
    backend.reply("abc")
    assert wait_until(qapp, lambda: "finished" in events)
    assert events == ["started", "finished"]
    assert "".join(seen) == mock_reply("abc")
    assert len(seen) > 3 and not backend.running


def test_mock_backend_can_be_cancelled(qapp):
    backend = MockBackend(delay_ms=50, chunk_ms=1)
    events = []
    backend.finished.connect(lambda: events.append("finished"))
    backend.reply("x")
    backend.cancel()
    QTest.qWait(150)
    assert events == [] and not backend.running
