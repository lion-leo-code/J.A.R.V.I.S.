import pytest
from PySide6.QtWidgets import QWidget

from jarvis.system import monitor
from jarvis.system.monitor import SystemSnapshot
from jarvis.ui.components import Label
from jarvis.ui.main_window import MainWindow
from jarvis.ui.system_panel import HIGH_PERCENT, REFRESH_MS, MeterBar, SystemPanel
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme


def snap(**over):
    base = {"cpu_percent": 12.4, "ram_percent": 41.0, "ram_used_gb": 6.5, "ram_total_gb": 15.9,
            "network_up": True, "jarvis_mb": 118.6}
    base.update(over)
    return SystemSnapshot(**base)


@pytest.fixture()
def make(qapp):
    apply_theme(qapp)
    made = []

    def build(reader, **kw):
        panel = SystemPanel(reader=reader, **kw)
        panel.resize(280, 400)
        made.append(panel)
        return panel

    yield build
    for panel in made:
        panel.close()


def test_values_are_shown(make, qapp):
    panel = make(lambda: snap())
    panel.show()
    assert panel.cpu.value.text() == "12%"
    assert panel.ram.value.text() == "6.5 / 15.9 gb"
    assert panel.network.value.text() == "link up"
    assert panel.jarvis.value.text() == "119 mb"
    assert panel.cpu.bar.value == pytest.approx(12.4)


def test_battery_row_only_when_a_battery_exists(make):
    panel = make(lambda: snap())
    panel.show()
    assert not panel.battery.isVisibleTo(panel)
    panel2 = make(lambda: snap(battery_percent=87.0, battery_charging=True))
    panel2.show()
    assert panel2.battery.isVisibleTo(panel2) and panel2.battery.value.text() == "87%  charging"
    panel3 = make(lambda: snap(battery_percent=40.0, battery_charging=False))
    panel3.show()
    assert panel3.battery.value.text() == "40%  on battery"


def test_high_usage_is_flagged(make):
    panel = make(lambda: snap(cpu_percent=95.0))
    panel.show()
    assert panel.cpu.bar.level == "high" and panel.cpu.value.property("tone") == "error"
    assert panel.ram.bar.level == "ok" and panel.ram.value.property("tone") == "text"


def test_network_down_is_shown_as_an_error(make):
    panel = make(lambda: snap(network_up=False))
    panel.show()
    assert panel.network.value.text() == "link down"
    assert panel.network.value.property("tone") == "error"


def test_refreshes_only_while_visible(make):
    calls = []
    panel = make(lambda: calls.append(1) or snap(), interval_ms=5)
    assert not panel.timer.isActive()
    panel.show()
    assert panel.timer.isActive() and panel.timer.interval() == 5
    count = len(calls)
    panel.hide()
    assert not panel.timer.isActive()
    panel.show()
    assert len(calls) == count + 1  # refreshed straight away on showing again


def test_default_interval_is_light(make):
    assert make(lambda: snap()).timer.interval() == REFRESH_MS >= 2000


def test_failing_reader_shows_a_message_and_recovers(make):
    state = {"fail": True}

    def reader():
        if state["fail"]:
            raise OSError("boom")
        return snap()

    panel = make(reader)
    panel.show()
    assert panel.status.isVisibleTo(panel) and is_clean(panel.status.text())
    state["fail"] = False
    panel.refresh()
    assert not panel.status.isVisibleTo(panel) and panel.cpu.value.text() == "12%"


def test_meter_bar_clamps_values(qapp):
    bar = MeterBar()
    bar.set_value(250)
    assert bar.value == 100.0
    bar.set_value(-5)
    assert bar.value == 0.0
    bar.set_value(HIGH_PERCENT)
    assert bar.level == "high"


def test_panel_text_is_lowercase(make):
    panel = make(lambda: snap(battery_percent=50, battery_charging=True))
    panel.show()
    for label in panel.findChildren(Label):
        assert is_clean(label.text()), label.text()


def test_real_reading_is_sane():
    monitor.prime()
    s = monitor.read_snapshot()
    assert 0 <= s.cpu_percent <= 100 and 0 <= s.ram_percent <= 100
    assert s.ram_total_gb > 0 and 0 < s.ram_used_gb <= s.ram_total_gb
    assert s.jarvis_mb > 5 and isinstance(s.network_up, bool)
    assert (s.battery_percent is None) == (s.battery_charging is None)


def test_loopback_is_not_a_network():
    assert monitor._is_loopback("lo") and monitor._is_loopback("Loopback Pseudo-Interface 1")
    assert not monitor._is_loopback("Wi-Fi") and not monitor._is_loopback("eth0")


def test_main_window_hosts_the_system_panel_and_it_stops_when_hidden(qapp):
    apply_theme(qapp)
    window = MainWindow()
    window.show()
    qapp.processEvents()
    assert isinstance(window.system_panel, SystemPanel) and isinstance(window.system_panel, QWidget)
    assert window.system_panel.timer.isActive()
    window.hide()
    qapp.processEvents()
    assert not window.system_panel.timer.isActive()
    window.close()