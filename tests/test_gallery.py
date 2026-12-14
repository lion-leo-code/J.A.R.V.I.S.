import dataclasses

import pytest
from PySide6.QtCore import qInstallMessageHandler

from jarvis.ui import gallery
from jarvis.ui.components import Button, Label, TextInput
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme
from jarvis.ui.tokens import COLORS, hex_to_rgb


@pytest.fixture(scope="module")
def window(qapp):
    apply_theme(qapp)
    built = gallery.build_gallery()
    built.resize(1560, 700)
    built.show()
    qapp.processEvents()
    return built


def _authored(window):
    """text widgets whose content is written by jarvis (not marked verbatim)."""
    for kind in (Label, Button, TextInput):
        for widget in window.findChildren(kind):
            if not widget.property("verbatim"):
                yield widget


def test_all_jarvis_authored_text_in_the_gallery_is_lowercase(window):
    checked = 0
    for widget in _authored(window):
        texts = [widget.toolTip(), widget.accessibleName()]
        if isinstance(widget, TextInput):
            texts.append(widget.placeholderText())
        else:
            texts.append(widget.text())
        for text in texts:
            assert is_clean(text), f"not lowercase: {text!r}"
            checked += bool(text)
    assert checked > 20  # the audit really looked at something


def test_verbatim_examples_keep_their_original_case(window):
    texts = [w.text() for w in window.findChildren(Label) if w.property("verbatim")]
    assert any("Budget-2026.XLSX" in t for t in texts)
    assert any("RE: Urgent Question" in t for t in texts)


def test_every_palette_colour_has_a_swatch(window):
    shown = {w.text().upper() for w in window.findChildren(Label) if w.text().startswith("#")}
    expected = {getattr(COLORS, f.name).upper() for f in dataclasses.fields(COLORS)}
    assert shown == expected


def test_every_button_variant_is_shown(window):
    variants = {b.property("variant") for b in window.findChildren(Button)}
    assert variants == {"default", "primary", "ghost", "danger"}
    assert any(not b.isEnabled() for b in window.findChildren(Button))


def test_window_fills_with_the_background_colour(window):
    pixel = window.grab().toImage().pixelColor(4, 4)
    assert (pixel.red(), pixel.green(), pixel.blue()) == hex_to_rgb(COLORS.background)


def test_building_the_gallery_causes_no_qt_warnings(qapp):
    messages: list[str] = []
    previous = qInstallMessageHandler(lambda _m, _c, text: messages.append(text))
    try:
        built = gallery.build_gallery()
        built.show()
        qapp.processEvents()
        built.close()
    finally:
        qInstallMessageHandler(previous)
    ignored = ("propagatesizehints",)
    problems = [m for m in messages if not any(i in m.lower() for i in ignored)]
    assert problems == []


def test_screenshot_option_writes_a_png(qapp, tmp_path):
    target = tmp_path / "gallery.png"
    assert gallery.main(["--shot", str(target)]) == 0
    assert target.exists() and target.stat().st_size > 5000