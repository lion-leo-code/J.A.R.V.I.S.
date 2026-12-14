"""the hardware interface: what jarvis can do to this computer without any ai.

`HardwareBackend` is the contract. `windows_hw.WindowsBackend` implements it for windows; tests use
a fake. every method either works or raises a jarvis error with a safe, lowercase message.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from jarvis.core.errors import ErrorCategory, JarvisError

RADIOS = ("wifi", "bluetooth")
MEDIA_KEYS = ("play_pause", "next", "previous", "stop")


class HardwareUnavailableError(JarvisError):
    code = "hardware.unavailable"
    category = ErrorCategory.ENVIRONMENT
    user_message = "this computer does not support that."


class AppNotFoundError(JarvisError):
    code = "hardware.app_not_found"
    category = ErrorCategory.INPUT
    user_message = "that app could not be found."


@dataclass(frozen=True)
class BatteryInfo:
    percent: int
    charging: bool
    minutes_left: int | None = None  # None when charging or unknown


class HardwareBackend(Protocol):
    def get_volume(self) -> tuple[int, bool]:
        """(level 0-100, muted)"""
        ...

    def set_volume(self, level: int) -> None: ...

    def set_muted(self, muted: bool) -> None: ...

    def get_brightness(self) -> int: ...

    def set_brightness(self, level: int) -> None: ...

    def get_radio(self, radio: str) -> bool:
        """is the radio switched on?"""
        ...

    def set_radio(self, radio: str, on: bool) -> None: ...

    def media_key(self, key: str) -> None: ...

    def battery(self) -> BatteryInfo | None:
        """None when the computer has no battery."""
        ...

    def screenshot(self, path: Path) -> None: ...

    def take_photo(self, path: Path) -> None:
        """take one picture with the default camera and save it."""
        ...

    def camera_available(self) -> bool:
        """can a camera be opened right now? (switches it on for a moment)"""
        ...

    def open_app(self, name: str) -> str:
        """start an app; returns the name it was found under."""
        ...

    def close_app(self, name: str) -> int:
        """ask matching processes to quit; returns how many were closed."""
        ...
