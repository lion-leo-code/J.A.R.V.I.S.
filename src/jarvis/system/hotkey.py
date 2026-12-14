"""a global hotkey: works while jarvis is hidden in the tray and another program has focus.
windows keeps the shortcut registered for jarvis (RegisterHotKey), so no keyboard hook or
keystroke logging is involved; jarvis is only told that the one chosen combination was pressed."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Protocol

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
COPILOT_HOTKEY = "win+shift+f23"  # what the copilot key sends on windows 11 keyboards
MODIFIERS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT, "win": MOD_WIN,
             "meta": MOD_WIN, "super": MOD_WIN}
NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
              "backspace": 0x08, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21,
              "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28}


def parse_hotkey(text: str) -> tuple[int, int]:
    """'ctrl+space' -> (modifier flags, virtual key code). raises ValueError for anything unusable."""
    parts = [p.strip().lower() for p in text.split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError("a hotkey needs a modifier and a key, like ctrl+space")
    *mods, key = parts
    flags = 0
    for mod in mods:
        if mod not in MODIFIERS:
            raise ValueError(f"unknown modifier: {mod}")
        flags |= MODIFIERS[mod]
    if key in NAMED_KEYS:
        return flags, NAMED_KEYS[key]
    if len(key) == 1 and key.isalnum() and key.isascii():
        return flags, ord(key.upper())
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return flags, 0x6F + int(key[1:])
    raise ValueError(f"unknown key: {key}")


class HotkeyBackend(Protocol):
    def register(self, modifiers: int, key: int, callback: Callable[[], None]) -> bool: ...

    def unregister(self) -> None: ...


class WindowsHotkey:
    """registers with windows and listens for the message through qt's native event filter."""

    HOTKEY_ID = 0x4A56
    COPILOT_ID = 0x4A57

    def __init__(self, qt_app, hotkey_id: int = HOTKEY_ID) -> None:
        from PySide6.QtCore import QAbstractNativeEventFilter

        outer = self

        class Filter(QAbstractNativeEventFilter):
            def nativeEventFilter(self, event_type, message):
                if outer._callback is not None and bytes(event_type) == b"windows_generic_MSG":
                    from ctypes import wintypes

                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == WM_HOTKEY and msg.wParam == outer._id:
                        outer._callback()
                        return True, 0
                return False, 0

        self._id = hotkey_id
        self._app = qt_app
        self._filter = Filter()
        self._callback: Callable[[], None] | None = None
        self._registered = False

    def register(self, modifiers: int, key: int, callback: Callable[[], None]) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes

        self.unregister()
        if not ctypes.windll.user32.RegisterHotKey(None, self._id, modifiers | MOD_NOREPEAT, key):
            return False  # another program already owns this combination
        self._callback = callback
        self._app.installNativeEventFilter(self._filter)
        self._registered = True
        return True

    def unregister(self) -> None:
        if not self._registered:
            return
        import ctypes

        ctypes.windll.user32.UnregisterHotKey(None, self._id)
        self._app.removeNativeEventFilter(self._filter)
        self._callback, self._registered = None, False


class GlobalHotkey:
    def __init__(self, backend: HotkeyBackend) -> None:
        self._backend = backend
        self.text = ""

    def bind(self, text: str, callback: Callable[[], None]) -> bool:
        """False when the text is unusable or windows refuses it (another program has it)."""
        try:
            modifiers, key = parse_hotkey(text)
        except ValueError:
            return False
        if not self._backend.register(modifiers, key, callback):
            return False
        self.text = text
        return True

    def release(self) -> None:
        self._backend.unregister()
        self.text = ""
