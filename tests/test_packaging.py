"""packaging pieces: the icon file, skills inside the packaged exe, the copilot key and the build files."""

import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from jarvis.core import config
from jarvis.services.background import BackgroundService
from jarvis.skills import runner
from jarvis.system.autostart import default_command
from jarvis.system.hotkey import COPILOT_HOTKEY, GlobalHotkey, parse_hotkey
from jarvis.ui.icon import ICON_SIZES, ico_bytes
from test_background import FakeHotkey, make_service

ROOT = Path(__file__).resolve().parent.parent
SRC = str(ROOT / "src")


def test_the_ico_file_is_valid_and_has_every_size(qapp):
    data = ico_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(ICON_SIZES))
    seen = []
    for i in range(count):
        w, _h, _c, _r, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        seen.append(w or 256)
        assert (planes, bpp) == (1, 32) and data[offset:offset + 8] == b"\x89PNG\r\n\x1a\n" and size > 100
    assert seen == list(ICON_SIZES)


def test_the_copilot_key_is_win_shift_f23():
    flags, key = parse_hotkey(COPILOT_HOTKEY)
    assert flags == 0x8 | 0x4 and key == 0x86


def test_the_copilot_key_is_off_by_default_and_saved():
    assert config.Settings().hotkeys.copilot_key is False


def test_the_copilot_key_opens_jarvis_and_can_be_released(qapp):
    copilot = FakeHotkey()
    service, calls, _, _ = make_service(qapp, [])
    service._copilot = GlobalHotkey(copilot)
    assert service.set_copilot(True) == [] and service.copilot_ok
    assert copilot.registered == (0x8 | 0x4, 0x86)
    copilot.callback()
    assert calls  # same action as the overlay hotkey
    assert service.set_copilot(False) == [] and copilot.released and not service.copilot_ok


def test_a_refused_copilot_key_is_reported(qapp):
    service, _, _, _ = make_service(qapp, [])
    service._copilot = GlobalHotkey(FakeHotkey(ok=False))
    notes = service.set_copilot(True)
    assert notes and "copilot key" in notes[0] and not service.copilot_ok


def test_without_a_copilot_backend_it_says_so(qapp):
    service, _, _, _ = make_service(qapp, [])
    assert isinstance(service, BackgroundService)
    assert "not available" in service.set_copilot(True)[0] and service.set_copilot(False) == []


# -- skills inside the packaged exe -----------------------------------------------------------


def test_a_normal_install_runs_the_standalone_script_isolated():
    command = runner.build_command("run", Path("s.py"), Path("i.json"), Path("o.json"))
    assert command[:3] == [sys.executable, "-I", str(runner.SCRIPT)]


def test_the_packaged_exe_runs_skills_by_starting_itself(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    command = runner.build_command("check", Path("s.py"), Path("i.json"), Path("o.json"))
    assert command == [sys.executable, "--skill-runner", "check", "s.py", "i.json", "o.json"]
    assert "-I" not in command
    # an explicit interpreter still wins
    assert runner.build_command("run", Path("s"), Path("i"), Path("o"), python="py")[0] == "py"


def test_skill_runner_mode_runs_a_skill_without_starting_the_app(tmp_path):
    skill = tmp_path / "skill.py"
    skill.write_text("def run(args, ctx):\n    return 'hi ' + args['who']\n", encoding="utf-8")
    (tmp_path / "in.json").write_text(json.dumps({"args": {"who": "you"}, "ctx": {}}), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "jarvis", "--skill-runner", "run", str(skill), str(tmp_path / "in.json"),
         str(tmp_path / "out.json")], cwd=tmp_path, env={"PYTHONPATH": SRC, "PATH": ""}, timeout=30,
        capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "out.json").read_text(encoding="utf-8")) == {"ok": True, "output": "hi you"}


def test_a_frozen_app_autostarts_its_own_exe(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\\jarvis\\jarvis.exe")
    assert default_command() == r'"C:\\jarvis\\jarvis.exe" --background'


# -- build files ------------------------------------------------------------------------------


def test_the_build_files_exist_and_fit_together():
    spec = (ROOT / "packaging" / "jarvis.spec").read_text(encoding="utf-8")
    compile(spec, "jarvis.spec", "exec")  # at least valid python
    assert "sandbox_runner" in spec and "console=False" in spec and "fonts" in spec
    iss = (ROOT / "packaging" / "jarvis.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss and "--background" in iss and "{#AppVersion}" in iss
    assert "SetupIconFile=jarvis.ico" in iss and "dist\\jarvis" in iss
    build = (ROOT / "scripts" / "build_exe.ps1").read_text(encoding="utf-8")
    for needed in ("PyInstaller", "make_brand.py", "--selftest", "ISCC.exe", "AppVersion"):
        assert needed in build
    assert (ROOT / "packaging" / "launch.py").exists()


@pytest.mark.parametrize("name", ["launch.py"])
def test_the_launcher_calls_the_real_entry_point(name):
    assert "jarvis.__main__" in (ROOT / "packaging" / name).read_text(encoding="utf-8")
