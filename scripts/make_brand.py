r"""regenerates every logo file into brand/ (svg, png, ico, monochrome, lockup) and packaging/jarvis.ico.
run from c:\jarvis:  .\.venv\Scripts\python.exe scripts\make_brand.py"""

import os
import sys
from pathlib import Path

if sys.platform != "win32":  # windows has its own font folders; elsewhere there is no screen
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtGui import QGuiApplication

from jarvis.brand.assets import ico_bytes, write_all
from jarvis.ui.fonts import load_fonts


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    load_fonts()  # the wordmark is drawn with the bundled typeface
    written = write_all(ROOT / "brand")
    (ROOT / "packaging").mkdir(exist_ok=True)
    (ROOT / "packaging" / "jarvis.ico").write_bytes(ico_bytes())
    print(f"wrote {len(written)} files into brand/ and packaging/jarvis.ico")
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
