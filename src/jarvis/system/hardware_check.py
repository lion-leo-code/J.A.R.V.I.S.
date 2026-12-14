"""a read-only check of every hardware capability: `python -m jarvis --hardware-check`.
it changes nothing on the computer. it is the quickest way to see what works on this machine."""

from __future__ import annotations

from collections.abc import Callable

from jarvis.core.errors import classify
from jarvis.system.hardware import HardwareBackend


def run_check(backend: HardwareBackend) -> list[tuple[str, bool, str]]:
    def volume() -> str:
        level, muted = backend.get_volume()
        return f"{level}%{' muted' if muted else ''}"

    def battery() -> str:
        info = backend.battery()
        return "no battery" if info is None else f"{info.percent}%{' charging' if info.charging else ''}"

    checks: list[tuple[str, Callable[[], str]]] = [
        ("volume", volume),
        ("brightness", lambda: f"{backend.get_brightness()}%"),
        ("wifi", lambda: "on" if backend.get_radio("wifi") else "off"),
        ("bluetooth", lambda: "on" if backend.get_radio("bluetooth") else "off"),
        ("battery", battery),
        ("camera", lambda: "found" if backend.camera_available() else "not found"),
    ]
    results = []
    for name, check in checks:
        try:
            results.append((name, True, check()))
        except Exception as exc:  # noqa: BLE001 - the point is to report, not to stop
            info = classify(exc)
            results.append((name, False, f"{info.user_message} [{info.detail}]"))
    results.append(("media keys, screenshot, photo, open and close apps", True, "not tested here (they act on your screen)"))
    return results


def format_check(results: list[tuple[str, bool, str]]) -> str:
    return "\n".join(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}" for name, ok, detail in results)
