"""the reactor inside the app: indicators, the state bridge, motion settings, the startup screen."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.app import Application
from jarvis.core import config
from jarvis.core.state import AssistantState as S
from jarvis.ui import reactor_awakening as aw
from jarvis.ui.live_reactor import LiveReactor
from jarvis.ui.main_window import HEADER_REACTOR_PX, MainWindow
from jarvis.ui.overlay import REACTOR_PX as OVERLAY_REACTOR_PX
from jarvis.ui.overlay import OverlayWindow
from jarvis.ui.reactor_frame import rest_frame
from jarvis.ui.startup_screen import MAX_REACTOR_PX, MIN_REACTOR_PX
from jarvis.ui.system_panel import REACTOR_PX as PANEL_REACTOR_PX
from jarvis.ui.text import is_clean


def wait_until(qapp, predicate, ms=4000):
    for _ in range(ms // 10):
        qapp.processEvents()
        if predicate():
            return True
        QTest.qWait(10)
    return predicate()


def build(qapp, tmp_path, monkeypatch, **settings):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    if settings:
        loaded = config.load().settings
        for path, value in settings.items():
            section, name = path.split("__")
            setattr(getattr(loaded, section), name, value)
        config.save(loaded)
    return Application(qapp, mock=True)


@pytest.fixture()
def app(qapp, tmp_path, monkeypatch):
    built = build(qapp, tmp_path, monkeypatch)
    yield built
    built.shutdown()
    built.window.close()


# -- indicators --------------------------------------------------------------------------


def test_window_has_a_header_reactor_and_a_panel_reactor(qapp):
    window = MainWindow()
    assert isinstance(window.header_reactor, LiveReactor)
    assert window.header_reactor.width() == HEADER_REACTOR_PX == window.header_reactor.height()
    assert window.header_reactor.level == "small"
    assert isinstance(window.system_panel.reactor, LiveReactor)
    assert window.system_panel.reactor.width() == PANEL_REACTOR_PX
    assert window.system_panel.reactor.level == "medium"


def test_overlay_has_a_small_reactor(qapp):
    overlay = OverlayWindow()
    assert overlay.reactor.width() == OVERLAY_REACTOR_PX
    assert overlay.reactor.level == "small"


def test_every_indicator_follows_the_state(qapp):
    window, overlay = MainWindow(), OverlayWindow()
    for state in S:
        window.show_state(state)
        overlay.show_state(state)
        assert window.header_reactor.animator.state is state
        assert window.system_panel.reactor.animator.state is state
        assert overlay.reactor.animator.state is state


def test_indicators_look_alike_across_windows(qapp):
    window, overlay = MainWindow(), OverlayWindow()
    window.show_state(S.THINKING)
    overlay.show_state(S.THINKING)
    for reactor in (window.header_reactor, overlay.reactor):
        reactor.animator.advance(0.25)
        reactor.animator.advance(0.25)
    assert window.header_reactor.frame.tint == overlay.reactor.frame.tint == rest_frame(S.THINKING).tint


def test_the_reactor_in_the_window_follows_the_real_state_system(app, qapp):
    for target in (S.THINKING, S.COMPLETED, S.IDLE):
        app.state.set(target)
        assert wait_until(qapp, lambda t=target: app.window.header_reactor.animator.state is t)
        assert app.window.system_panel.reactor.animator.state is target
        assert app.overlay.reactor.animator.state is target


def test_ui_text_stays_lowercase(app):
    assert is_clean(app.window.startup.hint.text() if app.window.startup else "esc to skip")
    assert is_clean(app.window.header_reactor.accessibleName())


# -- motion settings ---------------------------------------------------------------------------


def test_reactors_animate_by_default(app):
    assert app.reactor_motion
    assert app.window.header_reactor.animator.enabled and app.overlay.reactor.animator.enabled


def test_reduce_motion_freezes_every_reactor(qapp, tmp_path, monkeypatch):
    built = build(qapp, tmp_path, monkeypatch, appearance__reduce_motion=True)
    try:
        assert not built.reactor_motion
        for reactor in (built.window.header_reactor, built.window.system_panel.reactor, built.overlay.reactor):
            assert not reactor.animator.enabled
        built.window.show()
        assert not built.window.header_reactor.animator.running
    finally:
        built.shutdown()
        built.window.close()


def test_decorative_animation_off_also_freezes(qapp, tmp_path, monkeypatch):
    built = build(qapp, tmp_path, monkeypatch, appearance__decorative_animation=False)
    try:
        assert not built.reactor_motion and not built.window.header_reactor.animator.enabled
    finally:
        built.shutdown()
        built.window.close()


def test_a_hidden_window_costs_no_animation(app, qapp):
    assert not app.window.header_reactor.animator.running  # not shown yet
    app.window.show()
    qapp.processEvents()  # delivers the idle state
    assert app.window.header_reactor.animator.running
    app.window.hide()
    assert not app.window.header_reactor.animator.running


# -- the startup screen ----------------------------------------------------------------------------


def test_a_real_launch_plays_the_awakening(app, qapp):
    app.show(startup=True)
    screen = app.window.startup
    assert screen is not None and screen.isVisible()
    assert screen.reactor.animator.awakening
    assert screen.geometry() == app.window.rect()
    assert MIN_REACTOR_PX <= screen.reactor.width() <= MAX_REACTOR_PX


def test_plain_show_does_not_play_it(app):
    app.show()
    assert app.window.startup is None


def test_opening_the_overlay_never_plays_it(app):
    app.show(overlay=True, startup=True)
    assert app.window.startup is None and app.overlay_active


def test_showing_the_window_again_later_does_not_replay_it(app, qapp):
    app.show(startup=True)
    app.window.startup.skip()
    assert wait_until(qapp, lambda: app.window.startup is None)
    app.show_overlay()
    app.dismiss_overlay()
    assert app.window.startup is None


@pytest.mark.parametrize(
    "setting", ["startup__play_awakening", "appearance__reduce_motion", "appearance__decorative_animation"]
)
def test_settings_that_forbid_it(qapp, tmp_path, monkeypatch, setting):
    value = setting == "appearance__reduce_motion"
    built = build(qapp, tmp_path, monkeypatch, **{setting: value})
    try:
        assert not built.should_play_awakening()
        built.show(startup=True)
        assert built.window.startup is None
    finally:
        built.shutdown()
        built.window.close()


def test_it_can_be_skipped_with_escape_space_and_enter(app, qapp):
    for key in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return):
        app.window.hide()
        app.show(startup=True)
        screen = app.window.startup
        assert screen is not None
        QTest.keyClick(screen, key)
        assert not screen.reactor.animator.awakening
        assert wait_until(qapp, lambda: app.window.startup is None)


def test_a_click_skips_it(app, qapp):
    app.show(startup=True)
    screen = app.window.startup
    QTest.mouseClick(screen, Qt.MouseButton.LeftButton)
    assert wait_until(qapp, lambda: app.window.startup is None)


def test_other_keys_do_not_skip_it(app):
    app.show(startup=True)
    screen = app.window.startup
    QTest.keyClick(screen, Qt.Key.Key_A)
    assert screen.reactor.animator.awakening


def test_it_follows_the_window_when_resized(app, qapp):
    app.show(startup=True)
    app.window.resize(1100, 700)
    qapp.processEvents()
    assert app.window.startup.geometry() == app.window.rect()


def test_it_plays_to_the_end_and_reveals_the_ui(app, qapp):
    app.show(startup=True)
    screen = app.window.startup
    clock_steps = round((aw.DURATION + 0.2) / (1 / 30))
    for _ in range(clock_steps):
        screen.reactor.animator.advance(1 / 30)
    assert not screen.reactor.animator.awakening
    assert wait_until(qapp, lambda: app.window.startup is None, ms=6000)
    assert app.window.isVisible()


def test_a_state_change_during_the_awakening_reaches_the_screen(app, qapp):
    app.show(startup=True)
    app.state.set(S.THINKING)
    screen = app.window.startup
    assert wait_until(qapp, lambda: screen.reactor.animator.state is S.THINKING)
    assert screen.reactor.animator.awakening


def test_the_overlay_hotkey_still_works_after_startup(app, qapp):
    app.show(startup=True)
    app.window.startup.skip()
    assert wait_until(qapp, lambda: app.window.startup is None)
    app.show_overlay()
    assert app.overlay_active


def test_starting_twice_is_ignored(app):
    app.show(startup=True)
    first = app.window.startup
    assert app.window.play_startup() is False and app.window.startup is first
