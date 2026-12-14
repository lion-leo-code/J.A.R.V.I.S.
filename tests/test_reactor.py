"""the reactor: geometry numbers, frames, and pixels at every state and size."""

from __future__ import annotations

import colorsys

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from jarvis.core.state import AssistantState
from jarvis.ui import reactor_geometry as geo
from jarvis.ui.painting import mix
from jarvis.ui.reactor import ReactorWidget
from jarvis.ui.reactor_frame import ReactorFrame, rest_frame
from jarvis.ui.tokens import COLORS, REACTOR_COLOR, hex_to_rgb

SIZES = (28, 40, 56, 72, 96, 140, 200, 280)
STATES = list(AssistantState)


def render(state=AssistantState.IDLE, size=200, frame=None) -> QImage:
    w = ReactorWidget(state)
    w.setFixedSize(size, size)
    if frame is not None:
        w.set_frame(frame)
    shot = w.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    flat = QImage(shot.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor(COLORS.background))  # what the user sees: the reactor over the background
    painter = QPainter(flat)
    painter.drawImage(0, 0, shot)
    painter.end()
    return flat


def lit(img: QImage, floor: int = 60):
    out = []
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if max(c.red(), c.green(), c.blue()) >= floor:
                out.append((c.red(), c.green(), c.blue()))
    return out


def gold_like(rgb) -> bool:
    h, _l, s = colorsys.rgb_to_hls(*(v / 255 for v in rgb))
    return 25 <= h * 360 <= 55 and s > 0.15


# -- geometry ------------------------------------------------------------------


def test_levels_follow_size():
    assert [geo.level_for(d) for d in (28, 95, 96, 199, 200, 400)] == [
        "small", "small", "medium", "medium", "large", "large"]  # fmt: skip


@pytest.mark.parametrize("spec", geo.SPECS.values(), ids=lambda s: s.name)
def test_every_level_keeps_the_recognisable_structure(spec):
    # never "a dot and two circles": each level has a frame, a scale, segmented arcs,
    # a band with nodes, an orbit arc and a core
    assert spec.bezel_radius and spec.tick_count and len(spec.outer_arcs) >= 3
    assert spec.band_blocks and len(spec.node_angles) >= 3
    assert spec.orbit_a and spec.plasma_radius and spec.point_radius


def test_detail_is_reduced_not_redesigned():
    assert geo.SMALL.tick_count < geo.MEDIUM.tick_count < geo.LARGE.tick_count
    assert len(geo.SMALL.outer_arcs) <= len(geo.MEDIUM.outer_arcs) <= len(geo.LARGE.outer_arcs)
    assert geo.SMALL.min_px > geo.LARGE.min_px  # small sizes get heavier strokes


@pytest.mark.parametrize("spec", geo.SPECS.values(), ids=lambda s: s.name)
def test_rings_are_ordered_outside_in_and_inside_the_unit_circle(spec):
    radii = geo.ring_radii(spec)
    assert radii == sorted(radii, reverse=True)
    assert len(set(radii)) == len(radii)
    assert geo.outermost_radius(spec) <= 1.0
    assert spec.plasma_radius < min(r for r in radii if r)


@pytest.mark.parametrize("spec", geo.SPECS.values(), ids=lambda s: s.name)
def test_layout_is_deliberately_asymmetric(spec):
    spans = {round(a.span) for a in spec.outer_arcs}
    assert len(spans) >= 3  # arcs of different lengths
    gaps = sorted({round((b - a) % 360) for a, b in zip(spec.node_angles, spec.node_angles[1:])})
    assert len(gaps) >= 2 or len(spec.node_angles) <= 3  # uneven node spacing


def test_stroke_floor_in_pixels():
    spec = geo.SMALL
    assert geo.px_width(0.001, 14, spec) == spec.min_px
    assert geo.px_width(0.2, 100, spec) == 20


def test_ticks_thin_out_when_too_dense_and_never_overlap():
    large = geo.tick_marks(geo.LARGE, 140)
    assert len(large) == geo.LARGE.tick_count
    tiny = geo.tick_marks(geo.SMALL, 10)
    assert 0 < len(tiny) < geo.SMALL.tick_count or tiny == []
    for spec in geo.SPECS.values():
        for radius in (10, 14, 27, 50, 100, 140):
            marks = geo.tick_marks(spec, radius)
            if len(marks) > 1:
                pitch = 2 * 3.14159 * spec.tick_outer * radius / spec.tick_count
                step = 1 if len(marks) == spec.tick_count else spec.tick_major_every
                assert pitch * step >= geo.MIN_TICK_PITCH_PX - 1e-6


