"""a reactor that moves: `ReactorWidget` plus its `ReactorAnimator`.

this is the one reactor the app places in windows. it is fed assistant states with
`show_state()` (called from the ui thread by the app's state bridge) and follows the motion
setting. status indicators, the system panel, the overlay and the startup screen all use it,
so the reactor looks and behaves the same everywhere.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from jarvis.core.state import AssistantState
from jarvis.ui.reactor import ReactorWidget
from jarvis.ui.reactor_animator import ReactorAnimator, ReactorClock


class LiveReactor(ReactorWidget):
    def __init__(self, state: AssistantState = AssistantState.OFFLINE, parent: QWidget | None = None,
                 motion: bool = True, clock: ReactorClock | None = None):
        super().__init__(state, parent)
        self.animator = ReactorAnimator(self, state, clock=clock, enabled=motion)

    def show_state(self, state: AssistantState) -> None:
        self.animator.set_state(state)

    def set_motion(self, enabled: bool) -> None:
        self.animator.set_enabled(enabled)
