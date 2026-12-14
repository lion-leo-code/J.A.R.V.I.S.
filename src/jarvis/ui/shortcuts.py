"""small helper for in-app keyboard shortcuts configured as text such as "ctrl+space".

these work while a jarvis window has focus. the system-wide hotkey (works from any app)
arrives in phase 8.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget


def bind_shortcut(widget: QWidget, text: str, callback: Callable[[], None]) -> QShortcut | None:
    """returns None when the text is not a usable key combination."""
    sequence = QKeySequence(text)
    if sequence.isEmpty():
        return None
    shortcut = QShortcut(sequence, widget)
    shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
    shortcut.activated.connect(callback)
    return shortcut