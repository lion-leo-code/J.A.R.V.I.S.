"""runs skills in a separate python process with a time limit, a stripped environment and a
scratch folder. the process is a fence against hangs and crashes (and keeps secrets out of its
environment); it is not a security boundary, which is why skills are reviewed first."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import psutil

SCRIPT = Path(__file__).with_name("sandbox_runner.py")
SKILL_RUNNER_FLAG = "--skill-runner"
RUN_TIMEOUT = 60.0
CHECK_TIMEOUT = 25.0
KEEP_ENV = ("SYSTEMROOT", "SystemRoot", "SYSTEMDRIVE", "WINDIR", "windir", "PATH", "PATHEXT", "COMSPEC", "TEMP", "TMP",
            "TMPDIR", "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA",
            "PROGRAMFILES", "LANG", "LC_ALL", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


@dataclass(frozen=True)
class SkillRun:
    ok: bool
    output: str = ""
    error: str = ""
    missing: str = ""  # a python package the skill needs


def clean_env() -> dict[str, str]:
    """only what python and ordinary programs need. api keys and tokens are never passed on."""
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return env


def build_command(mode: str, skill_file: Path, in_path: Path, out_path: Path, python: str | None = None) -> list[str]:
    """how to start the skill process. the packaged app has no separate python, so it starts
    itself in skill-runner mode; a normal install runs the standalone script with isolated python."""
    tail = [mode, str(skill_file), str(in_path), str(out_path)]
    if python is None and getattr(sys, "frozen", False):
        return [sys.executable, SKILL_RUNNER_FLAG, *tail]
    return [python or sys.executable, "-I", str(SCRIPT), *tail]


def execute(skill_file: Path, mode: str, args: dict, ctx: dict, timeout: float,
            cancelled: Callable[[], bool] = lambda: False, python: str | None = None) -> SkillRun:
    """run (or check) one skill file. `ctx` is given to the skill as its second argument."""
    with tempfile.TemporaryDirectory(prefix="jarvis-skill-", ignore_cleanup_errors=True) as scratch:
        work = Path(scratch)
        in_path, out_path = work / "in.json", work / "out.json"
        in_path.write_text(json.dumps({"args": args, "ctx": {**ctx, "work_dir": str(work)}}), encoding="utf-8")
        command = build_command(mode, skill_file, in_path, out_path, python)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        err_path = work / "err.txt"  # files, not pipes: a chatty skill must never be able to fill a pipe and hang
        try:
            with open(work / "out.txt", "wb") as out_file, open(err_path, "wb") as err_file:
                process = subprocess.Popen(command, cwd=work, env=clean_env(), stdin=subprocess.DEVNULL,
                                           stdout=out_file, stderr=err_file, creationflags=flags)
        except OSError as exc:
            return SkillRun(False, error=f"could not start python ({exc.__class__.__name__})")
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if cancelled():
                _kill(process)
                return SkillRun(False, error="cancelled")
            if time.monotonic() > deadline:
                _kill(process)
                return SkillRun(False, error=f"the skill took longer than {int(timeout)} seconds and was stopped")
            time.sleep(0.05)
        stderr = err_path.read_bytes()[-2000:].decode("utf-8", "replace") if err_path.exists() else ""
        try:
            data = json.loads(out_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tail = stderr.strip()[-500:]
            return SkillRun(False, error="the skill stopped without a result" + (f": {tail}" if tail else ""))
        return SkillRun(bool(data.get("ok")), str(data.get("output", "")), str(data.get("error", "")),
                        str(data.get("missing", "")))


def _kill(process: subprocess.Popen) -> None:
    """stop the skill and everything it started. on windows a venv's python.exe starts the real
    interpreter as a child, so killing only the first process would leave the skill running."""
    with contextlib.suppress(Exception):
        family = psutil.Process(process.pid).children(recursive=True)
        for child in family:
            with contextlib.suppress(psutil.Error):
                child.kill()
        psutil.wait_procs(family, timeout=5)
    with contextlib.suppress(OSError):
        process.kill()
    with contextlib.suppress(Exception):
        process.wait(5)
