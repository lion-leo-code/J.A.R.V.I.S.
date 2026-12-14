"""how the reactor moves in each state, as pure functions of time (no qt, easy to test).

layers turn at different speeds and in different directions (positive is clockwise); the scale,
notches and spokes stay still. a state scales the whole motion: offline is frozen, idle is a slow
drift, thinking and executing are faster and more purposeful.
"""

from __future__ import annotations

import math

from jarvis.core.state import AssistantState

# degrees per second at idle, per rotating layer. mixed directions on purpose.
BASE_SPEED = {
    "outer": 3.0, "band": -1.6, "track": 2.2, "orbit_a": 7.0,
    "orbit_b": -5.0, "contain": 1.4, "particles": 6.0,
}  # fmt: skip

SPEED_FACTOR = {
    AssistantState.OFFLINE: 0.0,
    AssistantState.INITIALISING: 1.6,
    AssistantState.IDLE: 1.0,
    AssistantState.THINKING: 3.0,
    AssistantState.EXECUTING: 4.2,
    AssistantState.COMPLETED: 1.0,
    AssistantState.ERROR: 0.3,
}
COMET_SPEED = {  # degrees per second of the energy comet along the outer arcs
    AssistantState.INITIALISING: 210.0,
    AssistantState.THINKING: 130.0,
    AssistantState.EXECUTING: 260.0,
}
BREATH_PERIOD = {  # seconds per breath of the core; 0 means it does not breathe
    AssistantState.OFFLINE: 0.0,
    AssistantState.INITIALISING: 2.2,
    AssistantState.IDLE: 4.6,
    AssistantState.THINKING: 1.9,
    AssistantState.EXECUTING: 1.4,
    AssistantState.COMPLETED: 3.5,
    AssistantState.ERROR: 5.5,
}
NODE_PERIOD = {  # seconds for the nodes to complete one pulse cycle
    AssistantState.IDLE: 6.0,
    AssistantState.THINKING: 2.2,
    AssistantState.EXECUTING: 1.4,
    AssistantState.INITIALISING: 2.5,
}
TRAVEL_PERIOD = {AssistantState.THINKING: 1.7, AssistantState.EXECUTING: 1.1}  # pulses between rings
ONE_SHOT_SECONDS = {AssistantState.COMPLETED: 0.9, AssistantState.ERROR: 1.2}
TRANSITION_SECONDS = 0.45
LONG_TRANSITION_SECONDS = 0.7  # into or out of the gold initialising look


def speed_factor(state: AssistantState) -> float:
    return SPEED_FACTOR[state]


def ease(t: float) -> float:
    """smoothstep: gentle at both ends."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def transition_seconds(old: AssistantState, new: AssistantState) -> float:
    gold = AssistantState.INITIALISING
    return LONG_TRANSITION_SECONDS if gold in (old, new) else TRANSITION_SECONDS


def breath(state: AssistantState, t: float) -> float:
    period = BREATH_PERIOD[state]
    return math.sin(2 * math.pi * t / period) if period else 0.0


def node_phase(state: AssistantState, t: float) -> float:
    period = NODE_PERIOD.get(state)
    return (t / period) % 1.0 if period else 0.0


def comet_angle(state: AssistantState, t: float) -> float:
    return (t * COMET_SPEED.get(state, 0.0)) % 360.0


def travelling_pulse(state: AssistantState, t: float) -> tuple[float, float]:
    """(strength, unit radius) of the pulse that runs between the rings while working."""
    period = TRAVEL_PERIOD.get(state)
    if not period:
        return 0.0, 0.0
    phase = (t / period) % 1.0
    if state is AssistantState.EXECUTING:  # directional: always outward, quick
        return 0.5 * math.sin(math.pi * phase), 0.28 + 0.62 * phase
    return 0.4 * math.sin(math.pi * phase), 0.85 - 0.55 * phase  # thinking gathers inward


def one_shot(state: AssistantState, elapsed: float) -> tuple[float, float]:
    """(strength, unit radius) of the single outward wave on completed / error."""
    duration = ONE_SHOT_SECONDS.get(state)
    if not duration or elapsed >= duration:
        return 0.0, 0.0
    p = elapsed / duration
    if state is AssistantState.COMPLETED:
        return 0.85 * (1 - p) ** 1.4, 0.2 + 0.8 * (1 - (1 - p) ** 2)
    return 0.6 * (1 - p), 0.3 + 0.45 * p  # error: restrained, a slow soft ring