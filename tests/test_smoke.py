import os
import subprocess
import sys
from pathlib import Path

import jarvis

SRC = str(Path(__file__).resolve().parents[1] / "src")


def test_version_is_set():
    assert jarvis.__version__ == "0.0.1"


def test_entry_point_runs():
    env = {**os.environ, "PYTHONPATH": SRC}
    result = subprocess.run(
        [sys.executable, "-m", "jarvis", "--version"], capture_output=True, text=True, timeout=30, env=env
    )
    assert result.returncode == 0
    assert result.stdout.startswith("jarvis ")
