"""the awakening: how the reactor comes to life when jarvis really starts (about 4.8 s).

a pure timeline, `awakening_frame(t)`, no qt and no timers of its own. five stages:

    dormant       0.0 - 0.7   near-black, a faint warm gold point, a faint outline
    formation     0.7 - 1.9   gold traces draw the geometry, layer after layer, outside in;
                              a gold-white comet circles the outer arcs
    assembly      1.9 - 2.9   the rings glide into alignment and start turning, the core
                              intensifies, a controlled pulse expands outward
    activation    2.9 - 4.2   gold becomes blue-cyan as a wavefront travels from the core
                              out through the layers; gold lingers on the outermost ones
    online        4.2 - 4.8   the lingering gold fades, the core settles to its idle level

it is only played on a real app launch (never when the overlay opens), and `should_play`
decides that from the settings. nothing flashes: brightness and colour change continuously.
"""

from __future__ import annotations

import math

from jarvis.ui import reactor_geometry as geo
from jarvis.ui import reactor_motion as motion
from jarvis.ui.reactor_frame import REST_ANGLES, ReactorFrame
from jarvis.ui.tokens import COLORS

DURATION = 4.8
STAGES = (  # name, start second
    ("dormant", 0.0), ("formation", 0.7), ("assembly", 1.9), ("activation", 2.9), ("online", 4.2),
)  # fmt: skip

# the order layers appear in (outside in), with the second each starts drawing
_FORM_START = {
    "bezel": 0.55, "ticks": 0.75, "outer": 0.95, "band": 1.10, "track": 1.25,
    "orbit_a": 1.35, "orbit_b": 1.45, "contain": 1.55, "spokes": 1.65, "particles": 1.75,
}  # fmt: skip
_FORM_SECONDS = 0.5
# how far out each layer sits, for the gold-to-blue wavefront (core first)
_RADIUS_ORDER = {
    "core": 0.0, "contain": 0.30, "spokes": 0.40, "orbit_b": 0.42, "orbit_a": 0.48, "track": 0.56,
    "band": 0.66, "particles": 0.70, "outer": 0.80, "ticks": 0.95, "bezel": 1.0,
}  # fmt: skip
_LINGER = {"bezel": 0.55, "ticks": 0.45, "outer": 0.3}  # gold that stays on the outer layers
_OFFSET = {"outer": -140.0, "band": 120.0, "track": -170.0, "orbit_a": 150.0, "orbit_b": -110.0,
           "contain": 90.0, "particles": -200.0}  # fmt: skip
_ACT_START, _ACT_END = 2.9, 4.2
_ONLINE_START = 4.2


def speed_factor_at(t: float) -> float:
    """how fast the rings turn (a multiple of their idle speed) at second t."""
    return 0.3 + 1.7 * _p(t, 1.9, 1.5)


def stage_at(t: float) -> str:
    name = STAGES[0][0]
    for stage, start in STAGES:
        if t >= start:
            name = stage
    return name


def _p(t: float, start: float, length: float) -> float:
    return motion.ease((t - start) / length)


def should_play(*, play_awakening: bool, reduce_motion: bool, decorative_animation: bool,
                real_launch: bool) -> bool:
    """the awakening runs only on a real launch, never when the overlay opens, and never when
    it is switched off or motion is reduced."""
    return real_launch and play_awakening and decorative_animation and not reduce_motion


def awakening_frame(t: float) -> ReactorFrame:
    t = max(0.0, min(DURATION, t))
    reveal = {"core": 0.0}
    for layer, start in _FORM_START.items():
        reveal[layer] = _p(t, start, _FORM_SECONDS)
    reveal["bezel"] = max(0.12, reveal["bezel"])  # a faint outline is there from the start
    reveal["particles"] = max(reveal["particles"], 0.25 * _p(t, 0.2, 0.5))  # dormant specks

    # the core: a faint warm point, then it grows with the assembly and settles at 1.0
    point = _p(t, 0.1, 0.6) * 0.18
    reveal["core"] = max(point, _p(t, 1.2, 1.9))
    glow = 0.22 + 0.5 * _p(t, 0.7, 1.2) + 0.45 * _p(t, 1.9, 1.2) - 0.17 * _p(t, _ONLINE_START, 0.5)

    # gold -> blue: a wavefront starting at the core and moving out through the layers
    front = -0.5 + 2.0 * max(0.0, min(1.0, (t - _ACT_START) / (_ACT_END - _ACT_START)))
    settle = _p(t, _ONLINE_START, DURATION - _ONLINE_START)
    gold = {}
    for layer, radius in _RADIUS_ORDER.items():
        blue = motion.ease((front - radius) / 0.6)
        if layer in _LINGER:  # the outer layers keep some gold until the very end
            gold[layer] = max(1.0 - blue, _LINGER[layer] * blue) * (1.0 - settle)
        else:
            gold[layer] = 1.0 - blue

    # rings glide into alignment, then keep turning at an increasing pace
    glide = 1.0 - _p(t, 1.9, 1.2)
    ramp = speed_factor_at(t)
    angles = {}
    for layer, speed in motion.BASE_SPEED.items():
        angles[layer] = (REST_ANGLES[layer] + _OFFSET[layer] * glide + speed * ramp * t) % 360.0

    # a gold-white comet circles the outer arcs from formation to activation
    comet_in, comet_out = _p(t, 0.9, 0.5), 1.0 - _p(t, 2.9, 1.0)
    energy = 0.9 * comet_in * comet_out
    comet_gold = 1.0 - _p(t, 3.0, 0.9)

    # one controlled pulse expands outward as the assembly completes
    pulse, radius = 0.0, 0.0
    pulse_p = (t - 2.75) / 0.9
    if 0.0 <= pulse_p <= 1.0:
        pulse, radius = 0.7 * math.sin(math.pi * pulse_p), 0.15 + 0.85 * motion.ease(pulse_p)
    # a soft second ring, after the first has gone, as the blue takes over
    p2 = (t - 3.65) / 0.8
    if 0.0 <= p2 <= 1.0:
        pulse, radius = 0.35 * math.sin(math.pi * p2), 0.2 + 0.7 * p2

    return ReactorFrame(
        tint=COLORS.cyan,
        dim=1.0,
        glow=max(0.0, glow),
        breath=0.0,
        accent=1.0,
        node_phase=(t / 2.5) % 1.0,
        energy=energy,
        energy_angle=(t * 210.0) % 360.0,
        energy_gold=comet_gold,
        pulse=pulse,
        pulse_radius=radius,
        pulse_color=COLORS.champagne if t < _ACT_START + 0.7 else COLORS.cyan,
        angles=angles,
        reveal=reveal,
        gold=gold,
    )


def layers_in_order() -> list[str]:
    """the layers, in the order the formation stage draws them."""
    return [layer for layer in geo.LAYERS if layer in _FORM_START]
