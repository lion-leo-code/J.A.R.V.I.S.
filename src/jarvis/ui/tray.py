"""the tray icon: where jarvis waits when no window is open. left click shows or hides jarvis,
the menu has the few things that make sense there. all words are lowercase."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from jarvis.ui.icon import make_app_icon
from jarvis.ui.text import ui_text


def make_icon(size: int = 64) -> QIcon:
    """the same reactor icon as the taskbar (drawn in code, so there is no image file to lose)."""
    return make_app_icon()


class Tray(QObject):
    toggle_requested = Signal()
    open_requested = Signal()
    overlay_requested = Signal()
    quit_requested = Signal()
    autostart_toggled = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.icon = QSystemTrayIcon(make_icon(), self)
        self.menu = QMenu()
        self.open_action = QAction(ui_text("open jarvis"), self.menu)
        self.overlay_action = QAction(ui_text("compact overlay"), self.menu)
        self.autostart_action = QAction(ui_text("start with windows"), self.menu)
        self.autostart_action.setCheckable(True)
        self.quit_action = QAction(ui_text("quit jarvis"), self.menu)
        for action in (self.open_action, self.overlay_action):
            self.menu.addAction(action)
        self.menu.addSeparator()
        self.menu.addAction(self.autostart_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)
        self.icon.setContextMenu(self.menu)
        self.icon.setToolTip(ui_text("jarvis"))
        self.open_action.triggered.connect(self.open_requested)
        self.overlay_action.triggered.connect(self.overlay_requested)
        self.quit_action.triggered.connect(self.quit_requested)
        self.autostart_action.toggled.connect(self.autostart_toggled)
        self.icon.activated.connect(self._on_activated)

    @staticmethod
    def available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def set_autostart(self, enabled: bool) -> None:
        blocked = self.autostart_action.blockSignals(True)  # showing the saved state is not a change
        self.autostart_action.setChecked(enabled)
        self.autostart_action.blockSignals(blocked)

    def set_status(self, text: str) -> None:
        self.icon.setToolTip(ui_text(f"jarvis: {text}"))

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_requested.emit()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_requested.emit()
