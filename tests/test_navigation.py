import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QWidget

from jarvis.ui.main_window import MainWindow
from jarvis.ui.navigation import NAV_ITEMS, NavItem, NavPanel
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme


@pytest.fixture()
def window(qapp):
    apply_theme(qapp)
    built = MainWindow()
    built.show()
    qapp.processEvents()
    yield built
    built.close()


def test_exactly_one_section_is_selected_and_chat_is_first(window):
    nav = window.nav_panel
    assert nav.current == "chat" == window.current_page
    checked = [k for k in nav.keys if nav.button(k).isChecked()]
    assert checked == ["chat"]


def test_clicking_a_section_switches_the_page(window):
    nav = window.nav_panel
    seen = []
    nav.selected.connect(seen.append)
    nav.button("memory").click()
    assert nav.current == "memory"
    assert seen == ["memory"]
    assert window.stack.currentWidget() is window._pages["memory"]
    assert [k for k in nav.keys if nav.button(k).isChecked()] == ["memory"]


def test_selecting_the_current_section_again_does_not_emit(window):
    seen = []
    window.nav_panel.selected.connect(seen.append)
    window.nav_panel.select("chat")
    assert seen == []


def test_arrow_keys_move_the_selection(window, qapp):
    nav = window.nav_panel
    nav.button("chat").setFocus()
    QTest.keyClick(nav.button("chat"), Qt.Key.Key_Down)
    qapp.processEvents()
    assert nav.current == "tasks"
    QTest.keyClick(nav.button("tasks"), Qt.Key.Key_Up)
    qapp.processEvents()
    assert nav.current == "chat"


@pytest.mark.parametrize("index, key", [(1, "chat"), (2, "tasks"), (3, "memory"), (4, "settings")])
def test_ctrl_number_shortcuts_jump_to_a_section(window, qapp, index, key):
    window.activateWindow()
    QTest.keyClick(window, getattr(Qt.Key, f"Key_{index}"), Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert window.current_page == key


def test_selected_button_gets_the_selected_property(window):
    nav = window.nav_panel
    nav.select("tasks")
    assert nav.button("tasks").property("selected") is True
    assert nav.button("chat").property("selected") is False


def test_unknown_section_is_rejected(window):
    with pytest.raises(KeyError):
        window.nav_panel.select("nope")
    with pytest.raises(KeyError):
        window.set_page("nope", QWidget())


def test_pages_can_be_replaced_and_shown_when_current(window):
    page = QLabel("real chat page")
    window.set_page("chat", page)
    assert window.stack.currentWidget() is page
    assert window.stack.count() == len(NAV_ITEMS)


def test_replacing_a_hidden_page_does_not_steal_the_view(window):
    window.nav_panel.select("tasks")
    window.set_page("chat", QLabel("x"))
    assert window.stack.currentWidget() is window._pages["tasks"]


def test_navigation_text_is_lowercase(window):
    nav = window.nav_panel
    for key in nav.keys:
        assert is_clean(nav.button(key).text())
        assert is_clean(nav.button(key).toolTip())


def test_empty_navigation_is_rejected(qapp):
    with pytest.raises(ValueError):
        NavPanel(items=())


def test_custom_items_work(qapp):
    apply_theme(qapp)
    nav = NavPanel(items=(NavItem("a", "alpha"), NavItem("b", "beta")))
    assert nav.keys == ("a", "b")
    nav.select("b")
    assert nav.current == "b"