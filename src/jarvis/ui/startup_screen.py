"""the startup screen: the gold awakening, full window, shown only on a real launch.

it covers the main window while the reactor wakes up (about 5 s), then fades away to reveal
the ui. escape, space, enter or a click skips it. it never exists when the overlay opens.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, Signal
from PySide6.QtGui import (
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import QVBoxLayout, QWidget

from jarvis.core.state import AssistantState
from jarvis.ui.components import Label
from jarvis.ui.live_reactor import LiveReactor
from jarvis.ui.motion import fade_out
from jarvis.ui.painting import qcolor
from jarvis.ui.tokens import COLORS, MOTION, SPACING

MIN_REACTOR_PX, MAX_REACTOR_PX = 200, 520
SKIP_KEYS = (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)
FADE_MS = MOTION.slow
SKIP_FADE_MS = MOTION.fast


class StartupScreen(QWidget):
    done = Signal()  # the screen has faded away and is gone

    def __init__(self, window: QWidget, state: AssistantState = AssistantState.IDLE):
        super().__init__(window)
        self._window = window
        self._finished = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("jarvis is starting")
        self.reactor = LiveReactor(state)
        self.hint = Label("esc to skip", role="data", tone="muted")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING.xl, SPACING.xl, SPACING.xl, SPACING.xl)
        layout.addStretch(1)
        layout.addWidget(self.reactor, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        layout.addWidget(self.hint, 0, Qt.AlignmentFlag.AlignHCenter)
        window.installEventFilter(self)
        self.reactor.animator.awakening_finished.connect(self._on_awakened)
        self.hide()

    # -- lifecycle ---------------------------------------------------------------

    def start(self) -> bool:
        """show the screen and start the awakening. False when it cannot play (reduced motion)."""
        self._fit()
        if not self.reactor.animator.play_awakening():
            return False
        self.show()
        self.raise_()
        self.setFocus()
        return True

    def show_state(self, state: AssistantState) -> None:
        self.reactor.show_state(state)

    def skip(self) -> None:
        self.reactor.animator.skip_awakening()

    def _on_awakened(self, skipped: bool) -> None:
        if self._finished:
            return
        self._finished = True
        fade_out(self, SKIP_FADE_MS if skipped else FADE_MS, self._gone)

    def _gone(self) -> None:
        self._window.removeEventFilter(self)
        self.hide()
        self.deleteLater()
        self.done.emit()

    # -- fitting and input ----------------------------------------------------------

    def _fit(self) -> None:
        self.setGeometry(self._window.rect())

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._window and event.type() == QEvent.Type.Resize:
            self._fit()
        return False

    def resizeEvent(self, event: QResizeEvent) -> None:
        side = int(min(self.width(), self.height()) * 0.6)
        side = max(MIN_REACTOR_PX, min(MAX_REACTOR_PX, side))
        self.reactor.setFixedSize(side, side)
        super().resizeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in SKIP_KEYS:
            self.skip()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.skip()
        event.accept()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        rect = QRectF(self.rect())
        base = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        base.setColorAt(0.0, qcolor(COLORS.background_alt))
        base.setColorAt(1.0, qcolor(COLORS.background))
        painter.fillRect(rect, base)
        painter.end()
