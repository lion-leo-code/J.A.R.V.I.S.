import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from jarvis.app import Application, run
from jarvis.core.state import AssistantState
from jarvis.ui.conversation import Message
from jarvis.ui.main_window import MainWindow
from jarvis.ui.overlay import OverlayWindow
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme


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


def test_overlay_is_frameless_on_top_and_hidden_by_default(app):
    flags = app.overlay.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert not app.overlay.isVisible() and not app.overlay_active


def test_showing_the_overlay_moves_the_chat_into_it(app, qapp):
    app.window.conversation.add_message(Message("user", "Keep Me"))
    app.show_overlay()
    qapp.processEvents()
    assert app.overlay.isVisible() and not app.window.isVisible()
    assert app.overlay_active
    assert app.window.chat.window() is app.overlay
    assert app.window.chat.conversation.messages[0].text == "Keep Me"


def test_overlay_is_centred_on_the_screen(app, qapp):
    app.show_overlay()
    qapp.processEvents()
    area = QGuiApplication.primaryScreen().availableGeometry()
    centre = app.overlay.geometry().center()
    assert abs(centre.x() - area.center().x()) <= 2
    assert abs(centre.y() - area.center().y()) <= 2


def test_escape_dismisses_and_restores_the_full_window(app, qapp):
    app.window.conversation.add_message(Message("user", "Still Here"))
    app.show_overlay()
    qapp.processEvents()
    app.overlay.activateWindow()
    QTest.keyClick(app.window.chat.input.editor, Qt.Key.Key_Escape)  # escape typed in the input
    qapp.processEvents()
    assert not app.overlay.isVisible() and app.window.isVisible() and not app.overlay_active
    assert app.window.stack.currentWidget() is app.window.chat
    assert app.window.chat.conversation.messages[0].text == "Still Here"


def test_expand_button_returns_to_the_full_window(app, qapp):
    app.show_overlay()
    app.overlay.expand_button.click()
    qapp.processEvents()
    assert app.window.isVisible() and not app.overlay.isVisible()


def test_hotkey_opens_the_overlay_and_closes_it_again(app, qapp):
    app.window.activateWindow()
    QTest.keyClick(app.window, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert app.overlay_active
    app.overlay.activateWindow()
    QTest.keyClick(app.overlay, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert not app.overlay_active and app.window.isVisible()


def test_closing_the_overlay_window_does_not_lose_the_chat(app, qapp):
    app.show_overlay()
    app.overlay.close()
    qapp.processEvents()
    assert not app.overlay_active and app.window.isVisible()
    assert app.window.stack.currentWidget() is app.window.chat


def test_show_and_dismiss_repeatedly_is_stable(app, qapp):
    for _ in range(5):
        app.show_overlay()
        qapp.processEvents()
        app.dismiss_overlay()
        qapp.processEvents()
    assert app.window.stack.currentWidget() is app.window.chat
    assert app.window.stack.count() == 4


def test_chatting_from_the_overlay_works(app, qapp):
    app.show_overlay()
    qapp.processEvents()
    app.window.chat.input.set_text("From Overlay")
    QTest.keyClick(app.window.chat.input.editor, Qt.Key.Key_Return)
    assert wait_until(qapp, lambda: app.state.state is AssistantState.IDLE and not app.window.chat.input.busy)
    roles = [m.role for m in app.window.conversation.messages]
    assert roles == ["user", "assistant"]
    assert wait_until(qapp, lambda: app.overlay.state_label.text() == "idle")


def test_overlay_text_is_lowercase(app):
    for text in (app.overlay.windowTitle(), app.overlay.title_label.text(),
                 app.overlay.hint_label.text(), app.overlay.expand_button.text(),
                 app.overlay.expand_button.toolTip()):
        assert is_clean(text)


def test_host_and_release_guard_against_misuse(qapp):
    apply_theme(qapp)
    overlay = OverlayWindow()
    with pytest.raises(RuntimeError):
        overlay.release()
    window = MainWindow()
    page = window.release_page("chat")
    overlay.host(page)
    with pytest.raises(RuntimeError):
        overlay.host(page)
    window.set_page("chat", overlay.release())
    assert window.stack.currentWidget() is page


def test_set_page_with_the_same_page_keeps_it_alive(qapp):
    apply_theme(qapp)
    window = MainWindow()
    window.set_page("chat", window.chat)
    assert window.stack.currentWidget() is window.chat
    assert window.stack.count() == 4


def test_bad_hotkey_text_is_reported(qapp):
    apply_theme(qapp)
    window = MainWindow()
    assert window.bind_overlay_hotkey("ctrl+space") is True
    assert window.bind_overlay_hotkey("") is False


def test_run_can_start_in_overlay_mode(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    assert run(["--selftest", "--overlay"]) == 0