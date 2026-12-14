"""the application icon (taskbar, title bar, tray, alt-tab) is the jarvis logo. each size is drawn by its own
hand-tuned variant (see jarvis.brand.logo), so the small ones stay recognisable."""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon, QPixmap

from jarvis.brand.assets import ICO_SIZES, ico_bytes, render_image

ICON_SIZES = ICO_SIZES
APP_ID = "jarvis.assistant"

__all__ = ["APP_ID", "ICON_SIZES", "ico_bytes", "make_app_icon", "make_pixmap", "set_taskbar_identity"]


def make_pixmap(size: int) -> QPixmap:
    return QPixmap.fromImage(render_image(size))


def make_app_icon() -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(make_pixmap(size))
    return icon


def set_taskbar_identity() -> bool:
    """tell windows jarvis is its own app, so the taskbar shows the jarvis icon and not python's.
    no effect (and no error) on other systems. returns whether the id was set."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        return False
    return True
