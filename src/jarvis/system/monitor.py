"""a cheap snapshot of how busy this computer is, and how heavy jarvis itself is.

nothing here touches the network: "network" only means that a real network adapter reports
its link as up, which is not proof that the internet works.
"""

from __future__ import annotations

from dataclasses import dataclass

import psutil

_GB = 1024**3
_MB = 1024**2


@dataclass(frozen=True)
class SystemSnapshot:
    cpu_percent: float
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    network_up: bool
    jarvis_mb: float
    battery_percent: float | None = None
    battery_charging: bool | None = None


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def _is_loopback(name: str) -> bool:
    lowered = name.lower()
    return lowered == "lo" or "loopback" in lowered


def network_link_up() -> bool:
    try:
        stats = psutil.net_if_stats()
    except OSError:
        return False
    return any(s.isup and not _is_loopback(name) for name, s in stats.items())


def prime() -> None:
    """psutil reports 0 on the first cpu reading; call once at start-up to discard it."""
    psutil.cpu_percent(interval=None)


_PROCESS = psutil.Process()


def read_snapshot() -> SystemSnapshot:
    memory = psutil.virtual_memory()
    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError):
        battery = None
    return SystemSnapshot(
        cpu_percent=_clamp(psutil.cpu_percent(interval=None)),
        ram_percent=_clamp(memory.percent),
        ram_used_gb=memory.used / _GB,
        ram_total_gb=memory.total / _GB,
        network_up=network_link_up(),
        jarvis_mb=_PROCESS.memory_info().rss / _MB,
        battery_percent=_clamp(battery.percent) if battery is not None else None,
        battery_charging=bool(battery.power_plugged) if battery is not None else None,
    )