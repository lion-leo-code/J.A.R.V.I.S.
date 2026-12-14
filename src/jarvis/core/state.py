"""the assistant's overall state. the reactor and status text follow this and nothing else."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import Enum

from jarvis.core.errors import ErrorCategory, JarvisError
from jarvis.core.events import Event, EventBus


class AssistantState(str, Enum):
    OFFLINE = "offline"
    INITIALISING = "initialising"
    IDLE = "idle"
    THINKING = "thinking"
    EXECUTING = "executing"
    COMPLETED = "completed"  # brief; the ui returns to idle after a short pulse
    ERROR = "error"


S = AssistantState

# going offline (shutdown) is allowed from anywhere, so it is not listed here.
_ALLOWED: dict[AssistantState, set[AssistantState]] = {
    S.OFFLINE: {S.INITIALISING},
    S.INITIALISING: {S.IDLE, S.ERROR},
    S.IDLE: {S.THINKING, S.EXECUTING, S.ERROR},
    S.THINKING: {S.EXECUTING, S.COMPLETED, S.IDLE, S.ERROR},
    S.EXECUTING: {S.THINKING, S.COMPLETED, S.IDLE, S.ERROR},
    S.COMPLETED: {S.IDLE, S.THINKING, S.EXECUTING, S.ERROR},
    S.ERROR: {S.IDLE, S.INITIALISING},
}


class InvalidStateTransitionError(JarvisError):
    """a bug in the caller: the state machine was asked to make an impossible move."""

    code = "state.invalid_transition"
    category = ErrorCategory.DEFECT


@dataclass(frozen=True)
class StateChanged(Event):
    old: AssistantState
    new: AssistantState


class AppState:
    """holds the current state, validates changes and announces them on the bus.

    events are published while holding the lock so every subscriber sees changes in order.
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._lock = threading.RLock()
        self._state = S.OFFLINE

    @property
    def state(self) -> AssistantState:
        with self._lock:
            return self._state

    def set(self, new: AssistantState) -> bool:
        """move to a new state. returns False if it was already in that state."""
        with self._lock:
            old = self._state
            if new is old:
                return False
            if new is not S.OFFLINE and new not in _ALLOWED[old]:
                raise InvalidStateTransitionError(f"{old.value} -> {new.value}")
            self._state = new
            self._bus.publish(StateChanged(old=old, new=new))
            return True