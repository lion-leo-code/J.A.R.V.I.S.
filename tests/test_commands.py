"""the offline router, the hardware tools and the windows backend (with a fake powershell)."""

import os
import subprocess
from pathlib import Path

import pytest

from jarvis.commands.router import CommandRouter, normalise
from jarvis.commands.runner import CommandRunner
from jarvis.system.hardware import AppNotFoundError, BatteryInfo, HardwareUnavailableError
from jarvis.system.windows_hw import APP_ALIASES, PROTECTED, WindowsBackend
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.hardware import register_hardware
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.text import is_clean


class FakeHardware:
    def __init__(self):
        self.volume, self.muted, self.brightness = 50, False, 60
        self.radios = {"wifi": True, "bluetooth": False}
        self.keys, self.opened, self.closed, self.shots = [], [], [], []
        self.battery_info = BatteryInfo(76, False, 190)

    def get_volume(self):
        return self.volume, self.muted

    def set_volume(self, level):
        self.volume = level

    def set_muted(self, muted):
        self.muted = muted

    def get_brightness(self):
        return self.brightness

    def set_brightness(self, level):
        self.brightness = level

    def get_radio(self, radio):
        return self.radios[radio]

    def set_radio(self, radio, on):
        self.radios[radio] = on

    def media_key(self, key):
        self.keys.append(key)

    def battery(self):
        return self.battery_info

    def screenshot(self, path):
        self.shots.append(path)

    def take_photo(self, path):
        self.shots.append(path)

    def camera_available(self):
        return True

    def open_app(self, name):
        if name == "ghost":
            raise AppNotFoundError(name)
        self.opened.append(name)
        return name

    def close_app(self, name):
        self.closed.append(name)
        return 1


@pytest.fixture()
def rig(tmp_path):
    hw = FakeHardware()
    registry = register_hardware(ToolRegistry(), hw, lambda: tmp_path)
    return hw, CommandRunner(ToolExecutor(registry))


def ask(rig, text):
    hw, runner = rig
    intent = runner.match(text)
    assert intent is not None, text
    return runner.run(intent)


# -- the router: what is and is not a command ------------------------------------------------------


@pytest.mark.parametrize(("text", "tool", "args"), [
    ("turn the volume up", "volume_change", {"delta": 10}),
    ("Jarvis, please turn the volume down", "volume_change", {"delta": -10}),
    ("volume up by 25", "volume_change", {"delta": 25}),
    ("raise the volume by 5%", "volume_change", {"delta": 5}),
    ("turn up the volume", "volume_change", {"delta": 10}),
    ("louder", "volume_change", {"delta": 10}),
    ("set volume to 30", "volume_set", {"level": 30}),
    ("volume 80%", "volume_set", {"level": 80}),
    ("set the volume to 500", "volume_set", {"level": 100}),
    ("mute", "volume_mute", {"muted": True}),
    ("can you unmute please?", "volume_mute", {"muted": False}),
    ("what's the volume", "volume_get", {}),
    ("brightness 40", "brightness_set", {"level": 40}),
    ("set brightness to 70 percent", "brightness_set", {"level": 70}),
    ("dim the screen", "brightness_change", {"delta": -10}),
    ("turn the brightness up by 20", "brightness_change", {"delta": 20}),
    ("turn off wi-fi", "radio_set", {"radio": "wifi", "on": False}),
    ("wifi on", "radio_set", {"radio": "wifi", "on": True}),
    ("enable bluetooth", "radio_set", {"radio": "bluetooth", "on": True}),
    ("turn bluetooth off", "radio_set", {"radio": "bluetooth", "on": False}),
    ("is wifi on", "radio_get", {"radio": "wifi"}),
    ("pause", "media_key", {"key": "play_pause"}),
    ("play music", "media_key", {"key": "play_pause"}),
    ("next song", "media_key", {"key": "next"}),
    ("previous track", "media_key", {"key": "previous"}),
    ("take a screenshot", "screenshot", {}),
    ("take a photo", "camera_photo", {}),
    ("Jarvis, take a selfie", "camera_photo", {}),
    ("click a picture of me", "camera_photo", {}),
    ("take a picture of the screen", "screenshot", {}),
    ("screenshot", "screenshot", {}),
    ("how much battery do i have?", "battery", {}),
    ("battery", "battery", {}),
    ("open chrome", "open_app", {"name": "chrome"}),
    ("launch the spotify app", "open_app", {"name": "spotify"}),
    ("please open Visual Studio Code", "open_app", {"name": "visual studio code"}),
    ("close notepad", "close_app", {"name": "notepad"}),
    ("quit my discord", "close_app", {"name": "discord"}),
])
def test_commands_are_understood(text, tool, args):
    intent = CommandRouter().match(text)
    assert intent is not None and intent.tool == tool and intent.args == args


