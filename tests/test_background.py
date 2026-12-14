# ruff: noqa: F811
"""the tray, the global hotkey, one-instance, start with windows, and staying small in the background."""

import pytest
from PySide6.QtWidgets import QSystemTrayIcon

from jarvis.services.background import Actions, BackgroundService
from jarvis.system import memory
from jarvis.system.autostart import VALUE_NAME, Autostart, MemoryRegistry, default_command
from jarvis.system.hotkey import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    GlobalHotkey,
    parse_hotkey,
)
from jarvis.system.single_instance import SingleInstance
from jarvis.ui.text import is_clean
from jarvis.ui.tray import Tray, make_icon
from test_chat_app import make_app, send, texts  # noqa: F401
from test_chat_service import FakeProvider, wait

# -- hotkey ------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("ctrl+space", (MOD_CONTROL, 0x20)),
    ("Ctrl+Alt+J", (MOD_CONTROL | MOD_ALT, ord("J"))),
    ("win+shift+f23", (MOD_WIN | MOD_SHIFT, 0x6F + 23)),
    ("alt+1", (MOD_ALT, ord("1"))),
    ("ctrl+enter", (MOD_CONTROL, 0x0D)),
])
def test_hotkeys_parse(text, expected):
    assert parse_hotkey(text) == expected


@pytest.mark.parametrize("text", ["space", "ctrl+", "ctrl+nonsense", "hyper+a", "ctrl+f99", "", "ctrl+é"])
def test_unusable_hotkeys_are_refused(text):
    with pytest.raises(ValueError):
        parse_hotkey(text)


class FakeHotkey:
    def __init__(self, ok=True):
        self.ok, self.registered, self.callback, self.released = ok, None, None, False

    def register(self, modifiers, key, callback):
        if self.ok:
            self.registered, self.callback = (modifiers, key), callback
        return self.ok

    def unregister(self):
        self.released = True


def test_global_hotkey_binds_calls_back_and_releases():
    backend, calls = FakeHotkey(), []
    hotkey = GlobalHotkey(backend)
    assert hotkey.bind("ctrl+space", lambda: calls.append(1)) and backend.registered == (MOD_CONTROL, 0x20)
    backend.callback()
    assert calls == [1]
    hotkey.release()
    assert backend.released and hotkey.text == ""


def test_global_hotkey_reports_a_taken_or_bad_combination():
    assert not GlobalHotkey(FakeHotkey(ok=False)).bind("ctrl+space", lambda: None)
    assert not GlobalHotkey(FakeHotkey()).bind("nonsense", lambda: None)


# -- start with windows -------------------------------------------------------------------------


def test_autostart_writes_and_removes_one_value():
    registry = MemoryRegistry()
    auto = Autostart(registry, command='"C:/py/pythonw.exe" -m jarvis --background')
    assert not auto.enabled()
    auto.set(True)
    assert auto.enabled() and registry.values == {VALUE_NAME: '"C:/py/pythonw.exe" -m jarvis --background'}
    auto.set(False)
    assert not auto.enabled() and registry.values == {}
    auto.set(False)  # turning off twice is harmless


def test_the_start_command_is_quoted_and_runs_hidden():
    command = default_command()
    assert command.startswith('"') and command.endswith("--background") and "jarvis" in command


# -- one instance ----------------------------------------------------------------------------------


def test_a_second_launch_asks_the_first_to_show_itself(qapp):
    shown = []
    first = SingleInstance(lambda: shown.append(1), name="jarvis-test-single-1")
    second = SingleInstance(lambda: shown.append(2), name="jarvis-test-single-1")
    try:
        assert first.claim()
        assert not second.claim()
        assert wait(qapp, lambda: shown == [1])
    finally:
        first.release()


def test_a_stale_name_does_not_block_the_next_launch(qapp):
    one = SingleInstance(lambda: None, name="jarvis-test-single-2")
    assert one.claim()
    one.release()
    two = SingleInstance(lambda: None, name="jarvis-test-single-2")
    try:
        assert two.claim()
    finally:
        two.release()


# -- memory ------------------------------------------------------------------------------------------


def test_trim_reports_the_memory_in_use():
    assert memory.rss_mb() > 10
    after = memory.trim()  # on windows the working set can drop to a few mb: that is the point
    assert isinstance(after, float) and after > 0


# -- the tray ----------------------------------------------------------------------------------------


