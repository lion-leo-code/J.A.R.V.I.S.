"""the reactor's motion: the clock, state-driven frames, transitions, reduce motion."""

from __future__ import annotations

from itertools import pairwise

import pytest

from jarvis.core.events import EventBus
from jarvis.core.state import AppState, AssistantState, StateChanged
from jarvis.ui import reactor_motion as motion
from jarvis.ui.reactor import ReactorWidget
from jarvis.ui.reactor_animator import ReactorAnimator, ReactorClock, shared_clock
from jarvis.ui.reactor_frame import rest_frame
from jarvis.ui.tokens import COLORS

S = AssistantState
STEP = 0.033


def make(qapp, state=S.IDLE, size=120, shown=True, enabled=True):
    widget = ReactorWidget(state)
    widget.setFixedSize(size, size)
    clock = ReactorClock()
    animator = ReactorAnimator(widget, state, clock=clock, enabled=enabled)
    if shown:
        widget.show()
    return widget, animator, clock


def run(animator, seconds):
    for _ in range(round(seconds / STEP)):
        animator.advance(STEP)


def travel(a: float, b: float) -> float:
    """signed shortest rotation from angle a to angle b."""
    return (b - a + 180.0) % 360.0 - 180.0


# -- the clock -----------------------------------------------------------------


def test_clock_runs_only_while_someone_listens(qapp):
    clock = ReactorClock()
    assert not clock.running
    seen = []
    off = clock.subscribe(seen.append)
    assert clock.running and clock.subscribers == 1
    clock.advance(0.1)
    assert seen == [0.1]
    off()
    assert not clock.running and clock.subscribers == 0


def test_clock_does_not_double_subscribe(qapp):
    clock = ReactorClock()

    def cb(dt):
        return None

    clock.subscribe(cb)
    clock.subscribe(cb)
    assert clock.subscribers == 1


def test_shared_clock_is_one_object(qapp):
    assert shared_clock() is shared_clock()


# -- running only when it should ----------------------------------------------------


def test_animator_runs_when_visible_and_stops_when_hidden(qapp):
    widget, animator, clock = make(qapp)
    assert animator.running and clock.running
    widget.hide()
    assert not animator.running and not clock.running
    widget.show()
    assert animator.running


def test_hidden_reactor_never_subscribes(qapp):
    _w, animator, clock = make(qapp, shown=False)
    assert not animator.running and clock.subscribers == 0


def test_offline_costs_nothing_once_settled(qapp):
    _w, animator, clock = make(qapp, S.OFFLINE)
    assert not animator.running and not clock.running


def test_going_offline_settles_then_stops_the_clock(qapp):
    _w, animator, clock = make(qapp)
    animator.set_state(S.OFFLINE)
    assert animator.running
    run(animator, 1.0)
    assert not animator.running and not clock.running
    assert animator.frame.dim == pytest.approx(rest_frame(S.OFFLINE).dim)


# -- motion ---------------------------------------------------------------------


def test_layers_turn_in_mixed_directions_at_independent_speeds(qapp):
    _w, animator, _c = make(qapp)
    before = dict(animator.frame.angles)
    run(animator, 2.0)
    after = animator.frame.angles
    moved = {k: travel(before[k], after[k]) for k in motion.BASE_SPEED}
    assert moved["orbit_a"] > 5 and moved["orbit_b"] < -3  # clockwise and counter-clockwise
    assert len({round(abs(v)) for v in moved.values()}) >= 5  # different speeds


def test_thinking_and_executing_turn_faster_than_idle(qapp):
    def turned(state):
        _w, animator, _c = make(qapp, state)
        start = animator.frame.angle_of("orbit_a")
        run(animator, 1.0)
        return abs(travel(start, animator.frame.angle_of("orbit_a")))

    idle, thinking, executing = turned(S.IDLE), turned(S.THINKING), turned(S.EXECUTING)
    assert thinking > idle * 2 and executing > thinking


def test_offline_does_not_turn(qapp):
    _w, animator, _c = make(qapp, S.OFFLINE)
    before = dict(animator.frame.angles)
    run(animator, 1.0)
    assert animator.frame.angles == before


def test_core_breathes_and_the_comet_travels_while_working(qapp):
    _w, animator, _c = make(qapp, S.THINKING)
    run(animator, 0.3)
    breaths, comets = set(), set()
    for _ in range(30):
        animator.advance(STEP)
        breaths.add(round(animator.frame.breath, 2))
        comets.add(round(animator.frame.energy_angle))
    assert len(breaths) > 10 and len(comets) > 10
    assert animator.frame.energy > 0.9


