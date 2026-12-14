import dataclasses
import re

import pytest
from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QVBoxLayout

from jarvis.ui.components import Button, Panel
from jarvis.ui.theme import apply_theme, build_stylesheet
from jarvis.ui.tokens import COLORS, hex_to_rgb


@pytest.fixture(scope="module")
def themed(qapp):
    return apply_theme(qapp)


def _token_hexes() -> set[str]:
    return {getattr(COLORS, f.name).upper() for f in dataclasses.fields(COLORS)}


def test_stylesheet_has_no_font_declarations():
    # qss fonts would override the variable-font weights that are set in code
    assert "font" not in build_stylesheet().lower()


def test_stylesheet_uses_only_token_colours():
    css = build_stylesheet()
    allowed = _token_hexes()
    for found in re.findall(r"#[0-9A-Fa-f]{6}", css):
        assert found.upper() in allowed, f"{found} is not a design token"
    for r, g, b in re.findall(r"rgba\((\d+), (\d+), (\d+),", css):
        hex_value = f"#{int(r):02X}{int(g):02X}{int(b):02X}"
        assert hex_value in allowed, f"rgba base colour {hex_value} is not a design token"


def test_stylesheet_parses_without_qt_warnings(qapp):
    messages: list[str] = []
    previous = qInstallMessageHandler(lambda _mode, _ctx, text: messages.append(text))
    try:
        widget = Panel("panel")
        widget.setStyleSheet(build_stylesheet())
        widget.show()
        qapp.processEvents()
    finally:
        qInstallMessageHandler(previous)
    markers = ("qcssparser", "stylesheet", "unknown property", "unknown color")
    problems = [m for m in messages if any(k in m.lower() for k in markers)]
    assert problems == []


def test_apply_theme_loads_fonts_and_sets_default_font(qapp, themed):
    assert themed.ok
    assert qapp.font().family() == "Inter"
    assert qapp.styleSheet() == build_stylesheet()


def _centre(widget, qapp) -> QColor:
    widget.resize(200, 100)
    widget.show()
    qapp.processEvents()
    return widget.grab().toImage().pixelColor(100, 50)


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        ("window", COLORS.background),
        ("panel", COLORS.panel),
        ("elevated", COLORS.panel_elevated),
    ],
)
def test_panel_variants_render_their_token_colour(qapp, themed, variant, expected):
    colour = _centre(Panel(variant), qapp)
    assert (colour.red(), colour.green(), colour.blue()) == hex_to_rgb(expected)


def test_primary_button_is_a_translucent_blue_over_the_panel(qapp, themed):
    parent = Panel("panel")
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(20, 20, 20, 20)
    button = Button("run task", "primary")
    layout.addWidget(button)
    parent.resize(300, 120)
    parent.show()
    qapp.processEvents()
    pixel = parent.grab().toImage().pixelColor(button.x() + 6, button.y() + button.height() // 2)
    panel, blue = hex_to_rgb(COLORS.panel), hex_to_rgb(COLORS.blue)
    expected = tuple(round(0.35 * b + 0.65 * p) for b, p in zip(blue, panel, strict=True))
    got = (pixel.red(), pixel.green(), pixel.blue())
    assert all(abs(g - e) <= 3 for g, e in zip(got, expected, strict=True)), (got, expected)