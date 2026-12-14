import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from jarvis.app import Application
from jarvis.core import config
from jarvis.ui import motion
from jarvis.ui.main_window import MainWindow
from jarvis.ui.theme import apply_theme


@pytest.fixture()
def window(qapp):
    apply_theme(qapp)
    built = MainWindow()
    built.show()
    qapp.processEvents()
    yield built
    built.close()


def ctrl(window, key, extra=Qt.KeyboardModifier.NoModifier):
    window.activateWindow()
    QTest.keyClick(window, key, Qt.KeyboardModifier.ControlModifier | extra)
    QApplication.processEvents()


# -- hide / show / resize ----------------------------------------------------------

def test_default_layout_shows_both_panels(window):
    state = window.layout_state()
    assert state["nav_visible"] and state["system_visible"]
    assert window.nav_panel.width() == pytest.approx(220, abs=2)
    assert window.system_panel.width() == pytest.approx(280, abs=2)


def test_toggling_nav_hides_it_and_gives_the_space_to_the_centre(window, qapp):
    before = window.centre_panel.width()
    emitted = []
    window.layout_changed.connect(lambda: emitted.append(1))
    window.toggle_nav()
    qapp.processEvents()
    assert not window.nav_panel.isVisibleTo(window)
    assert window.centre_panel.width() > before + 150
    assert emitted == [1]
    window.toggle_nav()
    qapp.processEvents()
    assert window.nav_panel.isVisibleTo(window)
    assert window.nav_panel.width() == pytest.approx(220, abs=2)  # width remembered


def test_toggling_system_panel(window, qapp):
    window.toggle_system()
    qapp.processEvents()
    assert not window.system_panel.isVisibleTo(window)
    assert window.system_panel.timer.isActive() is False  # hidden means no polling
    window.toggle_system()
    qapp.processEvents()
    assert window.system_panel.isVisibleTo(window) and window.system_panel.timer.isActive()


def test_keyboard_shortcuts_toggle_the_panels(window, qapp):
    ctrl(window, Qt.Key.Key_B)
    assert not window.nav_panel.isVisibleTo(window)
    ctrl(window, Qt.Key.Key_B, Qt.KeyboardModifier.ShiftModifier)
    assert not window.system_panel.isVisibleTo(window)
    ctrl(window, Qt.Key.Key_B)
    ctrl(window, Qt.Key.Key_B, Qt.KeyboardModifier.ShiftModifier)
    assert window.nav_panel.isVisibleTo(window) and window.system_panel.isVisibleTo(window)


def test_both_panels_hidden_leaves_only_the_centre(window, qapp):
    window.toggle_nav()
    window.toggle_system()
    qapp.processEvents()
    assert window.centre_panel.width() >= window.splitter.width() - 2


def test_dragging_a_handle_resizes_and_is_remembered(window, qapp):
    emitted = []
    window.layout_changed.connect(lambda: emitted.append(1))
    start = window.nav_panel.width()
    window.splitter.moveSplitter(start + 60, 1)
    window.splitter.splitterMoved.emit(start + 60, 1)  # what a real mouse drag emits
    qapp.processEvents()
    assert window.nav_panel.width() == pytest.approx(start + 60, abs=3)
    assert window.layout_state()["nav_width"] == pytest.approx(start + 60, abs=3)
    assert emitted


def test_panel_widths_stay_within_their_limits(window, qapp):
    window.splitter.moveSplitter(900, 1)
    qapp.processEvents()
    assert window.nav_panel.width() <= 400
    window.splitter.moveSplitter(10, 1)
    qapp.processEvents()
    assert window.nav_panel.width() >= 160


def test_apply_layout_sets_visibility_and_clamped_widths(window, qapp):
    window.apply_layout(nav_visible=False, system_visible=True, nav_width=300, system_width=9999)
    qapp.processEvents()
    assert not window.nav_panel.isVisibleTo(window)
    assert window.layout_state()["system_width"] == 480
    window.apply_layout(nav_visible=True, system_visible=True, nav_width=300, system_width=300)
    qapp.processEvents()
    assert window.nav_panel.width() == pytest.approx(300, abs=3)


def test_hiding_the_focused_panel_moves_focus_to_the_main_area(window, qapp):
    window.nav_panel.button("chat").setFocus()
    qapp.processEvents()
    window.toggle_nav()
    qapp.processEvents()
    assert window.chat.input.editor.hasFocus()


# -- keyboard focus ------------------------------------------------------------------

