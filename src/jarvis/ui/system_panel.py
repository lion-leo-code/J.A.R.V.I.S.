"""the right-hand system panel: cpu, memory, network, battery and jarvis's own weight.

readings come from a reader function (default: jarvis.system.monitor.read_snapshot) so tests
can feed it fixed numbers. it refreshes every couple of seconds, but only while visible: a
hidden or minimised window costs nothing.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from jarvis.core.logging_setup import get_logger
from jarvis.core.state import AssistantState
from jarvis.system import monitor
from jarvis.system.monitor import SystemSnapshot
from jarvis.ui.components import Label, Panel, Separator
from jarvis.ui.live_reactor import LiveReactor
from jarvis.ui.painting import qcolor
from jarvis.ui.tokens import COLORS, RADIUS, SPACING

REFRESH_MS = 2000
HIGH_PERCENT = 90.0
REACTOR_PX = 160
log = get_logger("ui.system_panel")



class MeterBar(QWidget):
    """a thin horizontal bar showing 0 to 100 percent."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = 0.0
        self.setFixedHeight(6)

    @property
    def value(self) -> float:
        return self._value

    @property
    def level(self) -> str:
        return "high" if self._value >= HIGH_PERCENT else "ok"

    def set_value(self, value: float) -> None:
        self._value = max(0.0, min(100.0, float(value)))
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        radius = min(RADIUS.sm, rect.height() / 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(COLORS.cyan, 0.12))
        painter.drawRoundedRect(rect, radius, radius)
        if self._value > 0:
            fill = QRectF(rect.x(), rect.y(), max(rect.height(), rect.width() * self._value / 100), rect.height())
            painter.setBrush(qcolor(COLORS.error if self.level == "high" else COLORS.cyan))
            painter.drawRoundedRect(fill, radius, radius)
        painter.end()


class _MeterRow(QWidget):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = Label(name, role="data", tone="muted")
        self.value = Label("--", role="data")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.bar = MeterBar()
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.name)
        top.addStretch(1)
        top.addWidget(self.value)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING.xs)
        layout.addLayout(top)
        layout.addWidget(self.bar)

    def show_reading(self, percent: float, text: str) -> None:
        self.bar.set_value(percent)
        self.value.setText(text)
        tone = "error" if self.bar.level == "high" else "text"
        self.value.setProperty("tone", tone)
        style = self.value.style()
        style.unpolish(self.value)
        style.polish(self.value)


def _short(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


class _FactRow(QWidget):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = Label(name, role="data", tone="muted")
        self.value = Label("--", role="data")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.name)
        layout.addStretch(1)
        layout.addWidget(self.value)

    def show_fact(self, text: str, tone: str = "text") -> None:
        self.value.setText(text)
        self.value.setProperty("tone", tone)
        style = self.value.style()
        style.unpolish(self.value)
        style.polish(self.value)


class SystemPanel(Panel):
    def __init__(
        self,
        reader: Callable[[], SystemSnapshot] = monitor.read_snapshot,
        interval_ms: int = REFRESH_MS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("panel", parent)
        self._reader = reader
        self._failed = False
        self.last: SystemSnapshot | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING.lg, SPACING.lg, SPACING.lg, SPACING.lg)
        layout.setSpacing(SPACING.md)
        layout.addWidget(Label("system", role="data", tone="accent"))
        layout.addWidget(Separator())
        self.reactor = LiveReactor(AssistantState.OFFLINE)
        self.reactor.setFixedSize(REACTOR_PX, REACTOR_PX)
        layout.addWidget(self.reactor, 0, Qt.AlignmentFlag.AlignHCenter)

        self.cpu = _MeterRow("cpu")
        self.ram = _MeterRow("memory")
        self.model = _FactRow("model")
        self.context = _FactRow("context")
        self.speed = _FactRow("speed")
        self.network = _FactRow("network")
        self.battery = _FactRow("battery")
        self.jarvis = _FactRow("jarvis uses")
        self.status = Label("", role="data", tone="error")
        self.status.hide()
        for widget in (self.cpu, self.ram, self.model, self.context, self.speed, self.network, self.battery, self.jarvis, self.status):
            layout.addWidget(widget)
        self.battery.hide()
        self.context.show_fact("--", "muted")
        self.speed.show_fact("--", "muted")
        layout.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self.refresh)

    # -- refreshing ------------------------------------------------------------

    def refresh(self) -> None:
        try:
            snap = self._reader()
        except Exception as exc:  # noqa: BLE001 - a failed reading must never take the window down
            if not self._failed:
                log.warning("system reading failed: %s", exc.__class__.__name__)
            self._failed = True
            self.status.setText("readings unavailable")
            self.status.show()
            return
        self._failed = False
        self.status.hide()
        self.last = snap
        self.cpu.show_reading(snap.cpu_percent, f"{snap.cpu_percent:.0f}%")
        self.ram.show_reading(
            snap.ram_percent, f"{snap.ram_used_gb:.1f} / {snap.ram_total_gb:.1f} gb"
        )
        self.network.show_fact("link up" if snap.network_up else "link down",
                               "success" if snap.network_up else "error")
        self.jarvis.show_fact(f"{snap.jarvis_mb:.0f} mb")
        if snap.battery_percent is None:
            self.battery.hide()
        else:
            state = "charging" if snap.battery_charging else "on battery"
            self.battery.show_fact(f"{snap.battery_percent:.0f}%  {state}")
            self.battery.show()

    def show_model(self, text: str, tone: str = "muted") -> None:
        """the ai model and whether it can be reached. the name keeps its case."""
        self.model.value.set_verbatim(text)
        self._tone(self.model, tone)

    def show_usage(self, used: int, budget: int, tokens_per_second: float = 0.0) -> None:
        """how much of the model's memory the chat is using, and the last reply's speed."""
        if used <= 0:
            self.context.show_fact("--", "muted")
        else:
            share = used / max(1, budget)
            tone = "error" if share >= 0.95 else "accent" if share >= 0.75 else "text"
            self.context.show_fact(f"{_short(used)} / {_short(budget)}", tone)
        if tokens_per_second > 0:
            self.speed.show_fact(f"{tokens_per_second:.1f} tok/s")
        elif used <= 0:
            self.speed.show_fact("--", "muted")

    @staticmethod
    def _tone(row: _FactRow, tone: str) -> None:
        row.value.setProperty("tone", tone)
        style = row.value.style()
        style.unpolish(row.value)
        style.polish(row.value)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def hideEvent(self, event) -> None:
        self.timer.stop()
        super().hideEvent(event)
