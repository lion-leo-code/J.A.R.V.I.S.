"""the gold awakening: its timeline, its hand-over, and when it is allowed to play."""

from __future__ import annotations

import colorsys
from itertools import pairwise

import pytest

from jarvis.core.state import AssistantState as S
from jarvis.ui import reactor_awakening as aw
from jarvis.ui import reactor_geometry as geo
from jarvis.ui.reactor import ReactorWidget
from jarvis.ui.reactor_animator import ReactorAnimator, ReactorClock
from jarvis.ui.reactor_frame import rest_frame

STEP = 1 / 30


def frames(count=None):
    n = count or round(aw.DURATION / STEP)
    return [aw.awakening_frame(i * aw.DURATION / n) for i in range(n + 1)]


def make(qapp, state=S.IDLE, size=120, enabled=True):
    widget = ReactorWidget(state)
    widget.setFixedSize(size, size)
    animator = ReactorAnimator(widget, state, clock=ReactorClock(), enabled=enabled)
    widget.show()
    return widget, animator


# -- the timeline -------------------------------------------------------------------


def test_it_lasts_four_to_five_seconds_in_five_stages():
    assert 4.0 <= aw.DURATION <= 5.0
    assert [name for name, _ in aw.STAGES] == ["dormant", "formation", "assembly", "activation", "online"]
    assert [aw.stage_at(t) for t in (0, 1, 2, 3.5, 4.4)] == [
        "dormant", "formation", "assembly", "activation", "online"]  # fmt: skip


def test_dormant_is_dark_with_a_faint_warm_point():
    f = aw.awakening_frame(0.5)
    assert f.glow < 0.5 and f.reveal_of("core") < 0.25
    assert all(f.gold_of(layer) == 1.0 for layer in geo.LAYERS)
    assert f.reveal_of("band") == 0 and f.reveal_of("orbit_a") == 0
    assert f.reveal_of("bezel") > 0  # a faint outline


def test_formation_draws_layers_outside_in():
    order = aw.layers_in_order()
    assert order[:3] == ["bezel", "ticks", "outer"]
    f = aw.awakening_frame(1.3)
    drawn = [f.reveal_of(layer) for layer in order if layer != "particles"]
    assert drawn == sorted(drawn, reverse=True)  # earlier layers are further along
    assert drawn[0] == 1 and 0 < drawn[3] < 1


def test_assembly_aligns_the_rings_and_sends_a_pulse():
    early, late = aw.awakening_frame(1.9), aw.awakening_frame(2.9)
    rest = rest_frame(S.IDLE).angles
    off_early = sum(abs((early.angle_of(k) - rest[k] + 180) % 360 - 180) for k in aw.motion.BASE_SPEED)
    off_late = sum(abs((late.angle_of(k) - rest[k] + 180) % 360 - 180) for k in aw.motion.BASE_SPEED)
    assert off_late < off_early
    assert max(f.pulse for f in frames(200)) > 0.5
    assert late.glow > early.glow


def test_the_gold_comet_travels_the_circumference():
    angles = [aw.awakening_frame(1.2 + i * 0.05).energy_angle for i in range(10)]
    assert len({round(a) for a in angles}) == 10
    assert aw.awakening_frame(2.0).energy > 0.5 and aw.awakening_frame(2.0).energy_gold > 0.9


def test_gold_to_blue_is_a_wavefront_from_the_core_outward():
    early = aw.awakening_frame(3.55)
    layers = ("core", "contain", "band", "outer", "bezel")
    values = [early.gold_of(k) for k in layers]
    assert values == sorted(values)  # inner layers have turned blue before outer ones
    assert values[0] < 0.2 and values[-1] > 0.9
    assert 0 < values[1] < 1  # a layer is mid-way: a travelling front, not a flash
    later = aw.awakening_frame(3.9)
    assert 0 < later.gold_of("band") < 1 and later.gold_of("core") == 0


def test_gold_lingers_on_the_outer_elements_then_fades():
    at_end_of_activation = aw.awakening_frame(4.2)
    assert at_end_of_activation.gold_of("bezel") > 0.3 and at_end_of_activation.gold_of("outer") > 0.15
    assert at_end_of_activation.gold_of("core") == 0 and at_end_of_activation.gold_of("band") == 0
    assert aw.awakening_frame(aw.DURATION).gold_of("bezel") == 0


def test_it_ends_in_the_operational_look():
    end = aw.awakening_frame(aw.DURATION)
    idle = rest_frame(S.IDLE)
    assert end.glow == pytest.approx(idle.glow, abs=0.01)
    assert end.energy == 0 and end.pulse == 0 and end.tint == idle.tint
    assert all(end.reveal_of(layer) == 1 for layer in geo.LAYERS)
    assert all(end.gold_of(layer) == 0 for layer in geo.LAYERS)


def test_nothing_flashes_every_value_changes_smoothly():
    seq = frames(240)
    for a, b in pairwise(seq):
        assert abs(b.glow - a.glow) < 0.04
        assert abs(b.energy - a.energy) < 0.15
        assert abs(b.pulse - a.pulse) < 0.2
        for layer in geo.LAYERS:
            assert abs(b.gold_of(layer) - a.gold_of(layer)) < 0.1
            assert abs(b.reveal_of(layer) - a.reveal_of(layer)) < 0.1
    assert max(f.glow for f in seq) < 1.25  # never blows out


def test_time_is_clamped():
    assert aw.awakening_frame(-5) == aw.awakening_frame(0)
    assert aw.awakening_frame(99) == aw.awakening_frame(aw.DURATION)


