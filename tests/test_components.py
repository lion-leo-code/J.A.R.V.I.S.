import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.ui.components import Button, Label, Panel, Separator, TextInput
from jarvis.ui.theme import apply_theme


@pytest.fixture(scope="module", autouse=True)
def _theme(qapp):
    apply_theme(qapp)


def test_label_lowercases_authored_text_everywhere():
    label = Label("System Online")
    assert label.text() == "system online"
    label.setText("Task COMPLETED")
    assert label.text() == "task completed"
    label.setToolTip("Open The Settings")
    label.setAccessibleName("Status Label")
    assert label.toolTip() == "open the settings"
    assert label.accessibleName() == "status label"


def test_label_keeps_protected_spans_and_never_reads_html():
    label = Label('Saved To "Q3 Report.XLSX" At https://Example.com/A')
    assert label.text() == 'saved to "Q3 Report.XLSX" at https://Example.com/A'
    html = Label("<B>Bold</B>")
    assert html.text() == "<b>bold</b>"
    assert html.textFormat() == Qt.TextFormat.PlainText


def test_label_fmt_and_verbatim_preserve_values():
    label = Label()
    label.set_fmt("Opened {name} From {src}", name="Budget.XLSX", src="Bob's Inbox")
    assert label.text() == "opened Budget.XLSX from Bob's Inbox"
    label.set_verbatim("Subject: Re: URGENT Question")
    assert label.text() == "Subject: Re: URGENT Question"


def test_label_roles_use_the_right_font_families():
    assert Label("a", role="heading").font().family() == "Space Grotesk"
    assert Label("a", role="body").font().family() == "Inter"
    assert Label("a", role="data").font().family() == "IBM Plex Sans"
    assert Label("a", role="title").font().pixelSize() > Label("a", role="body").font().pixelSize()


def test_label_tone_is_a_style_property():
    assert Label("a", tone="muted").property("tone") == "muted"


def test_button_text_tooltip_and_accessible_name_are_lowercase():
    button = Button("Send Email", "primary")
    assert button.text() == "send email"
    button.setToolTip("Sends The Draft")
    button.setAccessibleName("Send Button")
    assert button.toolTip() == "sends the draft"
    assert button.accessibleName() == "send button"
    assert button.property("variant") == "primary"


def test_button_fmt_verbatim_and_variant_change():
    button = Button()
    button.set_fmt("Open {name}", name="Notes.MD")
    assert button.text() == "open Notes.MD"
    button.set_verbatim("Reply To BOB")
    assert button.text() == "Reply To BOB"
    button.set_variant("danger")
    assert button.property("variant") == "danger"


def test_button_click_works_and_disabled_button_ignores_clicks():
    button = Button("go")
    clicks = []
    button.clicked.connect(lambda: clicks.append(1))
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    button.setEnabled(False)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert clicks == [1]


def test_text_input_lowercases_placeholder_but_never_user_typing():
    field = TextInput("Ask Jarvis Anything")
    assert field.placeholderText() == "ask jarvis anything"
    QTest.keyClicks(field, "Hello World, ASAP")
    assert field.text() == "Hello World, ASAP"
    field.setText("Pasted TEXT Stays")
    assert field.text() == "Pasted TEXT Stays"


def test_text_input_font_is_the_body_font():
    assert TextInput().font().family() == "Inter"


@pytest.mark.parametrize(
    "build",
    [
        lambda: Panel("nope"),
        lambda: Button("x", "nope"),
        lambda: Label("x", role="nope"),
        lambda: Label("x", tone="nope"),
    ],
)
def test_unknown_variants_are_rejected(build):
    with pytest.raises(ValueError):
        build()


def test_panel_variant_can_change():
    panel = Panel("panel")
    panel.set_variant("elevated")
    assert panel.property("variant") == "elevated"


def test_separator_is_one_pixel():
    assert Separator().height() == 1
    assert Separator(Qt.Orientation.Vertical).width() == 1