def test_the_tray_icon_menu_and_signals(qapp):
    tray, log = Tray(), []
    assert not make_icon().isNull()
    tray.toggle_requested.connect(lambda: log.append("toggle"))
    tray.open_requested.connect(lambda: log.append("open"))
    tray.overlay_requested.connect(lambda: log.append("overlay"))
    tray.quit_requested.connect(lambda: log.append("quit"))
    tray.autostart_toggled.connect(lambda on: log.append(("auto", on)))
    tray.open_action.trigger()
    tray.overlay_action.trigger()
    tray.quit_action.trigger()
    tray.autostart_action.trigger()
    tray._on_activated(QSystemTrayIcon.ActivationReason.Trigger)
    tray._on_activated(QSystemTrayIcon.ActivationReason.DoubleClick)
    assert log == ["open", "overlay", "quit", ("auto", True), "toggle", "open"]
    tray.set_autostart(False)  # showing the saved state is not a change
    assert log[-1] == "open" and not tray.autostart_action.isChecked()
    tray.set_status("thinking")
    assert is_clean(tray.icon.toolTip()) and "thinking" in tray.icon.toolTip()
    assert all(is_clean(a.text()) for a in tray.menu.actions() if not a.isSeparator())


# -- the background service ------------------------------------------------------------------------------


def make_service(qapp, widgets, low_memory=True, hotkey=None, delay=30):
    calls = {"main": 0, "overlay": 0, "toggle": 0, "quit": 0, "auto": []}
    actions = Actions(lambda: calls.__setitem__("main", calls["main"] + 1),
                      lambda: calls.__setitem__("overlay", calls["overlay"] + 1),
                      lambda: calls.__setitem__("toggle", calls["toggle"] + 1),
                      lambda: calls.__setitem__("quit", calls["quit"] + 1), calls["auto"].append)
    trims = []
    registry = MemoryRegistry()
    service = BackgroundService(actions, Tray(), GlobalHotkey(hotkey or FakeHotkey()), Autostart(registry, "cmd"),
                                lambda: trims.append(1) or 50.0, low_memory)
    service._watch_timer.setInterval(20)
    service.TRIM_DELAY_MS = delay
    service.TRIM_REPEAT_MS = delay
    for w in widgets:
        service.watch(w)
    return service, calls, trims, registry


def test_memory_is_given_back_when_every_window_is_hidden_and_again_while_it_stays_hidden(qapp):
    from PySide6.QtWidgets import QWidget
    window = QWidget()
    window.show()
    service, _, trims, _ = make_service(qapp, [window])
    assert service.start("ctrl+space") == [] and trims == []
    window.hide()
    assert wait(qapp, lambda: len(trims) >= 1)
    assert wait(qapp, lambda: len(trims) >= 2)  # keeps trimming while hidden
    window.show()
    assert wait(qapp, lambda: not service._trim_timer.isActive())
    count = len(trims)
    qapp.processEvents()
    wait(qapp, lambda: False, 150)
    assert len(trims) == count  # nothing while a window is open
    service.stop()


def test_nothing_is_trimmed_when_low_memory_mode_is_off(qapp):
    from PySide6.QtWidgets import QWidget
    window = QWidget()
    window.show()
    _service, _, trims, _ = make_service(qapp, [window], low_memory=False)
    window.hide()
    wait(qapp, lambda: False, 200)
    assert trims == []


def test_the_service_reports_a_hotkey_it_could_not_get(qapp):
    service, _, _, _ = make_service(qapp, [], hotkey=FakeHotkey(ok=False))
    notes = service.start("ctrl+space")
    assert len(notes) == 1 and is_clean(notes[0].replace("ctrl+space", "")) and "tray" in notes[0]
    assert not service.hotkey_ok


def test_the_hotkey_and_tray_call_the_right_actions(qapp):
    from PySide6.QtWidgets import QWidget
    window = QWidget()
    hotkey = FakeHotkey()
    service, calls, _, registry = make_service(qapp, [window], hotkey=hotkey)
    service.start("ctrl+space")
    hotkey.callback()
    assert calls["toggle"] == 1
    service.tray.toggle_requested.emit()  # hidden: shows
    assert calls["main"] == 1
    window.show()
    service.tray.toggle_requested.emit()  # visible: hides
    assert not window.isVisible()
    service.tray.autostart_action.trigger()
    assert registry.values == {VALUE_NAME: "cmd"} and calls["auto"] == [True]
    service.tray.quit_action.trigger()
    assert calls["quit"] == 1
    service.stop()
    assert hotkey.released


# -- in the application ------------------------------------------------------------------------------------


