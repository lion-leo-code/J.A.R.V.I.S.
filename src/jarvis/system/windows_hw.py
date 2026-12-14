"""the windows implementation of the hardware backend.

no extra programs are needed beyond windows itself and psutil, except exact volume control, which
uses the small `pycaw` package (installed with jarvis on windows). powershell is used for
brightness, wi-fi/bluetooth switches and screenshots, with every value passed through environment
variables so user text is never pasted into a script.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import psutil

from jarvis.core.logging_setup import get_logger
from jarvis.system.hardware import (
    MEDIA_KEYS,
    RADIOS,
    AppNotFoundError,
    BatteryInfo,
    HardwareUnavailableError,
)

log = get_logger("hardware")

Runner = Callable[[list[str], dict[str, str], float], tuple[int, str, str]]

VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
KEYEVENTF_KEYUP = 0x0002

# short names people say -> a program to start, and the process names to close
APP_ALIASES: dict[str, tuple[str, tuple[str, ...]]] = {
    "chrome": ("chrome", ("chrome",)),
    "google chrome": ("chrome", ("chrome",)),
    "edge": ("msedge", ("msedge",)),
    "microsoft edge": ("msedge", ("msedge",)),
    "firefox": ("firefox", ("firefox",)),
    "notepad": ("notepad", ("notepad",)),
    "calculator": ("calc", ("calculatorapp", "calculator", "calc")),
    "calc": ("calc", ("calculatorapp", "calculator", "calc")),
    "paint": ("mspaint", ("mspaint",)),
    "word": ("winword", ("winword",)),
    "excel": ("excel", ("excel",)),
    "powerpoint": ("powerpnt", ("powerpnt",)),
    "outlook": ("outlook", ("outlook",)),
    "file explorer": ("explorer", ()),  # opening is fine; closing the shell is blocked
    "explorer": ("explorer", ()),
    "task manager": ("taskmgr", ("taskmgr",)),
    "settings": ("ms-settings:", ()),
    "command prompt": ("cmd", ("cmd",)),
    "cmd": ("cmd", ("cmd",)),
    "powershell": ("powershell", ("powershell",)),
    "terminal": ("wt", ("windowsterminal", "wt")),
    "vscode": ("code", ("code",)),
    "vs code": ("code", ("code",)),
    "visual studio code": ("code", ("code",)),
    "spotify": ("spotify", ("spotify",)),
    "discord": ("discord", ("discord",)),
    "steam": ("steam", ("steam",)),
    "vlc": ("vlc", ("vlc",)),
    "whatsapp": ("whatsapp", ("whatsapp",)),
    "telegram": ("telegram", ("telegram",)),
    "zoom": ("zoom", ("zoom",)),
    "teams": ("ms-teams", ("ms-teams", "teams")),
    "camera": ("microsoft.windows.camera:", ("windowscamera",)),
}
# never closed by a spoken command: the shell, the system, and jarvis itself
PROTECTED = {"explorer", "csrss", "winlogon", "wininit", "services", "lsass", "svchost", "system", "dwm",
             "python", "pythonw", "jarvis", "py", "conhost", "smss", "taskhostw", "sihost", "fontdrvhost"}

_WINRT_RADIO = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) {
  $task = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  $task.Result
}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) `
  ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$kind = $env:JARVIS_RADIO
$radio = $radios | Where-Object { $_.Kind -eq $kind } | Select-Object -First 1
if (-not $radio) { Write-Output 'none'; exit 3 }
"""
RADIO_GET = _WINRT_RADIO + "Write-Output $radio.State\n"
RADIO_SET = _WINRT_RADIO + (
    "$result = Await ($radio.SetStateAsync($env:JARVIS_STATE)) ([Windows.Devices.Radios.RadioAccessStatus])\n"
    "Write-Output $result\n"
)
BRIGHTNESS_GET = (
    "(Get-CimInstance -Namespace root/WmiMonitor -ClassName WmiMonitorBrightness "
    "| Select-Object -First 1).CurrentBrightness"
)
BRIGHTNESS_SET = (
    "$m = Get-CimInstance -Namespace root/WmiMonitor -ClassName WmiMonitorBrightnessMethods | "
    "Select-Object -First 1; Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
    "-Arguments @{Timeout=1; Brightness=[byte]$env:JARVIS_LEVEL} | Out-Null"
)
SCREENSHOT = r"""
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type @"
using System.Runtime.InteropServices;
public class JarvisDpi { [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }
"@
[JarvisDpi]::SetProcessDPIAware() | Out-Null
$b = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save($env:JARVIS_PATH, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
"""


