"""the shape of the reactor, as plain numbers (no qt, so it is easy to test).

everything is in unit coordinates: 1.0 is the radius of the whole reactor. angles are compass
degrees, clockwise from twelve o'clock.

there are three hand-tuned specs, not one drawing scaled down:
    large    the full composition (about 200 px and up)
    medium   same geometry and layers, minus the micro detail (about 96 px and up)
    small    a miniature that still reads as the reactor: bezel, scale, segmented arcs,
             mechanical band with nodes, orbit arc, containment ring, core.

layers, outside in (the names are the keys used for angles, reveal and gold in a frame):
    bezel      outer frame ring and dash ring
    ticks      precision scale, with a gold index mark at twelve o'clock
    outer      irregular segmented energy arcs on a faint track
    band       mechanical band: notches, heavy blocks, illuminated nodes
    track      thin track carrying three gold markers
    orbit_a    inner orbit arcs, clockwise
    orbit_b    inner orbit arcs, counter-clockwise
    contain    containment double ring with micro ticks
    spokes     energy pathways from the containment ring to the band, with nodes
    particles  small points sitting on the orbits
    core       halo, plasma, lens ring, bright point

the asymmetry is deliberate: arcs, nodes and spokes are unevenly spaced so it looks engineered.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

LAYERS = (
    "bezel", "ticks", "outer", "band", "track",
    "orbit_a", "orbit_b", "contain", "spokes", "particles", "core",
)  # fmt: skip
ROTATING = ("outer", "band", "track", "orbit_a", "orbit_b", "contain", "particles")
LEVELS = ("large", "medium", "small")
LARGE_FROM = 200
MEDIUM_FROM = 96
MIN_TICK_PITCH_PX = 2.6  # ticks closer than this turn to mush, so the minor ones are dropped


@dataclass(frozen=True)
class Arc:
    start: float  # compass degrees
    span: float
    width: float  # unit radius


@dataclass(frozen=True)
class Spoke:
    angle: float
    inner: float
    outer: float


@dataclass(frozen=True)
class Particle:
    radius: float
    angle: float
    size: float  # unit radius


@dataclass(frozen=True)
class Tick:
    angle: float
    inner: float
    outer: float
    major: bool


@dataclass(frozen=True)
class Spec:
    name: str
    min_px: float  # no stroke is ever thinner than this many pixels
    bezel_radius: float
    bezel_width: float
    dash_radius: float  # 0 = none
    tick_count: int
    tick_major_every: int
    tick_outer: float
    tick_minor: float  # lengths, unit radius
    tick_major: float
    outer_radius: float
    outer_track: float  # width of the faint track under the arcs
    outer_arcs: tuple[Arc, ...]
    band_radius: float
    band_width: float
    band_notches: int
    band_blocks: tuple[Arc, ...]
    node_angles: tuple[float, ...]
    node_size: float
    track_radius: float  # 0 = none
    track_markers: tuple[float, ...]
    orbit_a_radius: float
    orbit_a: tuple[Arc, ...]
    orbit_b_radius: float  # 0 = none
    orbit_b: tuple[Arc, ...]
    contain_radius: float
    contain_width: float
    contain_inner: float  # 0 = none
    contain_ticks: int
    spokes: tuple[Spoke, ...]
    particles: tuple[Particle, ...]
    halo_radius: float
    plasma_radius: float
    lens_radius: float  # 0 = none
    point_radius: float


LARGE = Spec(
    name="large", min_px=0.9,
    bezel_radius=0.985, bezel_width=0.007, dash_radius=0.915,
    tick_count=120, tick_major_every=10, tick_outer=0.955, tick_minor=0.022, tick_major=0.05,
    outer_radius=0.80, outer_track=0.004,
    outer_arcs=(Arc(-14, 96, 0.030), Arc(92, 52, 0.019), Arc(150, 74, 0.034),
                Arc(232, 36, 0.016), Arc(276, 58, 0.026)),
    band_radius=0.655, band_width=0.095, band_notches=36,
    band_blocks=(Arc(8, 44, 0.052), Arc(134, 28, 0.052), Arc(214, 62, 0.052)),
    node_angles=(12, 71, 133, 190, 252, 310), node_size=0.017,
    track_radius=0.555, track_markers=(0, 124, 238),
    orbit_a_radius=0.48,
    orbit_a=(Arc(20, 110, 0.016), Arc(170, 48, 0.010), Arc(250, 70, 0.022)),
    orbit_b_radius=0.405,
    orbit_b=(Arc(60, 80, 0.012), Arc(200, 120, 0.018)),
    contain_radius=0.325, contain_width=0.012, contain_inner=0.292, contain_ticks=36,
    spokes=(Spoke(18, 0.30, 0.50), Spoke(84, 0.30, 0.46), Spoke(150, 0.30, 0.52),
            Spoke(226, 0.30, 0.47), Spoke(300, 0.30, 0.50)),
    particles=(Particle(0.48, 40, 0.010), Particle(0.48, 205, 0.008), Particle(0.405, 110, 0.009),
               Particle(0.405, 280, 0.007), Particle(0.80, 150, 0.011), Particle(0.80, 330, 0.008),
               Particle(0.555, 70, 0.008), Particle(0.555, 300, 0.009)),
    halo_radius=0.30, plasma_radius=0.205, lens_radius=0.135, point_radius=0.065,
)  # fmt: skip

MEDIUM = Spec(
    name="medium", min_px=1.0,
    bezel_radius=0.98, bezel_width=0.012, dash_radius=0.0,
    tick_count=60, tick_major_every=5, tick_outer=0.95, tick_minor=0.032, tick_major=0.065,
    outer_radius=0.79, outer_track=0.006,
    outer_arcs=(Arc(-14, 96, 0.040), Arc(100, 46, 0.026), Arc(160, 70, 0.044),
                Arc(250, 80, 0.032)),
    band_radius=0.64, band_width=0.11, band_notches=18,
    band_blocks=(Arc(8, 44, 0.06), Arc(150, 30, 0.06), Arc(220, 60, 0.06)),
    node_angles=(12, 83, 160, 238, 306), node_size=0.026,
    track_radius=0.545, track_markers=(0, 124, 238),
    orbit_a_radius=0.465,
    orbit_a=(Arc(20, 120, 0.024), Arc(190, 90, 0.016)),
    orbit_b_radius=0.385,
    orbit_b=(Arc(60, 90, 0.018), Arc(210, 110, 0.026)),
    contain_radius=0.305, contain_width=0.018, contain_inner=0.265, contain_ticks=0,
    spokes=(Spoke(30, 0.28, 0.46), Spoke(140, 0.28, 0.46), Spoke(270, 0.28, 0.46)),
    particles=(Particle(0.465, 40, 0.014), Particle(0.385, 250, 0.012),
               Particle(0.79, 150, 0.014)),
    halo_radius=0.30, plasma_radius=0.20, lens_radius=0.125, point_radius=0.065,
)  # fmt: skip

SMALL = Spec(
    name="small", min_px=1.25,
    bezel_radius=0.955, bezel_width=0.07, dash_radius=0.0,
    tick_count=24, tick_major_every=6, tick_outer=0.90, tick_minor=0.07, tick_major=0.13,
    outer_radius=0.66, outer_track=0.0,
    outer_arcs=(Arc(-20, 110, 0.095), Arc(110, 60, 0.075), Arc(190, 100, 0.095)),
    band_radius=0.50, band_width=0.12, band_notches=0,
    band_blocks=(Arc(10, 70, 0.07), Arc(200, 90, 0.07)),
    node_angles=(40, 160, 280), node_size=0.07,
    track_radius=0.0, track_markers=(),
    orbit_a_radius=0.355,
    orbit_a=(Arc(30, 160, 0.07),),
    orbit_b_radius=0.0, orbit_b=(),
    contain_radius=0.0, contain_width=0.0, contain_inner=0.0, contain_ticks=0,
    spokes=(), particles=(),
    halo_radius=0.30, plasma_radius=0.215, lens_radius=0.0, point_radius=0.10,
)  # fmt: skip

SPECS = {"large": LARGE, "medium": MEDIUM, "small": SMALL}


def level_for(diameter: float) -> str:
    if diameter >= LARGE_FROM:
        return "large"
    if diameter >= MEDIUM_FROM:
        return "medium"
    return "small"


def spec_for(diameter: float) -> Spec:
    return SPECS[level_for(diameter)]


def px_width(unit_width: float, radius_px: float, spec: Spec) -> float:
    """a stroke width in pixels, never thinner than the spec's floor."""
    return max(spec.min_px, unit_width * radius_px)


