"""the conversation view: a scrolling list of message bubbles.

- message text (what the user typed, what the model wrote) is shown exactly as given: it is
  user or external content, so the lowercase rule does not touch it. sender names and the
  empty-state hint are jarvis-authored and lowercase.
- what the user typed and system notes are plain text. the model's replies get a safe markdown
  subset (see ui/markdown.py): everything is html-escaped first, and links open only if they are
  http, https or mailto.
- the view follows new messages while the reader is at the bottom and leaves the scroll
  position alone once they have scrolled up.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from jarvis.ui import markdown
from jarvis.ui.components import Label
from jarvis.ui.tokens import SPACING

ROLES = ("user", "assistant", "system")
MAX_BUBBLE_WIDTH = 680
_PADDING = SPACING.md
_BOTTOM_SLACK = 4  # px from the bottom that still counts as "at the bottom"


@dataclass(frozen=True)
class Message:
    role: str
    text: str
    time: datetime | None = None

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"unknown message role: {self.role!r} (use one of {', '.join(ROLES)})")


def open_link(url: str) -> bool:
    """open a link from a reply in the default browser or mail app, only if it is a safe kind."""
    safe = markdown.safe_url(url)
    if not safe:
        return False
    return QDesktopServices.openUrl(QUrl(safe))


_SENDER = {"user": "you", "assistant": "jarvis", "system": "system"}


class MessageBubble(QFrame):
    def __init__(self, message: Message, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("bubble", message.role)
        self.role = message.role
        self._text = message.text

        layout = QVBoxLayout(self)
        layout.setContentsMargins(_PADDING, SPACING.sm, _PADDING, _PADDING)
        layout.setSpacing(SPACING.xs)

        self.sender_label = Label(_SENDER[message.role], role="data", tone="muted")
        if message.time is not None:
            self.sender_label.setText(f"{_SENDER[message.role]}  {message.time:%H:%M}")
        self.body = Label(role="body", tone="muted" if message.role == "system" else "text")
        self.body.setWordWrap(True)
        self.rich = message.role == "assistant"
        flags = Qt.TextInteractionFlag.TextSelectableByMouse
        if self.rich:
            flags |= Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
            self.body.setOpenExternalLinks(False)
            self.body.linkActivated.connect(open_link)
        self.body.setTextInteractionFlags(flags)
        layout.addWidget(self.sender_label)
        layout.addWidget(self.body)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.set_text(message.text)

    @property
    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        """replace the text (used while a reply is streaming in)."""
        self._text = text
        if self.rich:
            self.body.setTextFormat(Qt.TextFormat.RichText)
            QLabel.setText(self.body, markdown.to_html(text))
            sized = markdown.plain(text)
        else:
            self.body.set_verbatim(text)
            sized = text
        metrics = self.body.fontMetrics()
        widest = max((metrics.horizontalAdvance(line) for line in sized.split("\n")), default=0)
        if self.rich and ("```" in text or "\n|" in text or text.lstrip().startswith("|")):
            widest = MAX_BUBBLE_WIDTH  # code blocks and tables want room
        wanted = widest + 2 * _PADDING + 8
        wanted = max(wanted, self.sender_label.sizeHint().width() + 2 * _PADDING)
        self.setMaximumWidth(min(MAX_BUBBLE_WIDTH, wanted))
        self.updateGeometry()


class ConversationView(QScrollArea):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("conversation")

        self._bubbles: list[MessageBubble] = []
        self._stick = True

        content = QWidget()
        self._column = QVBoxLayout(content)
        self._column.setContentsMargins(SPACING.sm, SPACING.sm, SPACING.md, SPACING.sm)
        self._column.setSpacing(SPACING.md)
        self._empty = Label("ask jarvis anything", role="heading", tone="muted")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._column.addWidget(self._empty)
        self._column.addStretch(1)
        self.setWidget(content)

        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self._on_range_changed)
        bar.valueChanged.connect(self._on_value_changed)

    # -- content ---------------------------------------------------------------

    @property
    def messages(self) -> list[Message]:
        return [Message(b.role, b.text) for b in self._bubbles]

    def __len__(self) -> int:
        return len(self._bubbles)

    def add_message(self, message: Message) -> MessageBubble:
        bubble = MessageBubble(message)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if message.role == "user":
            row.addStretch(1)
            row.addWidget(bubble, 1000)
        elif message.role == "system":
            row.addStretch(1)
            row.addWidget(bubble, 1000)
            row.addStretch(1)
        else:
            row.addWidget(bubble, 1000)
            row.addStretch(1)
        # insert above the trailing stretch
        self._column.insertLayout(self._column.count() - 1, row)
        self._bubbles.append(bubble)
        self._empty.hide()
        if message.role == "user":
            self._stick = True  # sending a message always jumps to the bottom
        return bubble

    def add_messages(self, messages: list[Message]) -> None:
        for message in messages:
            self.add_message(message)

    def append_to_last(self, text: str) -> None:
        """add streamed text to the newest bubble."""
        if not self._bubbles:
            raise ValueError("no message to append to")
        last = self._bubbles[-1]
        last.set_text(last.text + text)

    def replace_last(self, text: str) -> None:
        if not self._bubbles:
            raise ValueError("no message to replace")
        self._bubbles[-1].set_text(text)

    def _drop_row(self, index: int) -> None:
        item = self._column.takeAt(index)
        layout = item.layout()
        if layout is not None:
            while layout.count():
                child = layout.takeAt(0).widget()
                if child is not None:
                    child.deleteLater()
            layout.deleteLater()

    def remove_last(self) -> bool:
        """remove the newest message (used to drop an empty reply placeholder)."""
        if not self._bubbles:
            return False
        self._drop_row(self._column.count() - 2)
        self._bubbles.pop()
        if not self._bubbles:
            self._empty.show()
        return True

    def clear(self) -> None:
        while self._column.count() > 2:  # keep the empty hint and the trailing stretch
            self._drop_row(1)
        self._bubbles.clear()
        self._empty.show()
        self._stick = True

    # -- scrolling -------------------------------------------------------------

    def scroll_to_bottom(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    @property
    def at_bottom(self) -> bool:
        bar = self.verticalScrollBar()
        return bar.value() >= bar.maximum() - _BOTTOM_SLACK

    def _on_range_changed(self, _low: int, high: int) -> None:
        if self._stick:
            self.verticalScrollBar().setValue(high)

    def _on_value_changed(self, value: int) -> None:
        self._stick = value >= self.verticalScrollBar().maximum() - _BOTTOM_SLACK
