import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.ui.command_input import MAX_CHARS, MAX_HISTORY, MAX_LINES, CommandInput
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme


@pytest.fixture()
def box(qapp):
    apply_theme(qapp)
    built = CommandInput()
    built.resize(700, 120)
    built.show()
    built.focus_input()
    qapp.processEvents()
    sent: list[str] = []
    built.submitted.connect(sent.append)
    built.sent = sent
    yield built
    built.close()


def type_text(box, text):
    QTest.keyClicks(box.editor, text)


def press(box, key, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(box.editor, key, mods)


def test_enter_sends_and_clears(box):
    type_text(box, "Hello World")
    press(box, Qt.Key.Key_Return)
    assert box.sent == ["Hello World"]
    assert box.text() == ""


def test_typed_text_keeps_its_case(box):
    type_text(box, "MiXeD Case C:\\Users\\Me")
    assert box.text() == "MiXeD Case C:\\Users\\Me"


def test_shift_enter_adds_a_line_and_does_not_send(box):
    type_text(box, "a")
    press(box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    type_text(box, "b")
    assert box.sent == [] and box.text() == "a\nb"
    press(box, Qt.Key.Key_Return)
    assert box.sent == ["a\nb"]


def test_empty_and_whitespace_messages_are_not_sent(box):
    press(box, Qt.Key.Key_Return)
    type_text(box, "   ")
    press(box, Qt.Key.Key_Return)
    assert box.sent == []


def test_trailing_whitespace_is_trimmed(box):
    type_text(box, "hi  ")
    press(box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    press(box, Qt.Key.Key_Return)
    assert box.sent == ["hi"]


def test_send_button_follows_content_and_clicks_send(box):
    assert not box.send_button.isEnabled()
    type_text(box, "x")
    assert box.send_button.isEnabled()
    box.send_button.click()
    assert box.sent == ["x"] and not box.send_button.isEnabled()


def test_busy_blocks_sending_but_not_typing(box):
    box.set_busy(True)
    type_text(box, "later")
    press(box, Qt.Key.Key_Return)
    assert box.sent == [] and box.text() == "later"
    assert not box.send_button.isEnabled()
    assert is_clean(box.editor.placeholderText()) and "working" in box.editor.placeholderText()
    box.set_busy(False)
    assert box.send_button.isEnabled()
    press(box, Qt.Key.Key_Return)
    assert box.sent == ["later"]
    assert box.editor.placeholderText() == "ask jarvis anything"


def test_up_and_down_step_through_history_and_restore_the_draft(box):
    for word in ("one", "two", "three"):
        type_text(box, word)
        press(box, Qt.Key.Key_Return)
    type_text(box, "draft")
    press(box, Qt.Key.Key_Up)
    assert box.text() == "three"
    press(box, Qt.Key.Key_Up)
    assert box.text() == "two"
    press(box, Qt.Key.Key_Up)
    press(box, Qt.Key.Key_Up)  # already at the oldest
    assert box.text() == "one"
    press(box, Qt.Key.Key_Down)
    assert box.text() == "two"
    press(box, Qt.Key.Key_Down)
    press(box, Qt.Key.Key_Down)
    assert box.text() == "draft"
    press(box, Qt.Key.Key_Down)  # nothing newer
    assert box.text() == "draft"


def test_up_inside_a_multiline_message_moves_the_cursor_instead(box):
    type_text(box, "first")
    press(box, Qt.Key.Key_Return)
    type_text(box, "old")
    press(box, Qt.Key.Key_Return)
    type_text(box, "l1")
    press(box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    type_text(box, "l2")
    press(box, Qt.Key.Key_Up)  # cursor on line 2 -> moves to line 1, no history
    assert box.text() == "l1\nl2"
    press(box, Qt.Key.Key_Up)  # now on the first line -> history
    assert box.text() == "old"


def test_history_ignores_consecutive_duplicates_and_is_capped(box):
    for _ in range(3):
        type_text(box, "same")
        press(box, Qt.Key.Key_Return)
    assert box.history == ["same"]
    for i in range(MAX_HISTORY + 20):
        box.set_text(f"m{i}")
        box.submit()
    assert len(box.history) == MAX_HISTORY and box.history[-1] == f"m{MAX_HISTORY + 19}"


def test_box_grows_with_lines_and_stops_at_the_limit(box, qapp):
    one = box.editor.height()
    for _ in range(3):
        type_text(box, "x")
        press(box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    qapp.processEvents()
    assert box.editor.height() > one
    for _ in range(20):
        press(box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    qapp.processEvents()
    capped = box.editor.height()
    assert capped <= one + (MAX_LINES - 1) * box.editor.fontMetrics().lineSpacing()
    box.editor.clear()
    qapp.processEvents()
    assert box.editor.height() == one


def test_too_long_message_is_refused_with_a_hint(box):
    box.set_text("a" * (MAX_CHARS + 1))
    assert box.submit() is False
    assert box.sent == [] and box.hint.isVisibleTo(box)
    assert is_clean(box.hint.text())
    type_text(box, "b")  # editing clears the hint
    assert not box.hint.isVisibleTo(box)


def test_placeholder_tooltip_and_names_are_lowercase(box):
    for text in (box.editor.placeholderText(), box.send_button.text(),
                 box.send_button.toolTip(), box.editor.accessibleName()):
        assert is_clean(text)


def test_pasting_keeps_text_exactly(box):
    from PySide6.QtCore import QMimeData
    data = QMimeData()
    data.setText("Pasted LINE one\nSecond Line")
    box.editor.insertFromMimeData(data)
    assert box.text() == "Pasted LINE one\nSecond Line"