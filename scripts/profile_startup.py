r"""times jarvis's own start-up and prints where the time goes. uses a throw-away data folder, so your
real data is untouched.   run from c:\jarvis:  .\.venv\Scripts\python.exe scripts\profile_startup.py"""

import cProfile
import io
import os
import pstats
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["JARVIS_HOME"] = tempfile.mkdtemp(prefix="jarvis-profile-")

from PySide6.QtWidgets import QApplication  # noqa: E402

from jarvis.app import Application  # noqa: E402


def main() -> int:
    qt_app = QApplication.instance() or QApplication(sys.argv[:1])
    for label in ("first start", "second start"):
        profiler = cProfile.Profile()
        began = time.perf_counter()
        profiler.enable()
        app = Application(qt_app, mock=True)
        profiler.disable()
        print(f"{label}: {time.perf_counter() - began:.2f} s")
        if label == "first start":
            out = io.StringIO()
            pstats.Stats(profiler, stream=out).sort_stats("cumulative").print_stats(28)
            print(out.getvalue()[:6000])
        app.shutdown()
        app.window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