def run_powershell(args: list[str], env: dict[str, str], timeout: float) -> tuple[int, str, str]:
    """the real runner. a separate function so tests can swap it for a fake."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = subprocess.run(
        args, capture_output=True, text=True, timeout=timeout, env={**os.environ, **env},
        creationflags=flags, check=False,
    )
    return done.returncode, done.stdout, done.stderr


class WindowsBackend:
    def __init__(self, runner: Runner = run_powershell, windows: bool | None = None) -> None:
        self._run = runner
        self._windows = sys.platform == "win32" if windows is None else windows

    # -- plumbing --------------------------------------------------------------------------

    def _need_windows(self) -> None:
        if not self._windows:
            raise HardwareUnavailableError("not running on windows")

    def _powershell(self, script: str, env: dict[str, str] | None = None, timeout: float = 20.0) -> str:
        self._need_windows()
        args = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]
        try:
            code, out, err = self._run(args, env or {}, timeout)
        except subprocess.TimeoutExpired as exc:
            raise HardwareUnavailableError("powershell timed out") from exc
        except OSError as exc:
            raise HardwareUnavailableError(f"powershell could not start: {exc.__class__.__name__}") from exc
        if code != 0:
            reason = " ".join(err.split())[:160]
            log.warning("powershell exit %s: %s", code, reason)
            raise HardwareUnavailableError(f"powershell exit {code}: {reason}")
        return out.strip()

    def _endpoint(self):
        self._need_windows()
        try:
            from pycaw.pycaw import AudioUtilities
        except ImportError as exc:
            raise _NeedsPycaw("pycaw is not installed") from exc
        try:
            device = AudioUtilities.GetSpeakers()
            endpoint = getattr(device, "EndpointVolume", None)
            if endpoint is not None:
                return endpoint
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume

            interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            return ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
        except Exception as exc:
            raise HardwareUnavailableError(f"audio device error: {exc.__class__.__name__}") from exc

    # -- volume ------------------------------------------------------------------------------

    def get_volume(self) -> tuple[int, bool]:
        endpoint = self._endpoint()
        return round(endpoint.GetMasterVolumeLevelScalar() * 100), bool(endpoint.GetMute())

    def set_volume(self, level: int) -> None:
        endpoint = self._endpoint()
        endpoint.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100.0, None)
        if level > 0 and endpoint.GetMute():
            endpoint.SetMute(0, None)

    def set_muted(self, muted: bool) -> None:
        self._endpoint().SetMute(1 if muted else 0, None)

    # -- brightness ---------------------------------------------------------------------------

    def get_brightness(self) -> int:
        out = self._powershell(BRIGHTNESS_GET)
        try:
            return max(0, min(100, int(out.splitlines()[0])))
        except (ValueError, IndexError) as exc:
            raise HardwareUnavailableError("brightness is not available on this screen") from exc

    def set_brightness(self, level: int) -> None:
        self._powershell(BRIGHTNESS_SET, {"JARVIS_LEVEL": str(max(0, min(100, level)))})

    # -- wi-fi and bluetooth ---------------------------------------------------------------------

    def get_radio(self, radio: str) -> bool:
        if radio not in RADIOS:
            raise ValueError(f"unknown radio: {radio}")
        out = self._powershell(RADIO_GET, {"JARVIS_RADIO": _kind(radio)}, timeout=30.0)
        return out.strip().lower() == "on"

    def set_radio(self, radio: str, on: bool) -> None:
        if radio not in RADIOS:
            raise ValueError(f"unknown radio: {radio}")
        out = self._powershell(RADIO_SET, {"JARVIS_RADIO": _kind(radio), "JARVIS_STATE": "On" if on else "Off"},
                               timeout=30.0)
        if out.strip().lower() not in ("allowed", ""):
            raise HardwareUnavailableError(f"radio change refused: {out.strip()[:40]}")

    # -- media keys ---------------------------------------------------------------------------------

    def media_key(self, key: str) -> None:
        self._need_windows()
        if key not in MEDIA_KEYS:
            raise ValueError(f"unknown media key: {key}")
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.keybd_event(VK[key], 0, 0, 0)
        user32.keybd_event(VK[key], 0, KEYEVENTF_KEYUP, 0)

    # -- battery and screenshot ---------------------------------------------------------------------

    def battery(self) -> BatteryInfo | None:
        try:
            info = psutil.sensors_battery()
        except (AttributeError, OSError):
            return None
        if info is None:
            return None
        left = info.secsleft
        minutes = int(left // 60) if isinstance(left, int | float) and left >= 0 and not info.power_plugged else None
        return BatteryInfo(round(info.percent), bool(info.power_plugged), minutes)

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._powershell(SCREENSHOT, {"JARVIS_PATH": str(path)}, timeout=30.0)
        if not path.exists():
            raise HardwareUnavailableError("the screenshot file was not created")

    # -- camera ----------------------------------------------------------------------------------------

    def take_photo(self, path: Path) -> None:
        self._need_windows()
        try:
            import cv2
        except ImportError as exc:
            raise _NeedsOpenCV("opencv is not installed") from exc
        import time

        path.parent.mkdir(parents=True, exist_ok=True)
        camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        try:
            if not camera.isOpened():
                raise HardwareUnavailableError("no camera could be opened (is it in use, or blocked in privacy settings?)")
            frame = None
            for _ in range(10):  # the first frames are dark while the sensor adjusts
                ok, image = camera.read()
                if ok:
                    frame = image
                time.sleep(0.08)
            if frame is None:
                raise HardwareUnavailableError("the camera gave no picture")
            ok, encoded = cv2.imencode(path.suffix or ".jpg", frame)
            if not ok:
                raise HardwareUnavailableError("the picture could not be encoded")
            path.write_bytes(encoded.tobytes())  # write ourselves: opencv cannot open non-ascii paths on windows
        finally:
            camera.release()

    def camera_available(self) -> bool:
        self._need_windows()
        try:
            import cv2
        except ImportError as exc:
            raise _NeedsOpenCV("opencv is not installed") from exc
        camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        try:
            return bool(camera.isOpened())
        finally:
            camera.release()

    # -- apps ------------------------------------------------------------------------------------------

    def open_app(self, name: str) -> str:
        self._need_windows()
        key = name.strip().lower()
        if key in APP_ALIASES:
            target = APP_ALIASES[key][0]
            _start(target)
            return key
        shortcut = _find_start_menu_shortcut(key)
        if shortcut is not None:
            _start(str(shortcut))
            return shortcut.stem.lower()
        import shutil

        found = shutil.which(key)
        if found:
            _start(found)
            return key
        raise AppNotFoundError(f"no app named {key[:40]}")

    def close_app(self, name: str) -> int:
        key = name.strip().lower()
        targets = set(APP_ALIASES[key][1]) if key in APP_ALIASES else {key.replace(" ", ""), key}
        targets = {t.removesuffix(".exe") for t in targets if t}
        if not targets or targets & PROTECTED:
            raise HardwareUnavailableError("jarvis will not close that")
        mine = {os.getpid()}
        with contextlib.suppress(psutil.Error):
            mine |= {p.pid for p in psutil.Process().parents()}
        closed = 0
        for proc in psutil.process_iter(["name", "pid"]):
            try:
                stem = (proc.info["name"] or "").lower().removesuffix(".exe")
                if stem in targets and stem not in PROTECTED and proc.info["pid"] not in mine:
                    proc.terminate()
                    closed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if closed == 0:
            raise AppNotFoundError(f"{key[:40]} is not running")
        return closed


class _NeedsOpenCV(HardwareUnavailableError):
    code = "hardware.needs_opencv"
    user_message = "taking photos needs the opencv package. run: pip install opencv-python-headless"


class _NeedsPycaw(HardwareUnavailableError):
    code = "hardware.needs_pycaw"
    user_message = "exact volume control needs the pycaw package. run: pip install pycaw"


def _kind(radio: str) -> str:
    return "WiFi" if radio == "wifi" else "Bluetooth"


class _suppress:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> bool:
        return True


def _start(target: str) -> None:
    try:
        os.startfile(target)  # type: ignore[attr-defined]
    except OSError as exc:
        raise AppNotFoundError(f"could not start: {exc.__class__.__name__}") from exc


def _find_start_menu_shortcut(name: str) -> Path | None:
    """the best start menu shortcut whose name contains what was asked for (shortest name wins)."""
    roots = [Path(os.environ.get("ProgramData", "")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
    best: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if name in stem and (best is None or len(stem) < len(best.stem)):
                best = lnk
    return best
