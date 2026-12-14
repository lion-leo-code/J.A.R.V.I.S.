"""small helpers shared by custom-painted widgets."""

from __future__ import annotations

from PySide6.QtGui import QColor

from jarvis.ui.tokens import hex_to_rgb


def qcolor(value: str, alpha: float = 1.0) -> QColor:
    """a token colour such as '#36D9FF' as a QColor with the given opacity (0..1)."""
    r, g, b = hex_to_rgb(value)
    color = QColor(r, g, b)
    color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def mix(a: str, b: str, amount: float) -> str:
    """blend two hex colours: 0 gives `a`, 1 gives `b`."""
    t = max(0.0, min(1.0, amount))
    ra, ga, ba = hex_to_rgb(a)
    rb, gb, bb = hex_to_rgb(b)
    r, g, b = (round(x + (y - x) * t) for x, y in zip((ra, ga, ba), (rb, gb, bb), strict=True))
    return f"#{r:02X}{g:02X}{b:02X}"
