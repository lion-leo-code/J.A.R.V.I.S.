"""the reactor widget: jarvis's circular presence.

the widget holds one `ReactorFrame` and paints it with `reactor_renderer`; it knows nothing
about how a frame was made. `set_state()` shows the still look of a state. the animator
(next tasks) calls `set_frame()` every tick. the detail level is picked from the widget size,
so the same widget works as the large centrepiece or a 28 px status indicator.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from jarvis.core.state import AssistantState
from jarvis.ui import reactor_geometry as geo
from jarvis.ui.reactor_frame import ReactorFrame, rest_frame
from jarvis.ui.reactor_renderer import draw_reactor
from jarvis.ui.tokens import REACTOR_COLOR

MIN_SIZE = 24


class ReactorWidget(QWidget):
    def __init__(self, state: AssistantState = AssistantState.IDLE, parent: QWidget | None = None):
        super().__init__(parent)
        self._state = state
        self._frame = rest_frame(state)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumSize(MIN_SIZE, MIN_SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAccessibleName("jarvis reactor")
        self.setAccessibleDescription(f"jarvis is {state.value}")

    # -- state and frame ---------------------------------------------------------

    @property
    def state(self) -> AssistantState:
        return self._state

    @property
    def color(self) -> str:
        return REACTOR_COLOR[self._state]

    @property
    def frame(self) -> ReactorFrame:
        return self._frame

    @property
    def level(self) -> str:
        return geo.level_for(min(self.width(), self.height()))

    def set_state(self, state: AssistantState) -> None:
        """show the still look of `state` (an animator replaces this with live frames)."""
        if state is not self._state:
            self._state = state
            self._frame = rest_frame(state)
            self.setAccessibleDescription(f"jarvis is {state.value}")
            self.update()

    def set_frame(self, frame: ReactorFrame) -> None:
        self._frame = frame
        self.update()

    @property
    def glow(self) -> float:
        return self._frame.glow

    def set_glow(self, value: float) -> None:
        self._frame = self._frame.with_(glow=max(0.0, min(2.0, float(value))))
        self.update()

    def angle(self, layer: str) -> float:
        return self._frame.angle_of(layer)

    def set_angle(self, layer: str, degrees: float) -> None:
        if layer not in geo.ROTATING:
            raise KeyError(f"unknown ring: {layer}")
        self._frame = self._frame.with_(angles={**self._frame.angles, layer: float(degrees) % 360.0})
        self.update()

    # -- sizing (always square) --------------------------------------------------

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return width

    def sizeHint(self) -> QSize:
        return QSize(260, 260)

    def paintEvent(self, event: QPaintEvent) -> None:
        diameter = min(self.width(), self.height())
        painter = QPainter(self)
        draw_reactor(painter, diameter, self._frame, center=(self.width() / 2, self.height() / 2))
        painter.end()
