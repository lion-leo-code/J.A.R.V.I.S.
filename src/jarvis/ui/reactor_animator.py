"""turns assistant state into reactor frames over time.

`ReactorClock` is one shared timer for every reactor in the app; `ReactorAnimator` follows
one widget. state changes arrive through `set_state()`, which the real app state system calls
(no timers of its own decide what the reactor shows). the clock only runs while at least one
animated reactor is visible, and an idle-forever offline reactor costs nothing.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QTimer, Signal

from jarvis.core.state import AssistantState
from jarvis.ui import reactor_awakening as awakening
from jarvis.ui import reactor_motion as motion
from jarvis.ui.reactor import ReactorWidget
from jarvis.ui.reactor_frame import ReactorFrame, blend, rest_frame

FRAME_MS = 33  # about 30 fps
SMALL_FPS = 15  # tiny indicators do not need more, and it halves their cost
SMALL_BELOW_PX = 64
MAX_STEP = 0.25  # a stalled event loop must not make the reactor jump


class ReactorClock(QObject):
    """one timer for all reactors. subscribers get the seconds since the last tick."""

    def __init__(self, interval_ms: int = FRAME_MS, parent: QObject | None = None):
        super().__init__(parent)
        self._subs: list[Callable[[float], None]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._on_timeout)
        self._last = time.monotonic()

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    @property
    def subscribers(self) -> int:
        return len(self._subs)

    def subscribe(self, callback: Callable[[float], None]) -> Callable[[], None]:
        if callback not in self._subs:
            self._subs.append(callback)
        if not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()

        def unsubscribe() -> None:
            if callback in self._subs:
                self._subs.remove(callback)
            if not self._subs:
                try:
                    self._timer.stop()
                except RuntimeError:  # the timer is already gone at interpreter shutdown
                    pass

        return unsubscribe

    def advance(self, dt: float) -> None:
        for callback in list(self._subs):
            callback(dt)

    def _on_timeout(self) -> None:
        now = time.monotonic()
        dt, self._last = min(now - self._last, MAX_STEP), now
        self.advance(dt)


_shared: ReactorClock | None = None


def shared_clock() -> ReactorClock:
    global _shared
    if _shared is None:
        _shared = ReactorClock()
    return _shared


class ReactorAnimator(QObject):
    awakening_finished = Signal(bool)  # True when the person skipped it

    def __init__(self, widget: ReactorWidget, state: AssistantState | None = None,
                 clock: ReactorClock | None = None, enabled: bool = True, max_fps: float | None = None):
        super().__init__(widget)
        self._widget = widget
        self._clock = clock or shared_clock()
        self._enabled = enabled
        self._state = state or widget.state
        self._previous = self._state
        self._unsubscribe: Callable[[], None] | None = None
        self._awake_t: float | None = None  # seconds into the awakening, or None
        self._max_fps = max_fps  # None: 15 fps for small indicators, the clock rate otherwise
        self._owed = 0.0  # time since the last drawn frame, while skipping frames
        self._window: QObject | None = None
        self._awake_done_at = 0.0
        self._t = 0.0
        self._since_change = 0.0
        self._transition_len = motion.TRANSITION_SECONDS
        self._transition = self._transition_len  # seconds into the transition; starts settled
        self._from = rest_frame(self._state)
        self._from_factor = motion.speed_factor(self._state)
        self._angles = dict(self._from.angles)
        self._frame = self._from
        widget.installEventFilter(self)
        self._apply_state_to_widget()
        self._sync_clock()

    # -- public ------------------------------------------------------------------

    @property
    def state(self) -> AssistantState:
        return self._state

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def frame(self) -> ReactorFrame:
        return self._frame

    @property
    def running(self) -> bool:
        return self._unsubscribe is not None

    @property
    def awakening(self) -> bool:
        return self._awake_t is not None

    def play_awakening(self) -> bool:
        """start the gold awakening. it does nothing (and returns False) when motion is off.
        the app decides whether this is a real launch; see `reactor_awakening.should_play`."""
        if not self._enabled or self._awake_t is not None:
            return False
        self._awake_t = 0.0
        self._frame = awakening.awakening_frame(0.0)
        self._widget.set_frame(self._frame)
        self._sync_clock()
        return True

    def skip_awakening(self) -> None:
        """end the awakening now: glide from wherever it is to the current state."""
        if self._awake_t is not None:
            self._finish_awakening(skipped=True)

    @property
    def transitioning(self) -> bool:
        return self._transition < self._transition_len

    def set_enabled(self, enabled: bool) -> None:
        """off means reduce motion: the reactor shows still looks and changes instantly."""
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._awake_t = None
        self._transition = self._transition_len
        self._apply_state_to_widget()
        self._sync_clock()

    def set_state(self, state: AssistantState) -> None:
        if state is self._state:
            return
        self._previous, self._state = self._state, state
        self._from = self._frame
        self._from_factor = self._current_factor()
        self._transition = 0.0
        self._transition_len = motion.transition_seconds(self._previous, state)
        self._since_change = 0.0
        if not self._enabled:
            self._apply_state_to_widget()
            return
        self._widget.set_state(state)  # keeps the widget's own state in step
        self._sync_clock()
        self.advance(0.0)

    def advance(self, dt: float) -> None:
        """move the animation forward by `dt` seconds and push the new frame to the widget."""
        if not self._enabled:
            return
        dt = max(0.0, min(dt, MAX_STEP))
        if self._awake_t is not None:
            self._advance_awakening(dt)
            return
        self._t += dt
        self._since_change += dt
        self._transition = min(self._transition + dt, self._transition_len)
        e = motion.ease(self._transition / self._transition_len)
        factor = self._from_factor + (motion.speed_factor(self._state) - self._from_factor) * e
        for layer, speed in motion.BASE_SPEED.items():
            self._angles[layer] = (self._angles.get(layer, 0.0) + speed * factor * dt) % 360.0
        look = blend(self._from, rest_frame(self._state), e)
        pulse, radius = self._pulse(e)
        self._frame = look.with_(
            angles=dict(self._angles),
            breath=motion.breath(self._state, self._t) * e + self._from.breath * (1 - e),
            node_phase=motion.node_phase(self._state, self._t),
            energy_angle=motion.comet_angle(self._state, self._t) if self._state in motion.COMET_SPEED
            else self._from.energy_angle,
            pulse=pulse, pulse_radius=radius,
        )  # fmt: skip
        self._widget.set_frame(self._frame)
        self._sync_clock()

    # -- internals ---------------------------------------------------------------

    def _min_step(self) -> float:
        fps = self._max_fps
        if fps is None:
            small = min(self._widget.width(), self._widget.height()) < SMALL_BELOW_PX
            fps = SMALL_FPS if small and self._awake_t is None else 0.0
        return 1.0 / fps - 0.004 if fps else 0.0

    def _tick(self, dt: float) -> None:
        """called by the shared clock; small indicators skip frames to stay cheap."""
        self._owed += dt
        if self._owed < self._min_step():
            return
        dt, self._owed = self._owed, 0.0
        self.advance(dt)

    def _advance_awakening(self, dt: float) -> None:
        self._awake_t += dt
        if self._awake_t >= awakening.DURATION:
            self._finish_awakening(skipped=False)
            return
        self._frame = awakening.awakening_frame(self._awake_t)
        self._widget.set_frame(self._frame)

    def _finish_awakening(self, skipped: bool) -> None:
        """hand over to the normal, state-driven look: blend from the last awakening frame."""
        self._awake_done_at = self._awake_t
        self._awake_t = None
        self._angles.update(self._frame.angles)
        self._from = self._frame
        self._from_factor = awakening.speed_factor_at(self._awake_done_at)
        self._transition = 0.0
        self._transition_len = 0.35 if skipped else 0.5
        self._since_change = motion.ONE_SHOT_SECONDS.get(self._state, 0.0)  # no wave replay
        self._sync_clock()
        self.advance(0.0)
        self.awakening_finished.emit(skipped)

    def _current_factor(self) -> float:
        e = motion.ease(self._transition / self._transition_len)
        return self._from_factor + (motion.speed_factor(self._state) - self._from_factor) * e

    def _pulse(self, e: float) -> tuple[float, float]:
        shot, shot_radius = motion.one_shot(self._state, self._since_change)
        if shot > 0:
            return shot, shot_radius
        travel, travel_radius = motion.travelling_pulse(self._state, self._t)
        return travel * e, travel_radius

    def _apply_state_to_widget(self) -> None:
        if self._enabled:
            self._widget.set_state(self._state)
            return
        still = rest_frame(self._state).with_(pulse=0.0)
        self._frame = still
        self._widget.set_state(self._state)
        self._widget.set_frame(still)

    def _needs_ticks(self) -> bool:
        if not self._enabled or not self._widget.isVisible() or self._widget.window().isMinimized():
            return False
        if self._awake_t is not None:
            return True
        if self.transitioning or self._since_change < motion.ONE_SHOT_SECONDS.get(self._state, 0.0):
            return True
        return motion.speed_factor(self._state) > 0 or bool(motion.BREATH_PERIOD[self._state])

    def _sync_clock(self) -> None:
        wanted = self._needs_ticks()
        if wanted and self._unsubscribe is None:
            self._unsubscribe = self._clock.subscribe(self._tick)
        elif not wanted and self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        widget = self.__dict__.get("_widget")  # the filter can fire while the object is torn down
        if widget is None:
            return False
        kind = event.type()
        if obj is widget and kind in (QEvent.Type.Show, QEvent.Type.Hide):
            top = widget.window()
            if kind == QEvent.Type.Show and top is not widget and top is not self._window:
                top.installEventFilter(self)  # to notice the window being minimised
                self._window = top
            self._sync_clock()
        elif kind == QEvent.Type.WindowStateChange:
            self._sync_clock()
        return False