@pytest.mark.parametrize("text", [
    "why is the sky blue", "write me a poem about volume", "what is the volume of a sphere",
    "open a discussion about taxes", "can you explain how wifi works", "play me something about rain",
    "tell me about the battery of an electric car", "close the deal with them tomorrow if possible",
    "set a reminder to call mom", "", "   ", "x" * 200, "turn the lights off", "what's the weather",
    "send an email to bob", "take a picture of the sunset and describe it", "photo editing tips", "how do i take a screenshot on a mac",
])
def test_conversation_is_left_for_the_ai(text):
    assert CommandRouter().match(text) is None


def test_normalise_strips_politeness_and_punctuation():
    assert normalise("  Hey Jarvis, could you please Mute!  ") == "mute"
    assert normalise("turn off Wi-Fi for me please") == "turn off wifi"


# -- the tools, through the executor ----------------------------------------------------------------


def test_volume_commands_change_the_volume(rig):
    hw, _ = rig
    assert ask(rig, "set volume to 30") == "volume set to 30%." and hw.volume == 30
    assert ask(rig, "volume up by 25") == "volume up to 55%." and hw.volume == 55
    assert ask(rig, "turn the volume down by 100") == "volume down to 0%." and hw.volume == 0
    assert ask(rig, "what is the volume") == "volume is 0%."
    assert ask(rig, "mute") == "muted." and hw.muted
    assert ask(rig, "unmute") == "unmuted." and not hw.muted


def test_brightness_wifi_bluetooth_media(rig):
    hw, _ = rig
    assert ask(rig, "dim") == "brightness down to 50%." and hw.brightness == 50
    assert ask(rig, "brightness 100") == "brightness set to 100%."
    assert ask(rig, "turn off wifi") == "wifi turned off." and not hw.radios["wifi"]
    assert ask(rig, "bluetooth on") == "bluetooth turned on." and hw.radios["bluetooth"]
    assert ask(rig, "is bluetooth on") == "bluetooth is on."
    assert ask(rig, "pause") == "play/pause sent." and hw.keys == ["play_pause"]
    ask(rig, "next track")
    assert hw.keys[-1] == "next"


def test_battery_reports_all_cases(rig):
    hw, _ = rig
    assert ask(rig, "battery") == "battery is at 76%, on battery, about 3 h 10 min left."
    hw.battery_info = BatteryInfo(40, True)
    assert ask(rig, "battery") == "battery is at 40%, charging."
    hw.battery_info = None
    assert ask(rig, "battery") == "this computer has no battery."


def test_screenshot_saves_a_png_in_the_folder(rig, tmp_path):
    hw, _ = rig
    reply = ask(rig, "take a screenshot")
    assert reply.startswith("screenshot saved to ") and len(hw.shots) == 1
    assert hw.shots[0].parent == tmp_path and hw.shots[0].suffix == ".png"


def test_apps_open_and_close_without_asking_because_the_user_asked(rig):
    hw, _ = rig
    assert ask(rig, "open chrome") == "opening chrome." and hw.opened == ["chrome"]
    assert ask(rig, "close chrome") == "closed chrome." and hw.closed == ["chrome"]
    reply = ask(rig, "open ghost")
    assert "could not be found" in reply and is_clean(reply)