def test_idle_has_no_comet_and_no_pulse(qapp):
    _w, animator, _c = make(qapp)
    run(animator, 1.0)
    assert animator.frame.energy == 0 and animator.frame.pulse == 0


def test_thinking_sends_pulses_between_the_rings(qapp):
    _w, animator, _c = make(qapp, S.THINKING)
    run(animator, 0.5)
    radii = set()
    for _ in range(40):
        animator.advance(STEP)
        radii.add(round(animator.frame.pulse_radius, 2))
    assert len(radii) > 15 and 0.25 < min(radii) and max(radii) < 0.9


def test_executing_pulses_travel_outward(qapp):
    _w, animator, _c = make(qapp, S.EXECUTING)
    run(animator, 0.2)
    seen = []
    for _ in range(12):
        animator.advance(0.03)
        seen.append(animator.frame.pulse_radius)
    rising = sum(b > a for a, b in pairwise(seen))
    assert rising >= 9


# -- transitions ----------------------------------------------------------------------


def test_state_change_is_smooth_not_a_jump(qapp):
    _w, animator, _c = make(qapp, S.IDLE)
    run(animator, 0.3)
    animator.set_state(S.THINKING)
    glows = [animator.frame.glow]
    for _ in range(20):
        animator.advance(STEP)
        glows.append(animator.frame.glow)
    steps = [b - a for a, b in pairwise(glows)]
    assert all(s >= -1e-9 for s in steps)  # rises monotonically
    assert max(steps) < 0.12  # no single frame jumps
    assert glows[-1] == pytest.approx(rest_frame(S.THINKING).glow, abs=0.02)


def test_colour_passes_through_the_in_between(qapp):
    _w, animator, _c = make(qapp, S.IDLE)
    animator.set_state(S.COMPLETED)
    animator.advance(0.2)
    mid = animator.frame.tint
    assert mid not in (COLORS.cyan, COLORS.success)
    run(animator, 1.0)
    assert animator.frame.tint == COLORS.success


def test_gold_hands_over_to_blue_layer_by_layer_blend(qapp):
    _w, animator, _c = make(qapp, S.INITIALISING)
    assert animator.frame.gold_of("band") == 1.0
    animator.set_state(S.IDLE)
    animator.advance(0.3)
    assert 0.0 < animator.frame.gold_of("band") < 1.0
    run(animator, 1.0)
    assert animator.frame.gold_of("band") == 0.0
    assert not animator.transitioning


def test_gold_transitions_are_longer_than_ordinary_ones():
    assert motion.transition_seconds(S.INITIALISING, S.IDLE) > motion.transition_seconds(S.IDLE, S.THINKING)


def test_speed_does_not_jump_on_a_state_change(qapp):
    _w, animator, _c = make(qapp, S.IDLE)
    run(animator, 0.2)
    animator.set_state(S.EXECUTING)
    deltas = []
    for _ in range(15):
        before = animator.frame.angle_of("orbit_a")
        animator.advance(STEP)
        deltas.append(travel(before, animator.frame.angle_of("orbit_a")))
    assert all(b >= a - 1e-9 for a, b in pairwise(deltas))  # speeds up smoothly


def test_completed_sends_one_wave_then_settles(qapp):
    _w, animator, _c = make(qapp, S.IDLE)
    animator.set_state(S.COMPLETED)
    first = animator.frame
    assert first.pulse > 0.5
    animator.advance(0.3)
    mid = animator.frame
    assert mid.pulse_radius > first.pulse_radius and mid.pulse < first.pulse
    run(animator, 1.2)
    assert animator.frame.pulse == 0


def test_error_pulse_is_restrained_and_does_not_flash(qapp):
    _w, animator, _c = make(qapp, S.IDLE)
    animator.set_state(S.ERROR)
    strengths = []
    for _ in range(40):
        animator.advance(STEP)
        strengths.append(animator.frame.pulse)
    assert max(strengths) < 0.65
    assert all(abs(b - a) < 0.1 for a, b in pairwise(strengths))
    assert strengths[-1] == 0


# -- reduce motion -------------------------------------------------------------------


def test_reduce_motion_shows_still_frames_and_never_runs(qapp):
    widget, animator, clock = make(qapp, enabled=False)
    assert not animator.running and not clock.running
    animator.set_state(S.COMPLETED)
    assert widget.frame.tint == COLORS.success and widget.frame.pulse == 0
    animator.advance(1.0)
    assert widget.frame.angles == rest_frame(S.COMPLETED).angles and not clock.running