def tick_marks(spec: Spec, radius_px: float, rotation: float = 0.0) -> list[Tick]:
    """the ticks that fit at this size. minor ticks go first when they get too dense; the
    majors go next. nothing is dropped from a size where the pitch is comfortable."""
    if spec.tick_count <= 0:
        return []
    circumference = 2 * math.pi * spec.tick_outer * radius_px
    minor_pitch = circumference / spec.tick_count
    major_pitch = minor_pitch * spec.tick_major_every
    if major_pitch < MIN_TICK_PITCH_PX * 2:
        return []
    keep_minor = minor_pitch >= MIN_TICK_PITCH_PX
    step = 360.0 / spec.tick_count
    marks = []
    for i in range(spec.tick_count):
        major = i % spec.tick_major_every == 0
        if not major and not keep_minor:
            continue
        length = spec.tick_major if major else spec.tick_minor
        marks.append(Tick((i * step + rotation) % 360.0, spec.tick_outer - length, spec.tick_outer, major))
    return marks


def qt_arc(start: float, span: float) -> tuple[int, int]:
    """convert a clockwise compass arc to qt's drawArc arguments (1/16 degree units,
    counter-clockwise from three o'clock)."""
    return round((90.0 - start - span) * 16), round(span * 16)


def polar(angle: float, radius: float) -> tuple[float, float]:
    """a compass angle and radius as x, y with y pointing down (screen coordinates)."""
    a = math.radians(angle)
    return radius * math.sin(a), -radius * math.cos(a)


def outermost_radius(spec: Spec) -> float:
    return spec.bezel_radius + spec.bezel_width / 2


def ring_radii(spec: Spec) -> list[float]:
    """the radius of every ring layer, outside in; used to check the layers do not collide."""
    radii = [spec.bezel_radius, spec.outer_radius, spec.band_radius]
    for r in (spec.track_radius, spec.orbit_a_radius, spec.orbit_b_radius, spec.contain_radius):
        if r:
            radii.append(r)
    return radii