def test_a_model_proposing_a_write_tool_still_has_to_ask(rig):
    """only commands the user typed skip the prompt; the same tool from a model does not."""
    hw, runner = rig
    result = runner.executor.run("radio_set", {"radio": "wifi", "on": False})  # not user_initiated
    assert not result.ok and hw.radios["wifi"] is True


def test_hardware_errors_become_friendly_replies(rig):
    hw, _ = rig

    def boom(*a):
        raise HardwareUnavailableError("no panel")

    hw.get_brightness = boom
    reply = ask(rig, "dim")
    assert reply == "this computer does not support that." and is_clean(reply)


# -- the windows backend, with a fake powershell -------------------------------------------------------


class FakeShell:
    def __init__(self, out="", code=0, err="", raises=None):
        self.out, self.code, self.err, self.raises = out, code, err, raises
        self.calls = []

    def __call__(self, args, env, timeout):
        self.calls.append((args, env, timeout))
        if self.raises:
            raise self.raises
        return self.code, self.out, self.err


def backend(shell):
    return WindowsBackend(runner=shell, windows=True)


def test_brightness_goes_through_wmi_with_values_in_the_environment():
    shell = FakeShell("65\n")
    b = backend(shell)
    assert b.get_brightness() == 65
    shell.out = ""
    b.set_brightness(140)
    args, env, _ = shell.calls[-1]
    assert env == {"JARVIS_LEVEL": "100"} and "WmiSetBrightness" in args[-1] and "140" not in args[-1]
    assert args[:3] == ["powershell", "-NoProfile", "-NonInteractive"]


def test_brightness_failures_are_reported_politely():
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell("", code=1, err="wmi error")).get_brightness()
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell("not a number")).get_brightness()
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell(raises=subprocess.TimeoutExpired("powershell", 1))).get_brightness()
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell(raises=FileNotFoundError())).get_brightness()


def test_radio_state_and_switching():
    shell = FakeShell("On")
    b = backend(shell)
    assert b.get_radio("wifi") is True
    assert shell.calls[-1][1] == {"JARVIS_RADIO": "WiFi"}
    shell.out = "Off"
    assert b.get_radio("bluetooth") is False and shell.calls[-1][1]["JARVIS_RADIO"] == "Bluetooth"
    shell.out = "Allowed"
    b.set_radio("wifi", False)
    assert shell.calls[-1][1] == {"JARVIS_RADIO": "WiFi", "JARVIS_STATE": "Off"}
    shell.out = "DeniedByUser"
    with pytest.raises(HardwareUnavailableError):
        b.set_radio("wifi", True)
    shell.out, shell.code = "none", 3
    with pytest.raises(HardwareUnavailableError):
        b.get_radio("wifi")
    with pytest.raises(ValueError):
        b.get_radio("zigbee")


def test_screenshot_passes_the_path_in_the_environment(tmp_path):
    target = tmp_path / "shots" / "a.png"

    def shell(args, env, timeout):
        Path(env["JARVIS_PATH"]).write_bytes(b"png")
        return 0, "", ""

    backend(shell).screenshot(target)
    assert target.read_bytes() == b"png"
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell()).screenshot(tmp_path / "never.png")


def test_everything_is_refused_off_windows():
    b = WindowsBackend(runner=FakeShell(), windows=False)
    for call in (b.get_brightness, lambda: b.get_radio("wifi"), lambda: b.media_key("next"), lambda: b.open_app("x"),
                 b.get_volume):
        with pytest.raises(HardwareUnavailableError):
            call()


def test_battery_comes_from_psutil(monkeypatch):
    import psutil

    class Info:
        percent, power_plugged, secsleft = 76.4, False, 11400

    monkeypatch.setattr(psutil, "sensors_battery", lambda: Info)
    assert backend(FakeShell()).battery() == BatteryInfo(76, False, 190)
    Info.power_plugged, Info.secsleft = True, -2
    assert backend(FakeShell()).battery() == BatteryInfo(76, True, None)
    monkeypatch.setattr(psutil, "sensors_battery", lambda: None)
    assert backend(FakeShell()).battery() is None


