import time
from datetime import datetime

import pytest

from jarvis.ui.conversation import MAX_BUBBLE_WIDTH, ConversationView, Message
from jarvis.ui.main_window import MainWindow
from jarvis.ui.mock_data import mock_conversation
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme


@pytest.fixture()
def view(qapp):
    apply_theme(qapp)
    built = ConversationView()
    built.resize(800, 500)
    built.show()
    qapp.processEvents()
    yield built
    built.close()


def _settle(qapp):
    for _ in range(3):
        qapp.processEvents()


def test_empty_view_shows_the_hint_and_adding_hides_it(view, qapp):
    assert view._empty.isVisibleTo(view) and len(view) == 0
    assert is_clean(view._empty.text())
    view.add_message(Message("user", "hi"))
    assert not view._empty.isVisibleTo(view) and len(view) == 1


def test_user_text_keeps_its_case_and_is_not_html(view):
    bubble = view.add_message(Message("user", "Hello <b>World</b> **x** from C:\\Users\\Me"))
    assert bubble.body.text() == "Hello <b>World</b> **x** from C:\\Users\\Me"
    assert bubble.body.textFormat().name == "PlainText"


def test_assistant_markdown_is_formatted_and_html_is_escaped(view):
    bubble = view.add_message(Message("assistant", "**Bold** <script>x</script> [go](https://a.com/x)"))
    html = bubble.body.text()
    assert bubble.body.textFormat().name == "RichText"
    assert "<b>Bold</b>" in html and "<script>" not in html and "&lt;script&gt;" in html
    assert 'href="https://a.com/x"' in html and "**" not in html
    assert bubble.text == "**Bold** <script>x</script> [go](https://a.com/x)"  # the raw text is kept


def test_links_open_only_when_safe(monkeypatch):
    from jarvis.ui import conversation

    opened = []
    monkeypatch.setattr(conversation.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    assert conversation.open_link("https://example.com/a")
    assert conversation.open_link("mailto:a@b.co")
    for bad in ("javascript:alert(1)", "file:///C:/x", "data:text/html,x", "ms-settings:", ""):
        assert not conversation.open_link(bad)
    assert opened == ["https://example.com/a", "mailto:a@b.co"]


def test_assistant_link_is_wired_to_the_opener(view):
    bubble = view.add_message(Message("assistant", "see https://example.com"))
    assert not bubble.body.openExternalLinks()


def test_sender_labels_are_lowercase_and_time_is_shown(view):
    stamp = datetime(2026, 12, 10, 9, 5)
    a = view.add_message(Message("assistant", "x", stamp))
    u = view.add_message(Message("user", "x"))
    assert a.sender_label.text() == "jarvis  09:05"
    assert u.sender_label.text() == "you"
    assert is_clean(a.sender_label.text()) and is_clean(u.sender_label.text())


def test_unknown_role_is_rejected():
    with pytest.raises(ValueError):
        Message("robot", "x")


def test_user_bubbles_sit_right_and_assistant_bubbles_left(view, qapp):
    u = view.add_message(Message("user", "short question"))
    a = view.add_message(Message("assistant", "short answer"))
    _settle(qapp)
    centre = view.viewport().width() / 2
    assert u.mapTo(view.viewport(), u.rect().center()).x() > centre
    assert a.mapTo(view.viewport(), a.rect().center()).x() < centre


def test_short_text_gets_a_narrow_bubble_and_long_text_wraps(view, qapp):
    short = view.add_message(Message("assistant", "ok"))
    long = view.add_message(Message("assistant", "word " * 400))
    _settle(qapp)
    assert short.width() < 200
    assert long.width() <= MAX_BUBBLE_WIDTH
    assert long.height() > short.height() * 5


def test_bubbles_shrink_in_a_narrow_window(view, qapp):
    bubble = view.add_message(Message("assistant", "word " * 100))
    view.resize(360, 500)
    _settle(qapp)
    assert bubble.width() <= view.viewport().width()


def test_view_follows_new_messages_when_at_the_bottom(view, qapp):
    for i in range(40):
        view.add_message(Message("assistant", f"line {i}\n" * 3))
        _settle(qapp)
    assert view.verticalScrollBar().maximum() > 0
    assert view.at_bottom


def test_view_does_not_jump_when_the_reader_scrolled_up(view, qapp):
    for i in range(40):
        view.add_message(Message("assistant", f"line {i}\n" * 3))
    _settle(qapp)
    view.verticalScrollBar().setValue(0)
    _settle(qapp)
    view.add_message(Message("assistant", "new"))
    _settle(qapp)
    assert view.verticalScrollBar().value() == 0


def test_sending_a_message_jumps_back_to_the_bottom(view, qapp):
    for i in range(40):
        view.add_message(Message("assistant", f"line {i}\n" * 3))
    _settle(qapp)
    view.verticalScrollBar().setValue(0)
    _settle(qapp)
    view.add_message(Message("user", "me"))
    _settle(qapp)
    assert view.at_bottom


def test_append_to_last_streams_text(view, qapp):
    bubble = view.add_message(Message("assistant", "he"))
    view.append_to_last("llo")
    assert bubble.text == "hello" and "hello" in bubble.body.text()
    assert view.messages[-1].text == "hello"


def test_append_with_no_messages_is_an_error(view):
    with pytest.raises(ValueError):
        view.append_to_last("x")


def test_clear_removes_everything_and_restores_the_hint(view, qapp):
    view.add_messages(mock_conversation())
    view.clear()
    _settle(qapp)
    assert len(view) == 0 and view._empty.isVisibleTo(view)
    view.add_message(Message("user", "again"))
    assert len(view) == 1


def test_mock_conversation_loads_with_all_roles(view):
    view.add_messages(mock_conversation())
    assert {m.role for m in view.messages} == {"user", "assistant", "system"}


def test_many_messages_build_quickly(view, qapp):
    start = time.perf_counter()
    for i in range(300):
        view.add_message(Message("assistant" if i % 2 else "user", f"message number {i} " * 5))
    _settle(qapp)
    assert time.perf_counter() - start < 8
    assert len(view) == 300


def test_main_window_chat_page_is_the_conversation_view(qapp):
    apply_theme(qapp)
    window = MainWindow()
    assert window.stack.currentWidget() is window.chat
    assert window.chat.conversation is window.conversation
    window.close()
