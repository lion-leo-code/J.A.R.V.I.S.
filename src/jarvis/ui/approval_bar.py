"""asks the user before jarvis runs a tool the model chose. it sits above the input and stays
hidden until a request arrives. the words are lowercase; what jarvis would do is shown verbatim."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from jarvis.ui.components import Button, Label
from jarvis.ui.tokens import SPACING


class ApprovalBar(QWidget):
    answered = Signal(str)  # "once", "session" or "deny"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = Label("", tone="accent")
        self._summary = Label("", tone="muted")
        self._summary.setWordWrap(True)
        self.detail = QPlainTextEdit()  # long text to review, such as the code of a new skill (shown as written)
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(240)
        self.detail.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.allow = Button("allow once", "primary")
        self.session = Button("allow for this session", "ghost")
        self.deny = Button("deny", "danger")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING.sm)
        layout.addWidget(self._title)
        layout.addWidget(self._summary)
        layout.addWidget(self.detail)
        row = QHBoxLayout()
        row.setSpacing(SPACING.sm)
        row.addWidget(self.allow)
        row.addWidget(self.session)
        row.addWidget(self.deny)
        row.addStretch(1)
        layout.addLayout(row)
        self.allow.clicked.connect(lambda: self._answer("once"))
        self.session.clicked.connect(lambda: self._answer("session"))
        self.deny.clicked.connect(lambda: self._answer("deny"))
        self.hide()

    def ask(self, summary: str, risk: str, can_remember: bool, detail: str = "") -> None:
        self._title.setText("jarvis wants to do this" if risk != "dangerous" else "jarvis wants to do this (risky)")
        self._summary.set_verbatim(summary)
        self.session.setVisible(can_remember)
        self.detail.setPlainText(detail)
        self.detail.setVisible(bool(detail))
        self.show()

    def dismiss(self) -> None:
        self.hide()

    def _answer(self, answer: str) -> None:
        self.hide()
        self.answered.emit(answer)
