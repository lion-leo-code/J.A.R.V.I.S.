"""one moment of the reactor: every number the renderer needs, and nothing else.

the animator (later task) builds a new frame every tick; the widget just draws the latest one.
frames are immutable. `rest_frame(state)` is the still look of each assistant state.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from jarvis.core.state import AssistantState
from jarvis.ui.painting import mix
from jarvis.ui.tokens import COLORS, REACTOR_COLOR

REST_ANGLES = {
    "outer": 12.0, "band": 30.0, "track": 0.0, "orbit_a": 40.0,
    "orbit_b": 200.0, "contain": 0.0, "particles": 0.0,
}  # fmt: skip


@dataclass(frozen=True)
class ReactorFrame:
    tint: str = COLORS.cyan  # the main colour of the lit parts
    dim: float = 1.0  # overall brightness, 0..1 (offline is dark)
    glow: float = 1.0  # core strength; above 1 is a brighter core
    breath: float = 0.0  # -1..1, swells the core slightly
    accent: float = 1.0  # strength of the gold technical markings, 0..1
    node_phase: float = 0.0  # 0..1, pulses the nodes
    energy: float = 0.0  # 0..1, a bright comet travelling along the outer arcs
    energy_angle: float = 0.0
    energy_gold: float = 0.0
    pulse: float = 0.0  # 0..1 strength of an expanding ring
    pulse_radius: float = 0.0  # unit radius of that ring
    pulse_color: str = COLORS.cyan
    angles: dict[str, float] = field(default_factory=lambda: dict(REST_ANGLES))
    reveal: dict[str, float] = field(default_factory=dict)  # layer -> 0..1, default 1
    gold: dict[str, float] = field(default_factory=dict)  # layer -> 0..1 mix toward gold

    def angle_of(self, layer: str) -> float:
        return self.angles.get(layer, 0.0)

    def reveal_of(self, layer: str) -> float:
        return max(0.0, min(1.0, self.reveal.get(layer, 1.0)))

    def gold_of(self, layer: str) -> float:
        return max(0.0, min(1.0, self.gold.get(layer, 0.0)))

    def with_(self, **changes) -> ReactorFrame:
        return replace(self, **changes)


def rest_frame(state: AssistantState) -> ReactorFrame:
    """the still look of a state: same geometry, different light, energy and colour."""
    tint = REACTOR_COLOR[state]
    base = ReactorFrame(tint=tint, pulse_color=tint)
    if state is AssistantState.OFFLINE:
        return base.with_(dim=0.4, glow=0.2, accent=0.4)
    if state is AssistantState.INITIALISING:
        return base.with_(
            glow=0.85, gold=dict.fromkeys(("bezel", "ticks", "outer", "band", "track", "orbit_a",
                                           "orbit_b", "contain", "spokes", "particles", "core"), 1.0),
            energy=0.8, energy_angle=300.0, energy_gold=1.0,
        )  # fmt: skip
    if state is AssistantState.THINKING:
        return base.with_(
            glow=1.5, energy=1.0, energy_angle=40.0, node_phase=0.3,
            pulse=0.4, pulse_radius=0.43, accent=1.0,
            angles={**REST_ANGLES, "orbit_a": 95.0, "orbit_b": 140.0, "outer": 40.0},
        )  # fmt: skip
    if state is AssistantState.EXECUTING:
        return base.with_(glow=1.6, energy=1.0, energy_angle=110.0, node_phase=0.6, accent=0.6)
    if state is AssistantState.COMPLETED:
        return base.with_(glow=1.15, pulse=0.8, pulse_radius=0.72, accent=0.5)
    if state is AssistantState.ERROR:
        return base.with_(glow=0.9, pulse=0.55, pulse_radius=0.58, accent=0.3)
    return base  # idle


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _lerp_map(a: dict[str, float], b: dict[str, float], t: float, default: float) -> dict[str, float]:
    return {k: _lerp(a.get(k, default), b.get(k, default), t) for k in a.keys() | b.keys()}


def blend(a: ReactorFrame, b: ReactorFrame, t: float) -> ReactorFrame:
    """a smooth step from look `a` to look `b` (t is 0..1). colours and numbers are mixed;
    angles, comet position and node phase come from `b` because the animator owns them."""
    t = max(0.0, min(1.0, t))
    if t >= 1.0:
        return b
    return replace(
        b,
        tint=mix(a.tint, b.tint, t),
        pulse_color=mix(a.pulse_color, b.pulse_color, t),
        dim=_lerp(a.dim, b.dim, t),
        glow=_lerp(a.glow, b.glow, t),
        breath=_lerp(a.breath, b.breath, t),
        accent=_lerp(a.accent, b.accent, t),
        energy=_lerp(a.energy, b.energy, t),
        energy_gold=_lerp(a.energy_gold, b.energy_gold, t),
        pulse=_lerp(a.pulse, b.pulse, t),
        pulse_radius=_lerp(a.pulse_radius, b.pulse_radius, t),
        reveal=_lerp_map(a.reveal, b.reveal, t, 1.0),
        gold=_lerp_map(a.gold, b.gold, t, 0.0),
    )