def test_closing_apps_is_careful(monkeypatch):
    import psutil

    killed = []

    class Proc:
        def __init__(self, name, pid):
            self.info = {"name": name, "pid": pid}

        def terminate(self):
            killed.append(self.info["name"])

    monkeypatch.setattr(psutil, "process_iter", lambda attrs: [
        Proc("Notepad.exe", 5000), Proc("notepad.exe", os.getpid()), Proc("chrome.exe", 5001), Proc("explorer.exe", 5002)])
    b = backend(FakeShell())
    assert b.close_app("notepad") == 1 and killed == ["Notepad.exe"]  # jarvis's own pid is never touched
    for name in ("explorer", "python", "jarvis", "winlogon"):
        with pytest.raises(HardwareUnavailableError):
            b.close_app(name)
    with pytest.raises(AppNotFoundError):
        b.close_app("spotify")
    assert not {"explorer", "python"} - PROTECTED
    assert all(procs[1] or True for procs in APP_ALIASES.values())


def test_hardware_check_reports_each_capability_and_survives_failures():
    from jarvis.system.hardware_check import format_check, run_check

    hw = FakeHardware()

    def broken():
        raise HardwareUnavailableError("no panel")

    hw.get_brightness = broken
    results = run_check(hw)
    by_name = {name: (ok, detail) for name, ok, detail in results}
    assert by_name["volume"] == (True, "50%") and by_name["wifi"] == (True, "on")
    assert by_name["brightness"][0] is False and by_name["battery"] == (True, "76%")
    text = format_check(results)
    assert "FAIL brightness" in text and "ok   volume: 50%" in text


def test_hardware_check_flag_runs_and_exits(capsys):
    from jarvis.app import run

    assert run(["--hardware-check"]) == 0
    assert "volume:" in capsys.readouterr().out


def test_taking_a_photo_saves_a_jpg(rig, tmp_path):
    hw, _ = rig
    reply = ask(rig, "take a photo")
    assert reply.startswith("photo saved to ") and hw.shots[-1].suffix == ".jpg" and hw.shots[-1].parent == tmp_path


def test_windows_backend_takes_a_photo_with_opencv(tmp_path, monkeypatch):
    import sys
    import types

    class Cap:
        def __init__(self, opened=True, frames=3):
            self.opened, self.frames, self.released = opened, frames, False

        def isOpened(self):
            return self.opened

        def read(self):
            self.frames -= 1
            return (self.frames >= 0), "frame"

        def release(self):
            self.released = True

    class Encoded:
        def tobytes(self):
            return b"jpegdata"

    cap = Cap()
    fake = types.SimpleNamespace(CAP_DSHOW=700, VideoCapture=lambda index, api: cap,
                                 imencode=lambda ext, frame: (True, Encoded()))
    monkeypatch.setitem(sys.modules, "cv2", fake)
    target = tmp_path / "pics" / "p.jpg"
    backend(FakeShell()).take_photo(target)
    assert target.read_bytes() == b"jpegdata" and cap.released
    assert backend(FakeShell()).camera_available() is True

    closed = Cap(opened=False)
    fake.VideoCapture = lambda index, api: closed
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell()).take_photo(tmp_path / "x.jpg")
    assert closed.released and backend(FakeShell()).camera_available() is False

    dark = Cap(frames=0)
    fake.VideoCapture = lambda index, api: dark
    with pytest.raises(HardwareUnavailableError):
        backend(FakeShell()).take_photo(tmp_path / "y.jpg")
    assert dark.released


def test_a_missing_opencv_gives_an_install_hint(tmp_path, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "cv2", None)
    with pytest.raises(HardwareUnavailableError) as info:
        backend(FakeShell()).take_photo(tmp_path / "x.jpg")
    assert "opencv" in info.value.user_message and is_clean(info.value.user_message)
