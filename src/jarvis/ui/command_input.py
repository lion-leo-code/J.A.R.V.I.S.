"""the command input: where the user types to jarvis.

- enter sends, shift+enter (or ctrl+enter sends too) starts a new line
- up/down at the first/last line step through earlier messages; the unsent draft comes back
- the box grows with its text up to a few lines, then scrolls
- while jarvis is busy the user can keep typing, but nothing is sent
- what the user types is never changed (the lowercase rule only covers text jarvis writes)
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from jarvis.ui.components import Button, Label, TextArea
from jarvis.ui.tokens import SPACING

MAX_LINES = 6
MAX_CHARS = 20_000
MAX_HISTORY = 100
_V_PAD = SPACING.sm + 1  # style sheet padding plus border, top and bottom


class _Editor(TextArea):
    send_requested = Signal()
    history_previous = Signal()
    history_next = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if mods & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
            else:
                self.send_requested.emit()
            return
        plain = not (mods & ~Qt.KeyboardModifier.KeypadModifier)
        if plain and key == Qt.Key.Key_Up and self._on_line(first=True):
            self.history_previous.emit()
            return
        if plain and key == Qt.Key.Key_Down and self._on_line(first=False):
            self.history_next.emit()
            return
        super().keyPressEvent(event)

    def _on_line(self, first: bool) -> bool:
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        block = cursor.block()
        layout = block.layout()
        line_no = layout.lineForTextPosition(cursor.positionInBlock()).lineNumber()
        if first:
            return block.blockNumber() == 0 and line_no <= 0
        last_block = block.blockNumber() == self.document().blockCount() - 1
        return last_block and line_no >= layout.lineCount() - 1


class CommandInput(QWidget):
    submitted = Signal(str)
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._history: list[str] = []
        self._cursor: int | None = None  # None = editing a fresh message
        self._draft = ""
        self._busy = False
        self._stoppable = False

        self.hint = Label("", role="data", tone="error")
        self.hint.hide()
        self.editor = _Editor("ask jarvis anything")
        self.editor.setAccessibleName("message to jarvis")
        self.send_button = Button("send", "primary")
        self.send_button.setToolTip("send (enter)")
        self.send_button.setEnabled(False)

        row = QHBoxLayout()
        row.setSpacing(SPACING.sm)
        row.addWidget(self.editor, 1)
        row.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignBottom)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING.xs)
        layout.addWidget(self.hint)
        layout.addLayout(row)

        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.send_requested.connect(self.submit)
        self.editor.history_previous.connect(self._previous)
        self.editor.history_next.connect(self._next)
        self.send_button.clicked.connect(self._on_button)
        self._fit()

    # -- public ----------------------------------------------------------------

    @property
    def history(self) -> list[str]:
        return list(self._history)

    @property
    def busy(self) -> bool:
        return self._busy

    def text(self) -> str:
        return self.editor.toPlainText()

    def set_text(self, text: str) -> None:
        self.editor.setPlainText(text)
        self.editor.moveCursor(self.editor.textCursor().MoveOperation.End)

    def focus_input(self) -> None:
        self.editor.setFocus()

    def set_busy(self, busy: bool, stoppable: bool = False) -> None:
        """while busy nothing is sent. when stoppable, the button becomes a stop button."""
        self._busy = busy
        self._stoppable = busy and stoppable
        self.editor.setPlaceholderText("jarvis is working..." if busy else "ask jarvis anything")
        if self._stoppable:
            self.send_button.setText("stop")
            self.send_button.setToolTip("stop the reply")
        else:
            self.send_button.setText("send")
            self.send_button.setToolTip("jarvis is working" if busy else "send (enter)")
        self._update_send_enabled()

    @property
    def stoppable(self) -> bool:
        return self._stoppable

    def show_hint(self, text: str) -> None:
        self.hint.setText(text)
        self.hint.show()

    def submit(self) -> bool:
        """send the current text. returns True if a message was actually sent."""
        text = self.editor.toPlainText().rstrip()
        if not text.strip() or self._busy:
            return False
        if len(text) > MAX_CHARS:
            self.show_hint(f"message too long ({len(text)} of {MAX_CHARS} characters)")
            return False
        if not self._history or self._history[-1] != text:
            self._history.append(text)
            del self._history[:-MAX_HISTORY]
        self._cursor = None
        self._draft = ""
        self.editor.clear()
        self.hint.hide()
        self.submitted.emit(text)
        return True

    # -- internals -------------------------------------------------------------

    def _on_button(self) -> None:
        if self._stoppable:
            self.stop_requested.emit()
        else:
            self.submit()

    def _update_send_enabled(self) -> None:
        if self._stoppable:
            self.send_button.setEnabled(True)
            return
        self.send_button.setEnabled(not self._busy and bool(self.editor.toPlainText().strip()))

    def _on_text_changed(self) -> None:
        self._update_send_enabled()
        self._fit()
        if self.hint.isVisibleTo(self):
            self.hint.hide()

    def _fit(self) -> None:
        lines = max(1, min(MAX_LINES, int(self.editor.document().size().height())))
        self.editor.setFixedHeight(lines * self.editor.fontMetrics().lineSpacing() + 2 * _V_PAD)
        # a scrollbar only once the box has stopped growing
        self.editor.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if lines >= MAX_LINES
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _show_history(self, text: str) -> None:
        self.editor.blockSignals(True)
        self.set_text(text)
        self.editor.blockSignals(False)
        self._on_text_changed()

    def _previous(self) -> None:
        if not self._history:
            return
        if self._cursor is None:
            self._draft = self.editor.toPlainText()
            self._cursor = len(self._history) - 1
        elif self._cursor > 0:
            self._cursor -= 1
        else:
            return
        self._show_history(self._history[self._cursor])

    def _next(self) -> None:
        if self._cursor is None:
            return
        if self._cursor < len(self._history) - 1:
            self._cursor += 1
            self._show_history(self._history[self._cursor])
        else:
            self._cursor = None
            self._show_history(self._draft)
