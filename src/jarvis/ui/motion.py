"""small, optional transitions. every caller decides whether motion is allowed (the
reduce-motion setting); this module only knows how to do it cleanly.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from jarvis.ui.tokens import MOTION

_ATTR = "_fade_animation"


def is_fading(widget: QWidget) -> bool:
    return getattr(widget, _ATTR, None) is not None


def cancel_fade(widget: QWidget) -> None:
    """stop a running fade and leave the widget fully visible with no effect attached."""
    animation = getattr(widget, _ATTR, None)
    if animation is None:
        return
    setattr(widget, _ATTR, None)
    animation.stop()
    animation.deleteLater()
    widget.setGraphicsEffect(None)


def fade_in(widget: QWidget, duration_ms: int = MOTION.fast) -> QPropertyAnimation:
    """fade a widget from transparent to opaque. the temporary effect removes itself."""
    cancel_fade(widget)
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration_ms)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def done() -> None:
        if getattr(widget, _ATTR, None) is animation:
            setattr(widget, _ATTR, None)
            widget.setGraphicsEffect(None)
        animation.deleteLater()

    animation.finished.connect(done)
    setattr(widget, _ATTR, animation)
    animation.start()
    return animation


def fade_out(widget: QWidget, duration_ms: int = MOTION.normal,
             on_done: Callable[[], None] | None = None) -> QPropertyAnimation:
    """fade a widget from opaque to transparent, then call `on_done` (the widget is left at
    zero opacity; the caller hides or deletes it)."""
    cancel_fade(widget)
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(1.0)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration_ms)
    animation.setStartValue(1.0)
    animation.setEndValue(0.0)
    animation.setEasingCurve(QEasingCurve.Type.InOutQuad)

    def done() -> None:
        if on_done is not None:
            on_done()

    animation.finished.connect(done)
    setattr(widget, _ATTR, animation)
    animation.start()
    return animation