def test_qt_arc_and_polar():
    assert geo.qt_arc(0, 90) == (0, 90 * 16)  # twelve o'clock clockwise to three o'clock
    x, y = geo.polar(90, 1.0)
    assert (round(x, 6), round(y, 6)) == (1.0, 0.0)
    x, y = geo.polar(0, 1.0)
    assert (round(x, 6), round(y, 6)) == (0.0, -1.0)


# -- frames -------------------------------------------------------------------


def test_every_state_has_a_rest_frame_in_its_own_colour():
    for state in STATES:
        assert rest_frame(state).tint == REACTOR_COLOR[state]


def test_state_character_is_in_the_numbers():
    off, idle = rest_frame(AssistantState.OFFLINE), rest_frame(AssistantState.IDLE)
    thinking, executing = rest_frame(AssistantState.THINKING), rest_frame(AssistantState.EXECUTING)
    assert off.dim < 0.5 < idle.dim and off.energy == 0
    assert thinking.glow > idle.glow and thinking.energy > 0
    assert executing.glow >= thinking.glow and executing.energy >= thinking.energy
    assert rest_frame(AssistantState.COMPLETED).pulse > 0
    assert rest_frame(AssistantState.ERROR).pulse > 0
    assert rest_frame(AssistantState.IDLE).pulse == 0


def test_initialising_is_gold_and_idle_is_not():
    init, idle = rest_frame(AssistantState.INITIALISING), rest_frame(AssistantState.IDLE)
    assert all(init.gold_of(layer) == 1.0 for layer in geo.LAYERS)
    assert all(idle.gold_of(layer) == 0.0 for layer in geo.LAYERS)


def test_frame_accessors_clamp_and_default():
    f = ReactorFrame(reveal={"core": 3.0}, gold={"band": -1.0})
    assert f.reveal_of("core") == 1.0 and f.reveal_of("outer") == 1.0
    assert f.gold_of("band") == 0.0 and f.angle_of("nothing") == 0.0


def test_mix_endpoints():
    assert mix("#000000", "#FFFFFF", 0) == "#000000"
    assert mix("#000000", "#FFFFFF", 1) == "#FFFFFF"
    assert mix("#000000", "#FFFFFF", 5) == "#FFFFFF"
    assert hex_to_rgb(mix("#000000", "#FFFFFF", 0.5)) == (128, 128, 128)


# -- the widget ---------------------------------------------------------------


def test_widget_defaults_and_state_changes(qapp):
    w = ReactorWidget()
    assert w.state is AssistantState.IDLE and w.color == COLORS.cyan
    w.set_state(AssistantState.ERROR)
    assert w.color == COLORS.error and w.frame.tint == COLORS.error
    assert "error" in w.accessibleDescription()


def test_widget_is_square_and_has_a_minimum(qapp):
    w = ReactorWidget()
    assert w.hasHeightForWidth() and w.heightForWidth(120) == 120
    assert w.minimumSize().width() >= 24


def test_widget_picks_the_level_from_its_size(qapp):
    for size, level in ((28, "small"), (120, "medium"), (260, "large")):
        w = ReactorWidget()
        w.setFixedSize(size, size)
        assert w.level == level


def test_set_angle_and_glow_validate(qapp):
    w = ReactorWidget()
    w.set_angle("orbit_a", 370)
    assert w.angle("orbit_a") == 10
    with pytest.raises(KeyError):
        w.set_angle("nope", 1)
    w.set_glow(5)
    assert w.glow == 2.0
    w.set_glow(-1)
    assert w.glow == 0.0


# -- pixels: every state at every size ----------------------------------------------


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("state", STATES, ids=lambda s: s.value)
def test_every_state_draws_at_every_size(qapp, state, size):
    img = render(state, size)
    pixels = lit(img, 40 if state is AssistantState.OFFLINE else 60)
    assert len(pixels) > size * size * 0.015, "reactor is too empty to read"
    corner = img.pixelColor(0, 0)
    assert corner.alpha() < 40 or max(corner.red(), corner.green(), corner.blue()) < 40