@pytest.fixture()
def bg_app(qapp, make_app):
    app = make_app(FakeProvider())
    hotkey, registry = FakeHotkey(), MemoryRegistry()
    trims = []
    tray = Tray()
    notes = app.enable_background(tray=tray, hotkey_backend=hotkey, autostart=Autostart(registry, "cmd"),
                                  trimmer=lambda: trims.append(1) or 40.0)
    app.window.show()
    qapp.processEvents()
    return app, hotkey, registry, trims, notes


def test_the_close_button_hides_to_the_tray_and_the_tray_brings_it_back(qapp, bg_app):
    app, *_ = bg_app
    app.window.close()
    assert not app.window.isVisible() and app.window.close_to_tray
    app.background.tray.open_requested.emit()
    assert app.window.isVisible()


def test_without_a_tray_the_close_button_really_closes(qapp, make_app):
    app = make_app(FakeProvider())
    app.enable_background(tray=None, hotkey_backend=FakeHotkey(), autostart=Autostart(MemoryRegistry(), "c"),
                          trimmer=lambda: 1.0)
    assert not app.window.close_to_tray  # nothing could bring the window back


def test_the_global_hotkey_opens_and_closes_the_overlay_from_anywhere(qapp, bg_app):
    app, hotkey, *_ = bg_app
    app.window.hide()
    hotkey.callback()
    assert app.overlay.isVisible() and app.overlay_active
    hotkey.callback()
    assert not app.overlay.isVisible() and not app.window.isVisible()  # back to the tray, not the main window


def test_escape_in_the_overlay_goes_to_the_tray_and_expand_goes_to_the_window(qapp, bg_app):
    app, *_ = bg_app
    app.show_overlay()
    app.overlay.dismissed.emit()
    assert not app.overlay.isVisible() and not app.window.isVisible()
    app.show_overlay()
    app.overlay.expand_requested.emit()
    assert app.window.isVisible() and not app.overlay.isVisible()
    assert app.window.chat.parentWidget() is not None  # the one conversation came back with it


def test_show_main_works_from_the_overlay_and_from_hidden(qapp, bg_app):
    app, *_ = bg_app
    app.show_overlay()
    app.show_main()
    assert app.window.isVisible() and not app.overlay_active
    app.hide_to_tray()
    app.show_main()
    assert app.window.isVisible()


def test_starting_in_the_background_stays_hidden_only_with_a_tray(qapp, make_app, bg_app):
    app, *_ = bg_app
    app.window.hide()
    app.show(background=True)
    assert not app.window.isVisible()


def test_starting_in_the_background_without_a_tray_still_shows_the_window(qapp, make_app):
    app = make_app(FakeProvider())
    app.enable_background(tray=None, hotkey_backend=FakeHotkey(), autostart=Autostart(MemoryRegistry(), "c"),
                          trimmer=lambda: 1.0)
    app.window.hide()
    app.show(background=True)
    assert app.window.isVisible()


def test_quit_lets_the_window_close_for_real(qapp, bg_app):
    app, *_ = bg_app
    app.quit()
    assert not app.window.close_to_tray


def test_a_taken_hotkey_is_explained_in_the_chat(qapp, make_app):
    app = make_app(FakeProvider())
    notes = app.enable_background(tray=None, hotkey_backend=FakeHotkey(ok=False),
                                  autostart=Autostart(MemoryRegistry(), "c"), trimmer=lambda: 1.0)
    assert len(notes) == 1 and any("could not be registered" in t for t in texts(app))


def test_start_with_windows_by_chat_and_saved(qapp, bg_app):
    app, _, registry, *_ = bg_app
    send(app, "start with windows")
    assert wait(qapp, lambda: any("will start with windows" in t for t in texts(app)))
    assert registry.values == {VALUE_NAME: "cmd"} and app.settings.startup.start_with_windows
    assert app.background.tray.autostart_action.isChecked()
    send(app, "stop starting with windows")
    assert wait(qapp, lambda: any("no longer start" in t for t in texts(app)))
    assert registry.values == {} and not app.settings.startup.start_with_windows


def test_the_tray_checkbox_is_saved_too(qapp, bg_app):
    app, _, registry, *_ = bg_app
    app.background.tray.autostart_action.trigger()
    assert registry.values == {VALUE_NAME: "cmd"} and app.settings.startup.start_with_windows


def test_asking_about_memory_answers_without_the_model(qapp, bg_app):
    app, *_ = bg_app
    provider = app.chat_service._provider
    send(app, "how much ram are you using")
    assert wait(qapp, lambda: any("mb of ram" in t for t in texts(app)))
    assert provider.seen == []
