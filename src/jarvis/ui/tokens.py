"""design tokens: the single source of truth for how jarvis looks.

no qt imports here, so tokens can be used and tested anywhere. ui code must take colours,
spacing, radii, durations and fonts from this module instead of hard-coding values.
palette: deep space blue and cyan, with selective titanium gold used only as a reactor accent
(awakening, activations, technical markings). gold never appears in ordinary ui chrome.
"""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.core.state import AssistantState


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def with_alpha(value: str, alpha: float) -> str:
    """'#36D9FF', 0.25 -> 'rgba(54, 217, 255, 0.25)' (usable in qss)."""
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha must be between 0 and 1")
    r, g, b = hex_to_rgb(value)
    return f"rgba({r}, {g}, {b}, {alpha:g})"


@dataclass(frozen=True)
class Colors:
    background: str = "#030712"  # main background
    background_alt: str = "#071426"  # secondary background
    panel: str = "#0B1D33"
    panel_elevated: str = "#102A46"
    blue: str = "#087BCE"  # primary electric blue
    cyan: str = "#36D9FF"  # neon cyan
    text: str = "#F2F8FF"  # ice white
    text_muted: str = "#849BB5"
    success: str = "#42E6A4"
    error: str = "#FF5268"
    offline: str = "#5E6C7E"  # muted grey for the offline reactor
    # reactor-only metallic accents: refined titanium gold, never yellow or orange
    gold: str = "#D6B56D"  # titanium gold
    champagne: str = "#F0D69A"  # highlights on mechanical rings
    amber: str = "#8F672B"  # deep amber, the shadow side of the metal
    technical: str = "#496B86"  # muted technical markings

    @property
    def border(self) -> str:
        return with_alpha(self.cyan, 0.22)  # subtle cyan-blue border

    @property
    def border_strong(self) -> str:
        return with_alpha(self.cyan, 0.5)

    @property
    def glow(self) -> str:
        return with_alpha(self.cyan, 0.35)  # use sparingly


@dataclass(frozen=True)
class Spacing:  # 4 px grid
    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 24
    xxl: int = 32


@dataclass(frozen=True)
class Radius:  # restrained rounding
    sm: int = 3
    md: int = 6
    lg: int = 10


@dataclass(frozen=True)
class Motion:
    instant: int = 90  # milliseconds
    fast: int = 150
    normal: int = 250
    slow: int = 400
    overlay_in: int = 180
    overlay_out: int = 140
    easing: str = "OutCubic"  # name of the qt QEasingCurve used by default


@dataclass(frozen=True)
class Typography:
    display: str = "Space Grotesk"  # wordmark and headings
    body: str = "Inter"  # conversation and general text
    data: str = "IBM Plex Sans"  # labels, numbers, system readouts
    fallback: str = "Segoe UI"
    xs: int = 11  # pixel sizes
    sm: int = 12
    md: int = 14
    lg: int = 16
    xl: int = 20
    xxl: int = 28
    wordmark: int = 40


COLORS = Colors()
SPACING = Spacing()
RADIUS = Radius()
MOTION = Motion()
TYPE = Typography()

# every assistant state needs a reactor colour (a test enforces this)
REACTOR_COLOR: dict[AssistantState, str] = {
    AssistantState.OFFLINE: COLORS.offline,
    AssistantState.INITIALISING: COLORS.gold,
    AssistantState.IDLE: COLORS.cyan,
    AssistantState.THINKING: "#8FEAFF",  # lighter ice-cyan, so thinking is not mistaken for idle
    AssistantState.EXECUTING: COLORS.blue,
    AssistantState.COMPLETED: COLORS.success,
    AssistantState.ERROR: COLORS.error,
}