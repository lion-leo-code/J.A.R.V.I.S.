"""jarvis in the background: the tray icon, the global hotkey, and staying small while no window is
open. when every window is hidden it pauses nothing it does not have to, and gives memory back a
few seconds later (and again every few minutes), so jarvis sits at a small footprint until it is
needed. everything it touches is injected, so it can be tested without a real tray or windows."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QWidget

from jarvis.core.state import AssistantState
from jarvis.system.autostart import Autostart
from jarvis.system.hotkey import COPILOT_HOTKEY, GlobalHotkey

TRIM_DELAY_MS = 3000
TRIM_REPEAT_MS = 5 * 60 * 1000
WATCH_MS = 500  # how often to notice that every window has been hidden (cheap: two flag reads)


@dataclass
class Actions:
    show_main: Callable[[], None]
    show_overlay: Callable[[], None]
    toggle_overlay: Callable[[], None]
    quit: Callable[[], None]
    autostart_changed: Callable[[bool], None] = lambda enabled: None


class BackgroundService(QObject):
    def __init__(self, actions: Actions, tray, hotkey: GlobalHotkey, autostart: Autostart,
                 trimmer: Callable[[], float], low_memory: bool = True, parent: QObject | None = None,
                 copilot: GlobalHotkey | None = None) -> None:
        super().__init__(parent)
        self._actions = actions
        self.tray = tray
        self._hotkey = hotkey
        self._copilot = copilot
        self.copilot_ok = False
        self._autostart = autostart
        self._trimmer = trimmer
        self.low_memory = low_memory
        self._watched: list[QWidget] = []
        self._was_hidden: bool | None = None
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(WATCH_MS)
        self._watch_timer.timeout.connect(self._poll)
        self._trim_timer = QTimer(self)
        self._trim_timer.setSingleShot(True)
        self._trim_timer.timeout.connect(self._trim)
        self.trims = 0
        self.TRIM_DELAY_MS = TRIM_DELAY_MS
        self.TRIM_REPEAT_MS = TRIM_REPEAT_MS
        self.hotkey_ok = False
        if tray is not None:
            tray.toggle_requested.connect(self._toggle_main)
            tray.open_requested.connect(actions.show_main)
            tray.overlay_requested.connect(actions.show_overlay)
            tray.quit_requested.connect(actions.quit)
            tray.autostart_toggled.connect(self._on_autostart)
            tray.set_autostart(autostart.enabled())

    # -- start and stop --------------------------------------------------------------------

    def start(self, hotkey_text: str, global_hotkey: bool = True, copilot_key: bool = False) -> list[str]:
        """turns the tray and hotkey on. returns lowercase notes about anything that did not work."""
        notes = []
        if self.tray is not None:
            self.tray.show()
        if global_hotkey:
            self.hotkey_ok = self._hotkey.bind(hotkey_text, self._actions.toggle_overlay)
            if not self.hotkey_ok:
                notes.append(f"the shortcut {hotkey_text} could not be registered, probably because another program "
                             "uses it. the tray icon still opens jarvis.")
        if copilot_key:
            notes.extend(self.set_copilot(True))
        return notes

    def set_copilot(self, enabled: bool) -> list[str]:
        """let the copilot key (win+shift+f23) open jarvis. returns notes about anything that failed."""
        if self._copilot is None:
            return ["the copilot key is not available here."] if enabled else []
        self._copilot.release()
        self.copilot_ok = False
        if not enabled:
            return []
        self.copilot_ok = self._copilot.bind(COPILOT_HOTKEY, self._actions.toggle_overlay)
        if not self.copilot_ok:
            return ["windows did not let jarvis use the copilot key. another program, or windows itself, owns it."]
        return []

    def rebind_hotkey(self, hotkey_text: str, global_hotkey: bool = True) -> list[str]:
        """change the global hotkey while running. returns lowercase notes about anything that failed."""
        self._hotkey.release()
        self.hotkey_ok = False
        if not global_hotkey:
            return []
        self.hotkey_ok = self._hotkey.bind(hotkey_text, self._actions.toggle_overlay)
        if not self.hotkey_ok:
            return [f"the shortcut {hotkey_text} could not be registered (in use, or not a valid combination)."]
        return []

    def stop(self) -> None:
        self._trim_timer.stop()
        if self._copilot is not None:
            self._copilot.release()
        self._watch_timer.stop()
        self._hotkey.release()
        if self.tray is not None:
            self.tray.hide()

    # -- windows -----------------------------------------------------------------------------

    def watch(self, widget: QWidget) -> None:
        self._watched.append(widget)
        if not self._watch_timer.isActive():
            self._watch_timer.start()

    @property
    def hidden(self) -> bool:
        return not any(w.isVisible() for w in self._watched)

    def _toggle_main(self) -> None:
        if self.hidden:
            self._actions.show_main()
        else:
            for w in self._watched:
                w.hide()

    def _poll(self) -> None:
        hidden = self.hidden
        if hidden != self._was_hidden:
            self._was_hidden = hidden
            self._check()

    def _check(self) -> None:
        if not self.low_memory:
            return
        if self.hidden:
            if not self._trim_timer.isActive():
                self._trim_timer.start(self.TRIM_DELAY_MS)
        else:
            self._trim_timer.stop()

    def _trim(self) -> None:
        self._trimmer()
        self.trims += 1
        if self.hidden and self.low_memory:
            self._trim_timer.start(self.TRIM_REPEAT_MS)  # keep it small for as long as it stays hidden

    # -- small things ----------------------------------------------------------------------------

    def show_state(self, state: AssistantState) -> None:
        if self.tray is not None:
            self.tray.set_status(state.value)

    def _on_autostart(self, enabled: bool) -> None:
        try:
            self._autostart.set(enabled)
        except OSError:
            if self.tray is not None:
                self.tray.set_autostart(self._autostart.enabled())
            return
        self._actions.autostart_changed(enabled)
