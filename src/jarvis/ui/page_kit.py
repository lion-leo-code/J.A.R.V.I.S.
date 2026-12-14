"""small building blocks shared by the memory, tasks and settings pages. all words lowercase;
text that comes from the user (names, notes, emails, tasks) is shown verbatim."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Property, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from jarvis.ui.components import Button, Label, Panel, TextInput
from jarvis.ui.tokens import COLORS, SPACING


class PageScroll(QWidget):
    """a page: heading, one line of explanation, then sections in a scroll area."""

    def __init__(self, title: str, subtitle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(SPACING.sm)
        outer.addWidget(Label(title, role="heading"))
        outer.addWidget(self._wrapped(Label(subtitle, tone="muted")))
        self.status = Label("", tone="accent")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self._layout = QVBoxLayout(body)
        self._layout.setContentsMargins(0, 0, SPACING.md, SPACING.md)
        self._layout.setSpacing(SPACING.md)
        self._layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.scroll = scroll

    @staticmethod
    def _wrapped(label: Label) -> Label:
        label.setWordWrap(True)
        return label

    def add(self, widget: QWidget) -> None:
        self._layout.insertWidget(self._layout.count() - 1, widget)

    def say(self, text: str) -> None:
        self.status.setText(text)


class Section(Panel):
    def __init__(self, title: str, hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__("panel", parent)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(SPACING.md, SPACING.md, SPACING.md, SPACING.md)
        self.body.setSpacing(SPACING.sm)
        self.body.addWidget(Label(title, role="data", tone="accent"))
        if hint:
            note = Label(hint, tone="muted")
            note.setWordWrap(True)
            self.body.addWidget(note)

    def add(self, widget: QWidget) -> None:
        self.body.addWidget(widget)

    def add_layout(self, layout: QHBoxLayout) -> None:
        self.body.addLayout(layout)


class ItemRow(QWidget):
    """one stored item: its text (verbatim), an optional dim second line, and buttons."""

    def __init__(self, text: str, sub: str = "", actions: list[tuple[str, str, Callable[[], None]]] | None = None,
                 dim: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(SPACING.sm)
        column = QVBoxLayout()
        column.setSpacing(0)
        main = Label("", tone="muted" if dim else "text")
        main.setWordWrap(True)
        main.set_verbatim(text)
        column.addWidget(main)
        if sub:
            small = Label("", tone="muted")
            small.setWordWrap(True)
            small.set_verbatim(sub)
            column.addWidget(small)
        row.addLayout(column, 1)
        for label, variant, callback in actions or []:
            button = Button(label, variant)
            button.clicked.connect(lambda _checked=False, cb=callback: cb())
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)


class ItemList(QWidget):
    """a column of ItemRows that can be rebuilt from scratch."""

    def __init__(self, empty_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._empty = empty_text
        self.count = 0

    def set_rows(self, rows: list[ItemRow]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.count = len(rows)
        if not rows:
            self._layout.addWidget(Label(self._empty, tone="muted"))
        for row in rows:
            self._layout.addWidget(row)


class AddRow(QWidget):
    """one or more inputs and an add button. `submitted` carries the typed values."""

    submitted = Signal(list)

    def __init__(self, placeholders: list[str], button: str = "add", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACING.sm)
        self.inputs = [TextInput(p) for p in placeholders]
        for field in self.inputs:
            row.addWidget(field, 1)
            field.returnPressed.connect(self._submit)
        self.button = Button(button, "primary")
        self.button.clicked.connect(self._submit)
        row.addWidget(self.button)

    def _submit(self) -> None:
        values = [f.text() for f in self.inputs]
        if any(v.strip() for v in values):
            self.submitted.emit(values)

    def clear(self) -> None:
        for field in self.inputs:
            field.clear()


class Toggle(QAbstractButton):
    """a sliding on/off switch. click it, or focus it and press space."""

    flipped = Signal(bool)
    SIZE = (46, 26)

    def __init__(self, on: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(*self.SIZE)
        self._knob = 1.0 if on else 0.0
        self._animation = QPropertyAnimation(self, b"knob", self)
        self._animation.setDuration(140)
        self.setChecked(on)
        self.clicked.connect(lambda _c=False: self._on_clicked())

    def _get_knob(self) -> float:
        return self._knob

    def _set_knob(self, value: float) -> None:
        self._knob = value
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _on_clicked(self) -> None:
        self._slide()
        self.flipped.emit(self.isChecked())

    def _slide(self) -> None:
        target = 1.0 if self.isChecked() else 0.0
        self.setAccessibleDescription("on" if self.isChecked() else "off")
        if not self.isVisible():
            self._set_knob(target)
            return
        self._animation.stop()
        self._animation.setStartValue(self._knob)
        self._animation.setEndValue(target)
        self._animation.start()

    def set_on(self, on: bool) -> None:
        """show a state without announcing a change."""
        blocked = self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(blocked)
        self._animation.stop()
        self._set_knob(1.0 if on else 0.0)
        self.setAccessibleDescription("on" if on else "off")

    def sizeHint(self) -> QSize:
        return QSize(*self.SIZE)

    def paintEvent(self, _event) -> None:
        width, height = self.width(), self.height()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._knob
        off, on = QColor(COLORS.panel_elevated), QColor(COLORS.blue)
        track = QColor(int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
                       int(off.blue() + (on.blue() - off.blue()) * t))
        edge = QColor(COLORS.cyan) if self.hasFocus() else QColor(COLORS.cyan if t > 0.5 else COLORS.border_strong)
        painter.setPen(QPen(edge, 2 if self.hasFocus() else 1))
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(1, 1, width - 2, height - 2), height / 2 - 1, height / 2 - 1)
        pad = 4
        diameter = height - 2 * pad
        x = pad + (width - 2 * pad - diameter) * t
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS.text) if t > 0.5 else QColor(COLORS.text_muted))
        painter.drawEllipse(QRectF(x, pad, diameter, diameter))
        painter.end()