def test_reduce_motion_can_be_toggled_live(qapp):
    _w, animator, clock = make(qapp)
    assert animator.running
    animator.set_enabled(False)
    assert not animator.running and not clock.running
    animator.set_enabled(True)
    assert animator.running


# -- driven by the real state system --------------------------------------------------------


def test_follows_the_real_app_state(qapp):
    widget, animator, _c = make(qapp, S.IDLE)
    bus = EventBus()
    state = AppState(bus)
    seen = []
    off = bus.subscribe(StateChanged, lambda e: (seen.append(e.new), animator.set_state(e.new)))
    for target in (S.INITIALISING, S.IDLE, S.THINKING, S.EXECUTING, S.COMPLETED, S.IDLE):
        assert state.set(target)
        assert animator.state is target and widget.state is target
    assert seen == [S.INITIALISING, S.IDLE, S.THINKING, S.EXECUTING, S.COMPLETED, S.IDLE]
    off()


def test_the_same_state_twice_does_not_restart_the_transition(qapp):
    _w, animator, _c = make(qapp, S.IDLE)
    animator.set_state(S.THINKING)
    animator.advance(0.2)
    before = animator.frame
    animator.set_state(S.THINKING)
    assert animator.frame == before


# -- pictures ------------------------------------------------------------------------------


def test_animated_frames_actually_change_the_picture(qapp):
    widget, animator, _c = make(qapp, S.THINKING, size=160)
    first = widget.grab().toImage()
    run(animator, 0.5)
    assert widget.grab().toImage() != first


@pytest.mark.parametrize("size", (28, 56, 140, 280))
@pytest.mark.parametrize("state", list(S), ids=lambda s: s.value)
def test_every_state_animates_at_every_size(qapp, state, size):
    widget, animator, _c = make(qapp, S.IDLE, size=size)
    animator.set_state(state)
    run(animator, 1.0)
    img = widget.grab().toImage()
    assert not img.isNull() and img.width() >= size


# -- cost ------------------------------------------------------------------------------------


def test_small_indicators_skip_frames_to_stay_cheap(qapp):
    _w, small, _c = make(qapp, size=40)
    _w2, large, _c2 = make(qapp, size=160)
    drawn = {"small": 0, "large": 0}
    small.advance = lambda dt: drawn.__setitem__("small", drawn["small"] + 1)
    large.advance = lambda dt: drawn.__setitem__("large", drawn["large"] + 1)
    for _ in range(60):  # two seconds of a 30 fps clock
        small._tick(STEP)
        large._tick(STEP)
    assert drawn["large"] == 60
    assert 25 <= drawn["small"] <= 35  # about 15 fps


def test_skipped_frames_do_not_lose_time(qapp):
    _w, small, _c = make(qapp, size=40)
    seen = []
    small.advance = seen.append
    for _ in range(30):
        small._tick(STEP)
    assert sum(seen) == pytest.approx(30 * STEP - small._owed)


def test_an_explicit_frame_rate_overrides_the_default(qapp):
    widget = ReactorWidget()
    widget.setFixedSize(40, 40)
    full = ReactorAnimator(widget, S.IDLE, clock=ReactorClock(), max_fps=0)
    assert full._min_step() == 0.0


def test_a_minimised_window_stops_the_animation(qapp):
    widget, animator, clock = make(qapp)
    assert animator.running
    window = widget.window()
    assert window is widget  # a top-level widget in this test
    window.showMinimized()
    qapp.processEvents()
    if window.isMinimized():  # not every platform plugin can minimise
        assert not animator.running and not clock.running
        window.showNormal()
        qapp.processEvents()
        assert animator.running


def test_drawing_stays_within_a_generous_budget(qapp):
    import time

    from PySide6.QtGui import QImage, QPainter

    from jarvis.ui.reactor_renderer import draw_reactor

    for size, budget_ms in ((40, 15), (160, 25), (280, 40)):
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        frame = rest_frame(S.THINKING)
        start = time.perf_counter()
        for _ in range(10):
            image.fill(0)
            painter = QPainter(image)
            draw_reactor(painter, size, frame, center=(size / 2, size / 2))
            painter.end()
        per_frame_ms = (time.perf_counter() - start) / 10 * 1000
        assert per_frame_ms < budget_ms, f"{size}px took {per_frame_ms:.1f} ms"
