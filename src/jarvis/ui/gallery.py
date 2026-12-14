"""component gallery: every design-system element in one window, for reviewing the look.

    .\\.venv\\Scripts\\python.exe -m jarvis.ui.gallery
    .\\.venv\\Scripts\\python.exe -m jarvis.ui.gallery --shot gallery.png    (save a picture)

widgets that intentionally show text with its original case are marked with the dynamic
property verbatim=True so tests can tell them apart from jarvis-authored text.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from jarvis.core.state import AssistantState
from jarvis.ui.components import Button, Label, Panel, Separator, TextInput
from jarvis.ui.reactor import ReactorWidget
from jarvis.ui.text import ui_text
from jarvis.ui.theme import apply_theme
from jarvis.ui.tokens import COLORS, RADIUS, SPACING


def _verbatim(label: Label, text: str) -> Label:
    label.set_verbatim(text)
    label.setProperty("verbatim", True)
    return label


def _section(title: str) -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(SPACING.xs)
    layout.addWidget(Label(title, role="data", tone="accent"))
    layout.addWidget(Separator())
    return box


def _swatch(name: str, value: str) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(SPACING.md)
    chip = QFrame()
    chip.setFixedSize(36, 36)
    chip.setStyleSheet(
        f"background: {value}; border: 1px solid {COLORS.border_strong}; "
        f"border-radius: {RADIUS.md}px;"
    )
    text = QVBoxLayout()
    text.setSpacing(0)
    text.addWidget(Label(name.replace("_", " ")))
    text.addWidget(_verbatim(Label(role="data", tone="muted"), value))
    row.addWidget(chip)
    row.addLayout(text)
    row.addStretch(1)
    return box


def _column(*parts: QWidget | QHBoxLayout | QGridLayout) -> QVBoxLayout:
    column = QVBoxLayout()
    column.setSpacing(SPACING.xl)
    for part in parts:
        if isinstance(part, QWidget):
            column.addWidget(part)
        else:
            column.addLayout(part)
    column.addStretch(1)
    return column


def build_gallery() -> QWidget:
    root = Panel("window")
    outer = QVBoxLayout(root)
    outer.setContentsMargins(SPACING.xxl, SPACING.xl, SPACING.xxl, SPACING.xl)
    outer.setSpacing(SPACING.xl)

    header = QVBoxLayout()
    header.setSpacing(0)
    header.addWidget(Label("jarvis", role="title", tone="accent"))
    header.addWidget(Label("design system gallery", tone="muted"))
    outer.addLayout(header)

    # left column: colour, typography, label tones
    colours = _section("colour")
    grid = QGridLayout()
    grid.setHorizontalSpacing(SPACING.xl)
    grid.setVerticalSpacing(SPACING.md)
    fields = dataclasses.fields(COLORS)
    for index, field in enumerate(fields):
        grid.addWidget(_swatch(field.name, getattr(COLORS, field.name)), index // 2, index % 2)
    colours.layout().addLayout(grid)

    type_box = _section("typography")
    type_box.layout().addWidget(Label("personal intelligence system", role="title"))
    type_box.layout().addWidget(Label("task completed. 3 steps executed.", role="heading"))
    type_box.layout().addWidget(Label("body text in inter for conversations and results"))
    type_box.layout().addWidget(Label("cpu 12%   ram 41%   connectivity ok", role="data", tone="muted"))

    tones = _section("label tones")
    tone_row = QHBoxLayout()
    for tone in ("text", "muted", "accent", "success", "error"):
        tone_row.addWidget(Label(tone, tone=tone))
    tone_row.addStretch(1)
    tones.layout().addLayout(tone_row)

    # right column: buttons, input, panels, lowercase rule
    buttons = _section("buttons")
    button_row = QHBoxLayout()
    for variant in ("default", "primary", "ghost", "danger"):
        button_row.addWidget(Button(variant, variant))
    disabled = Button("disabled")
    disabled.setEnabled(False)
    button_row.addWidget(disabled)
    button_row.addStretch(1)
    buttons.layout().addLayout(button_row)

    inputs = _section("input")
    inputs.layout().addWidget(TextInput("Ask Jarvis Anything"))
    typed = TextInput()
    typed.setText("What I Typed Keeps Its Case")
    typed.setProperty("verbatim", True)
    inputs.layout().addWidget(typed)

    panels = _section("panels")
    panel_row = QHBoxLayout()
    for variant in ("window", "panel", "elevated"):
        card = Panel(variant)
        card.setMinimumHeight(64)
        inner = QVBoxLayout(card)
        inner.addWidget(Label(variant, tone="muted"), alignment=Qt.AlignmentFlag.AlignCenter)
        panel_row.addWidget(card)
    panels.layout().addLayout(panel_row)

    rule = _section("lowercase rule")
    authored = Label()
    authored.set_fmt("Opened {name} From {folder}", name="Budget-2026.XLSX", folder="C:\\My Docs")
    authored.setProperty("verbatim", True)  # contains real file and folder names
    rule.layout().addWidget(authored)
    rule.layout().addWidget(Label("Written By Jarvis: Lowercased Automatically"))
    rule.layout().addWidget(_verbatim(Label(tone="muted"), "Subject: RE: Urgent Question (external)"))

    reactor = _section("reactor")
    big = ReactorWidget()
    big.setFixedSize(280, 280)
    reactor.layout().addWidget(big, 0, Qt.AlignmentFlag.AlignHCenter)
    sizes = QHBoxLayout()
    sizes.setSpacing(SPACING.lg)
    for px in (140, 96, 72, 56, 40, 28):
        small = ReactorWidget()
        small.setFixedSize(px, px)
        sizes.addWidget(small, 0, Qt.AlignmentFlag.AlignVCenter)
    sizes.addStretch(1)
    reactor.layout().addLayout(sizes)
    states = QGridLayout()
    states.setHorizontalSpacing(SPACING.md)
    states.setVerticalSpacing(SPACING.xs)
    for index, state in enumerate(AssistantState):
        tile = ReactorWidget(state)
        tile.setFixedSize(64, 64)
        states.addWidget(tile, 0, index, Qt.AlignmentFlag.AlignHCenter)
        mini = ReactorWidget(state)
        mini.setFixedSize(28, 28)
        states.addWidget(mini, 1, index, Qt.AlignmentFlag.AlignHCenter)
        states.addWidget(Label(state.value, role="data", tone="muted"), 2, index,
                         Qt.AlignmentFlag.AlignHCenter)
    reactor.layout().addLayout(states)

    body = QHBoxLayout()
    body.setSpacing(SPACING.xxl)
    body.addLayout(_column(colours, type_box, tones), 5)
    body.addLayout(_column(buttons, inputs, panels, rule), 6)
    body.addLayout(_column(reactor), 6)
    outer.addLayout(body, 1)
    return root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shot", help="save a png here instead of opening a window")
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    result = apply_theme(app)
    if not result.ok:
        print("warning: fonts missing, run scripts\\fetch_fonts.py:", ", ".join(result.missing))
    window = build_gallery()
    window.setWindowTitle(ui_text("jarvis design system gallery"))
    window.resize(1600, 840)
    window.show()
    if args.shot:
        app.processEvents()
        window.grab().save(args.shot)
        print("saved", args.shot)
        window.close()
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
