import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from jarvis.app import Application, run
from jarvis.core.state import AssistantState
from jarvis.ui.main_window import MainWindow
from jarvis.ui.text import is_clean
from jarvis.ui.theme import apply_theme
from jarvis.ui.tokens import COLORS, hex_to_rgb

SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture()
def window(qapp):
    apply_theme(qapp)
    built = MainWindow()
    built.show()
    qapp.processEvents()
    yield built
    built.close()


def test_window_has_the_three_regions_in_order(window):
    x = [p.mapTo(window, p.rect().topLeft()).x() for p in
         (window.nav_panel, window.centre_panel, window.system_panel)]
    assert x == sorted(x) and len(set(x)) == 3
    assert window.centre_panel.width() > window.nav_panel.width()


def test_title_and_visible_text_are_lowercase(window):
    assert is_clean(window.windowTitle())
    assert is_clean(window.title_label.text())
    assert is_clean(window.state_label.text())


def test_background_is_deep_space_not_a_flat_fill(window):
    image = window.grab().toImage()
    top = image.pixelColor(2, 2)
    bottom = image.pixelColor(2, image.height() - 3)
    assert top != bottom  # gradient
    for pixel in (top, bottom):
        assert max(pixel.red(), pixel.green(), pixel.blue()) < 40  # dark everywhere
    assert (bottom.red(), bottom.green(), bottom.blue()) == hex_to_rgb(COLORS.background)


@pytest.mark.parametrize("state", list(AssistantState))
def test_header_shows_every_state_in_lowercase(window, state):
    window.show_state(state)
    assert window.state_label.text() == state.value
    assert is_clean(window.state_label.text())


def test_error_state_uses_the_error_tone(window):
    window.show_state(AssistantState.ERROR)
    assert window.state_label.property("tone") == "error"
    window.show_state(AssistantState.IDLE)
    assert window.state_label.property("tone") == "accent"


def test_minimum_size_is_enforced(window):
    window.resize(100, 100)
    assert window.width() >= 960 and window.height() >= 600


def test_application_starts_logs_and_stops_cleanly(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    app = Application(qapp, use_ai=False)
    try:
        app.show()
        qapp.processEvents()
        qapp.processEvents()
        assert app.state.state is AssistantState.IDLE
        assert app.window.state_label.text() == "idle"
    finally:
        app.shutdown()
        app.window.close()
    assert app.state.state is AssistantState.OFFLINE
    lines = (tmp_path / "logs" / "jarvis.log").read_text(encoding="utf-8").splitlines()
    messages = [json.loads(line)["msg"] for line in lines]
    assert any("started" in m for m in messages)
    assert any("stopped" in m for m in messages)
    assert not any(json.loads(line).get("level") in ("ERROR", "CRITICAL") for line in lines)


def test_run_selftest_returns_zero(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    assert run(["--selftest"]) == 0


def test_selftest_works_headless_in_a_fresh_process(tmp_path):
    env = {**os.environ, "PYTHONPATH": SRC, "JARVIS_HOME": str(tmp_path),
           "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run([sys.executable, "-m", "jarvis", "--selftest"],
                            capture_output=True, text=True, timeout=60, env=env, check=False)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "logs" / "jarvis.log").exists()