@pytest.mark.parametrize("size", (28, 40, 56))
def test_small_reactors_are_miniatures_not_a_dot_and_two_circles(qapp, size):
    img = render(AssistantState.IDLE, size)
    centre = size // 2
    # count colour transitions along a ray: a bezel, arcs, band, orbit and core give many
    # separate bands, whereas a dot with two circles gives at most four
    edges, previous = 0, False
    for x in range(centre, size):
        c = img.pixelColor(x, centre)
        on = max(c.red(), c.green(), c.blue()) > 70
        edges += on != previous
        previous = on
    assert edges >= 4
    # ink is spread over the whole radius, not concentrated at the centre
    ring = [
        1 for y in range(size) for x in range(size)
        if ((x - centre) ** 2 + (y - centre) ** 2) ** 0.5 > size * 0.3
        and max(*img.pixelColor(x, y).getRgb()[:3]) > 70
    ]  # fmt: skip
    assert len(ring) > size * 1.5


@pytest.mark.parametrize("size", (28, 72, 280))
def test_offline_is_dark_and_still(qapp, size):
    off, idle = render(AssistantState.OFFLINE, size), render(AssistantState.IDLE, size)
    assert sum(map(sum, lit(off, 20))) < sum(map(sum, lit(idle, 20))) * 0.6
    assert len([p for p in lit(off, 90) if p[2] > 200]) < 3  # no cyan-white core


@pytest.mark.parametrize("size", (56, 280))
def test_idle_is_blue_and_cyan_with_only_a_little_gold(qapp, size):
    pixels = lit(render(AssistantState.IDLE, size), 60)
    gold = [p for p in pixels if gold_like(p)]
    assert len(gold) / len(pixels) < 0.06, "gold must stay a selective accent"
    blue = [p for p in pixels if p[2] > p[0] * 1.4]
    assert len(blue) / len(pixels) > 0.7


@pytest.mark.parametrize("size", (28, 280))
def test_initialising_is_gold_dominant(qapp, size):
    pixels = lit(render(AssistantState.INITIALISING, size), 60)
    gold = [p for p in pixels if gold_like(p)]
    assert len(gold) / len(pixels) > 0.5


def test_gold_accents_exist_at_idle_on_the_large_reactor(qapp):
    assert any(gold_like(p) for p in lit(render(AssistantState.IDLE, 280), 60))


def test_completed_and_error_tint_the_reactor(qapp):
    def dominant(state):
        px = lit(render(state, 200), 80)
        return tuple(sum(c[i] for c in px) / len(px) for i in range(3))

    r, g, b = dominant(AssistantState.COMPLETED)
    assert g > r
    r, g, b = dominant(AssistantState.ERROR)
    assert r > g and r > b * 0.9


def test_pulse_and_energy_change_the_picture(qapp):
    base = rest_frame(AssistantState.IDLE)
    quiet = render(frame=base, size=200)
    pulsed = render(frame=base.with_(pulse=1.0, pulse_radius=0.9), size=200)
    comet = render(frame=base.with_(energy=1.0, energy_angle=120), size=200)
    assert quiet != pulsed and quiet != comet


def test_reveal_builds_the_reactor_up_progressively(qapp):
    base = rest_frame(AssistantState.IDLE)
    empty = base.with_(reveal=dict.fromkeys(geo.LAYERS, 0.0))
    half = base.with_(reveal={**dict.fromkeys(geo.LAYERS, 0.0), "core": 1.0, "bezel": 1.0})
    counts = [len(lit(render(frame=f, size=200), 60)) for f in (empty, half, base)]
    assert counts[0] < counts[1] < counts[2]


def test_rotating_a_layer_moves_pixels_but_not_the_stationary_scale(qapp):
    base = rest_frame(AssistantState.IDLE)
    turned = base.with_(angles={**base.angles, "orbit_a": base.angle_of("orbit_a") + 90})
    assert render(frame=base, size=200) != render(frame=turned, size=200)
    again = render(frame=base, size=200)
    assert again == render(frame=base, size=200)  # drawing is deterministic


def test_gold_to_blue_mix_is_per_layer(qapp):
    base = rest_frame(AssistantState.IDLE)
    wave = base.with_(gold={"bezel": 1.0, "outer": 0.5})
    assert render(frame=wave, size=200) != render(frame=base, size=200)