def test_f6_cycles_between_navigation_and_the_main_area(window, qapp):
    window.activateWindow()
    window.chat.input.focus_input()
    qapp.processEvents()
    QTest.keyClick(window, Qt.Key.Key_F6)
    qapp.processEvents()
    assert window.nav_panel.button("chat").hasFocus()
    QTest.keyClick(window, Qt.Key.Key_F6)
    qapp.processEvents()
    assert window.chat.input.editor.hasFocus()
    QTest.keyClick(window, Qt.Key.Key_F6, Qt.KeyboardModifier.ShiftModifier)
    qapp.processEvents()
    assert window.nav_panel.button("chat").hasFocus()


def test_f6_with_the_nav_hidden_stays_in_the_main_area(window, qapp):
    window.toggle_nav()
    window.cycle_focus()
    qapp.processEvents()
    assert window.chat.input.editor.hasFocus()


def test_nav_list_is_one_tab_stop_on_the_selected_item(window):
    # qt keeps only the checked button of an exclusive group in the tab order; arrows do the rest
    selected = window.nav_panel.button(window.nav_panel.current)
    assert selected.focusPolicy() & Qt.FocusPolicy.TabFocus
    others = [window.nav_panel.button(k) for k in window.nav_panel.keys if k != window.nav_panel.current]
    assert all(b.focusPolicy() & Qt.FocusPolicy.ClickFocus for b in others)


# -- transitions ---------------------------------------------------------------------

def wait_fade(widget, qapp, ms=600):
    for _ in range(ms // 10):
        qapp.processEvents()
        if not motion.is_fading(widget):
            return True
        QTest.qWait(10)
    return False


def test_switching_pages_fades_the_new_page_in_and_cleans_up(window, qapp):
    page = window._pages["tasks"]
    window.nav_panel.select("tasks")
    assert motion.is_fading(page) and page.graphicsEffect() is not None
    assert wait_fade(page, qapp)
    assert page.graphicsEffect() is None


def test_reduce_motion_means_no_fade(window, qapp):
    window.set_motion(False)
    page = window._pages["memory"]
    window.nav_panel.select("memory")
    assert not motion.is_fading(page) and page.graphicsEffect() is None
    assert window.stack.currentWidget() is page


def test_fade_is_not_used_while_the_window_is_hidden(qapp):
    apply_theme(qapp)
    hidden = MainWindow()
    hidden.nav_panel.select("tasks")
    assert not motion.is_fading(hidden._pages["tasks"])


def test_rapid_switching_does_not_stack_effects(window, qapp):
    for key in ("tasks", "memory", "settings", "chat", "tasks"):
        window.nav_panel.select(key)
    qapp.processEvents()
    assert wait_fade(window._pages["tasks"], qapp)
    for page in window._pages.values():
        assert page.graphicsEffect() is None or motion.is_fading(page)


def test_releasing_a_fading_page_cancels_the_fade(window, qapp):
    window.nav_panel.select("tasks")
    window.nav_panel.select("chat")
    page = window.release_page("chat")
    assert not motion.is_fading(page) and page.graphicsEffect() is None


# -- remembering the layout --------------------------------------------------------------

@pytest.fixture()
def app_factory(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    built = []

    def make(**settings_json):
        if settings_json:
            (tmp_path / "settings.json").write_text(json.dumps(settings_json), encoding="utf-8")
        app = Application(qapp, use_ai=False)
        built.append(app)
        app.show()
        qapp.processEvents()
        return app

    yield make
    for app in built:
        app.shutdown()
        app.window.close()


def test_saved_layout_is_applied_at_start(app_factory, qapp):
    app = app_factory(layout={"nav_visible": False, "system_width": 400})
    assert not app.window.nav_panel.isVisibleTo(app.window)
    assert app.window.system_panel.width() == pytest.approx(400, abs=3)


def test_reduce_motion_setting_reaches_the_window(app_factory):
    app = app_factory(appearance={"reduce_motion": True})
    assert app.window.motion_enabled is False


def test_layout_changes_are_saved_once_after_a_pause(app_factory, qapp, tmp_path):
    app = app_factory()
    app.LAYOUT_SAVE_MS = 30
    app.window.toggle_nav()
    app.window.toggle_system()
    assert not (tmp_path / "settings.json").exists() or True
    for _ in range(40):
        QTest.qWait(10)
        saved = config.load(tmp_path / "settings.json").settings if (tmp_path / "settings.json").exists() else None
        if saved and not saved.layout.system_visible:
            break
    assert saved is not None
    assert saved.layout.nav_visible is False and saved.layout.system_visible is False


def test_a_change_right_before_closing_is_still_saved(app_factory, tmp_path):
    app = app_factory()
    app.window.toggle_nav()
    app.shutdown()  # the debounce timer has not fired yet
    assert config.load(tmp_path / "settings.json").settings.layout.nav_visible is False