# -- when it may play -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("play", "reduce", "decor", "real", "expected"),
    [
        (True, False, True, True, True),
        (True, False, True, False, False),  # the overlay opening is not a launch
        (False, False, True, True, False),  # switched off in settings
        (True, True, True, True, False),  # reduced motion
        (True, False, False, True, False),  # decorative animation off
    ],
)
def test_should_play(play, reduce, decor, real, expected):
    assert (
        aw.should_play(play_awakening=play, reduce_motion=reduce, decorative_animation=decor, real_launch=real)
        is expected
    )


def test_the_default_settings_play_it_on_a_real_launch():
    from jarvis.core.config import Settings

    s = Settings()
    assert aw.should_play(
        play_awakening=s.startup.play_awakening, reduce_motion=s.appearance.reduce_motion,
        decorative_animation=s.appearance.decorative_animation, real_launch=True)  # fmt: skip


# -- the animator plays it --------------------------------------------------------------------


def test_animator_plays_the_whole_sequence_then_hands_over(qapp):
    widget, animator = make(qapp)
    done = []
    animator.awakening_finished.connect(done.append)
    assert animator.play_awakening() and animator.awakening and animator.running
    seen_stages = set()
    for i in range(round((aw.DURATION + 0.4) / STEP)):
        animator.advance(STEP)
        if animator.awakening:
            seen_stages.add(aw.stage_at(animator._awake_t))
    assert seen_stages == {"dormant", "formation", "assembly", "activation", "online"}
    assert done == [False] and not animator.awakening
    for _ in range(40):
        animator.advance(STEP)
    assert animator.frame.tint == rest_frame(S.IDLE).tint
    assert all(animator.frame.gold_of(layer) == 0 for layer in geo.LAYERS)
    assert widget.frame is animator.frame or widget.frame == animator.frame


def test_the_first_frame_is_dormant_and_the_widget_shows_it(qapp):
    widget, animator = make(qapp)
    animator.play_awakening()
    assert widget.frame.glow < 0.5 and widget.frame.gold_of("band") == 1.0


def test_skipping_glides_to_the_current_state(qapp):
    _w, animator = make(qapp)
    done = []
    animator.awakening_finished.connect(done.append)
    animator.play_awakening()
    for _ in range(30):
        animator.advance(STEP)
    animator.skip_awakening()
    assert done == [True] and not animator.awakening
    glows = []
    for _ in range(20):
        animator.advance(STEP)
        glows.append(animator.frame.glow)
    assert all(abs(b - a) < 0.15 for a, b in pairwise(glows))
    assert glows[-1] == pytest.approx(rest_frame(S.IDLE).glow, abs=0.05)


def test_skip_without_an_awakening_does_nothing(qapp):
    _w, animator = make(qapp)
    done = []
    animator.awakening_finished.connect(done.append)
    animator.skip_awakening()
    assert done == []


def test_reduced_motion_never_plays_it(qapp):
    _w, animator = make(qapp, enabled=False)
    assert animator.play_awakening() is False and not animator.awakening and not animator.running


def test_turning_motion_off_mid_awakening_stops_it(qapp):
    _w, animator = make(qapp)
    animator.play_awakening()
    animator.advance(1.0)
    animator.set_enabled(False)
    assert not animator.awakening and not animator.running


def test_it_cannot_be_started_twice(qapp):
    _w, animator = make(qapp)
    assert animator.play_awakening()
    animator.advance(1.0)
    t = animator._awake_t
    assert animator.play_awakening() is False and animator._awake_t == t


def test_a_state_change_during_the_awakening_is_not_lost(qapp):
    _w, animator = make(qapp, S.INITIALISING)
    animator.play_awakening()
    animator.advance(1.0)
    animator.set_state(S.IDLE)
    assert animator.awakening and animator.state is S.IDLE
    for _ in range(round(aw.DURATION / STEP)):
        animator.advance(STEP)
    for _ in range(30):
        animator.advance(STEP)
    assert animator.state is S.IDLE and animator.frame.tint == rest_frame(S.IDLE).tint


def test_the_clock_stops_after_an_offline_awakening_settles(qapp):
    _w, animator = make(qapp, S.OFFLINE)
    animator.play_awakening()
    for _ in range(round((aw.DURATION + 1.0) / STEP)):
        animator.advance(STEP)
    assert not animator.running


# -- pictures ---------------------------------------------------------------------------------


def _gold_share(widget):
    img = widget.grab().toImage()
    gold = total = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200 and max(c.red(), c.green(), c.blue()) > 70:
                total += 1
                h, _l, s = colorsys.rgb_to_hls(c.redF(), c.greenF(), c.blueF())
                gold += 25 <= h * 360 <= 55 and s > 0.15
    return gold / total if total else 0.0


def test_the_picture_goes_from_gold_to_blue(qapp):
    widget, animator = make(qapp, size=160)
    animator.play_awakening()
    shares = []
    for second in (1.5, 2.6, 3.6, 4.4):
        while animator._awake_t is not None and animator._awake_t < second:
            animator.advance(STEP)
        shares.append(_gold_share(widget))
    assert shares[0] > 0.6 and shares[-1] < 0.5  # gold at first, mostly blue at the end
    assert shares[0] > shares[-1] + 0.3


@pytest.mark.parametrize("size", (28, 56, 140, 280))
def test_it_renders_at_every_size(qapp, size):
    widget, animator = make(qapp, size=size)
    animator.play_awakening()
    for _ in range(round(aw.DURATION / STEP / 6)):
        for _ in range(6):
            animator.advance(STEP)
        assert not widget.grab().toImage().isNull()
