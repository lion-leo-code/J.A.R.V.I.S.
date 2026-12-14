"""the chat page: conversation on top, command input below.

the page only handles what the user sees. when the user sends something it shows the message
and announces it with message_submitted; whoever owns the assistant (the app layer) answers
through begin_reply / append_reply / end_reply and system_note.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from jarvis.core.secrets import looks_like_api_key
from jarvis.ui.approval_bar import ApprovalBar
from jarvis.ui.command_input import CommandInput
from jarvis.ui.conversation import ConversationView, Message
from jarvis.ui.shortcuts import bind_shortcut
from jarvis.ui.text import ui_text
from jarvis.ui.tokens import SPACING


class ChatPage(QWidget):
    message_submitted = Signal(str)
    stop_requested = Signal()
    new_chat_requested = Signal()
    approval_answered = Signal(str)

    PLACEHOLDER = "..."

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.conversation = ConversationView()
        self.input = CommandInput()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING.md)
        layout.addWidget(self.conversation, 1)
        self.approval = ApprovalBar()
        layout.addWidget(self.approval)
        layout.addWidget(self.input)
        self.setFocusProxy(self.input.editor)
        self._placeholder = False  # an empty reply bubble is showing "..."
        self.input.submitted.connect(self._on_submitted)
        self.input.stop_requested.connect(self.stop_requested)
        self.approval.answered.connect(self.approval_answered)
        bind_shortcut(self, "Ctrl+N", self.new_chat_requested.emit)

    def focus_input(self) -> None:
        self.input.focus_input()

    def ask_approval(self, tool: str, summary: str, risk: str, can_remember: bool, detail: str = "") -> None:
        self.approval.ask(summary, risk, can_remember, detail)

    def set_busy(self, busy: bool, stoppable: bool = False) -> None:
        if not busy:
            self.approval.dismiss()
        self.input.set_busy(busy, stoppable)

    def system_note(self, text: str) -> None:
        """a note written by jarvis itself, so it is lowercased like all app text."""
        self.conversation.add_message(Message("system", ui_text(text)))

    def begin_reply(self, waiting: bool = False) -> None:
        """add the assistant's bubble. when waiting, it shows "..." until the first text arrives."""
        self.conversation.add_message(Message("assistant", self.PLACEHOLDER if waiting else "", datetime.now()))
        self._placeholder = waiting

    def append_reply(self, text: str) -> None:
        if self._placeholder:
            self.conversation.replace_last(text)
            self._placeholder = False
        else:
            self.conversation.append_to_last(text)

    def end_reply(self) -> None:
        self._drop_placeholder()
        self.focus_input()

    def _drop_placeholder(self) -> None:
        if self._placeholder:
            self.conversation.remove_last()
            self._placeholder = False

    def fail_reply(self, note: str) -> None:
        """the reply failed: drop an empty bubble and say why."""
        self._drop_placeholder()
        self.system_note(note)
        self.focus_input()

    def cancel_reply(self) -> None:
        self._drop_placeholder()
        self.system_note("stopped.")
        self.focus_input()

    def clear_conversation(self) -> None:
        self._placeholder = False
        self.conversation.clear()

    def _on_submitted(self, text: str) -> None:
        shown = "api key hidden" if looks_like_api_key(text) else text  # a pasted key is never displayed
        self.conversation.add_message(Message("user", shown, datetime.now()))
        self.message_submitted.emit(text)
