"""the compact overlay: a small frameless, always-on-top window centred on the screen.

it does not own a conversation. the app hands it the chat page (host) while the overlay is up
and takes it back (release) afterwards, so there is only ever one conversation and one input.

    escape         dismiss (back to the full window)
    expand button  dismiss and open the full window
    hotkey         toggle (the in-app shortcut; the global one comes in phase 8)
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QCloseEvent, QCursor, QGuiApplication, QPainter, QPaintEvent
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from jarvis.core.state import AssistantState
from jarvis.ui.components import Button, Label, Separator
from jarvis.ui.live_reactor import LiveReactor
from jarvis.ui.painting import qcolor
from jarvis.ui.shortcuts import bind_shortcut
from jarvis.ui.text import ui_text
from jarvis.ui.tokens import COLORS, RADIUS, SPACING

OVERLAY_SIZE = (720, 460)
REACTOR_PX = 32
_MARGIN = 40  # keep this far from the screen edges on small screens


class OverlayWindow(QWidget):
    dismissed = Signal()
    expand_requested = Signal()
    toggle_requested = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle(ui_text("jarvis"))
        self.resize(*OVERLAY_SIZE)
        self._page: QWidget | None = None

        self.reactor = LiveReactor(AssistantState.OFFLINE)
        self.reactor.setFixedSize(REACTOR_PX, REACTOR_PX)
        self.title_label = Label("jarvis", role="heading", tone="accent")
        self.state_label = Label("offline", role="data", tone="muted")
        self.hint_label = Label("esc to close", role="data", tone="muted")
        self.expand_button = Button("expand", "ghost")
        self.expand_button.setToolTip("open the full window")
        self.expand_button.clicked.connect(self.expand_requested)

        header = QHBoxLayout()
        header.setSpacing(SPACING.md)
        header.addWidget(self.reactor)
        header.addWidget(self.title_label)
        header.addWidget(self.state_label)
        header.addStretch(1)
        header.addWidget(self.hint_label)
        header.addWidget(self.expand_button)

        self._body = QVBoxLayout()
        self._body.setContentsMargins(0, 0, 0, 0)
        root = QVBoxLayout(self)
        pad = SPACING.lg
        root.setContentsMargins(pad, SPACING.md, pad, pad)
        root.setSpacing(SPACING.sm)
        root.addLayout(header)
        root.addWidget(Separator())
        root.addLayout(self._body, 1)

        bind_shortcut(self, "Escape", self.dismissed.emit)

    # -- hosting the chat page ---------------------------------------------------

    @property
    def hosting(self) -> bool:
        return self._page is not None

    def host(self, page: QWidget) -> None:
        if self._page is not None:
            raise RuntimeError("the overlay already holds a page")
        self._page = page
        self._body.addWidget(page)
        page.show()

    def release(self) -> QWidget:
        if self._page is None:
            raise RuntimeError("the overlay holds no page")
        page, self._page = self._page, None
        self._body.removeWidget(page)
        page.setParent(None)
        return page

    # -- showing ---------------------------------------------------------------

    def set_reactor_motion(self, enabled: bool) -> None:
        self.reactor.set_motion(enabled)

    def show_state(self, state: AssistantState) -> None:
        self.reactor.show_state(state)
        tone = {
            AssistantState.ERROR: "error",
            AssistantState.COMPLETED: "success",
            AssistantState.OFFLINE: "muted",
        }.get(state, "accent")
        self.state_label.setText(state.value)
        self.state_label.setProperty("tone", tone)
        style = self.state_label.style()
        style.unpolish(self.state_label)
        style.polish(self.state_label)

    def centre_on_screen(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        width = min(OVERLAY_SIZE[0], max(320, area.width() - 2 * _MARGIN))
        height = min(OVERLAY_SIZE[1], max(240, area.height() - 2 * _MARGIN))
        self.resize(width, height)
        self.move(area.center().x() - width // 2, area.center().y() - height // 2)

    def present(self) -> None:
        self.centre_on_screen()
        self.show()
        self.raise_()
        self.activateWindow()
        if self._page is not None and hasattr(self._page, "focus_input"):
            self._page.focus_input()

    def closeEvent(self, event: QCloseEvent) -> None:
        # alt+f4 or similar must not destroy the page the overlay is holding
        event.ignore()
        self.dismissed.emit()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = RADIUS.lg + 4
        painter.setBrush(qcolor(COLORS.panel, 0.97))
        painter.setPen(qcolor(COLORS.cyan, 0.5))
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()
