"""start jarvis when the user signs in to windows, through the per-user Run key (no admin rights,
no scheduled task, nothing installed system-wide). turning it off removes the one value."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "jarvis"


class Registry(Protocol):
    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> bool: ...


class WindowsRegistry:
    def get(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return str(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return None

    def set(self, name: str, value: str) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> bool:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
            return True
        except OSError:
            return False


class MemoryRegistry:
    """for tests and for systems without a registry."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self.values.get(name)

    def set(self, name: str, value: str) -> None:
        self.values[name] = value

    def delete(self, name: str) -> bool:
        return self.values.pop(name, None) is not None


def default_command() -> str:
    """how windows should start jarvis: hidden in the tray, with no console window."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    quiet = Path(sys.executable).with_name("pythonw.exe")
    interpreter = quiet if quiet.exists() else Path(sys.executable)
    return f'"{interpreter}" -m jarvis --background'


class Autostart:
    def __init__(self, registry: Registry | None = None, command: str | None = None) -> None:
        self._registry = registry or (WindowsRegistry() if sys.platform == "win32" else MemoryRegistry())
        self._command = command

    @property
    def command(self) -> str:
        return self._command or default_command()

    def enabled(self) -> bool:
        return bool(self._registry.get(VALUE_NAME))

    def set(self, enabled: bool) -> None:
        if enabled:
            self._registry.set(VALUE_NAME, self.command)
        else:
            self._registry.delete(VALUE_NAME)
