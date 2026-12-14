"""open a small window showing the three fonts, to confirm qt works and fonts look right.

    .\\.venv\\Scripts\\python.exe scripts\\font_check.py

close the window to exit. optional: --shot out.png saves a picture instead of opening a window.
"""

import argparse
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from jarvis.ui.fonts import load_fonts, make_font
from jarvis.ui.tokens import COLORS, SPACING


def build_window() -> QWidget:
    window = QWidget()
    window.setWindowTitle("jarvis font check")
    window.setStyleSheet(f"background: {COLORS.background}; color: {COLORS.text};")
    layout = QVBoxLayout(window)
    layout.setContentsMargins(*(SPACING.xl,) * 4)
    layout.setSpacing(SPACING.md)

    def add(text: str, role: str, size: int, weight: int, colour: str = COLORS.text) -> None:
        label = QLabel(text)
        label.setFont(make_font(role, size, weight))
        label.setStyleSheet(f"color: {colour};")
        label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        layout.addWidget(label)

    add("jarvis", "display", 56, 500, COLORS.cyan)
    add("personal intelligence system", "display", 20, 400, COLORS.text_muted)
    for weight in (400, 500, 700):
        add(f"system online - executing task ({weight})", "body", 16, weight)
    for weight in (400, 500, 600):
        add(f"cpu 12%   ram 41%   connectivity ok ({weight})", "data", 14, weight, COLORS.text_muted)
    return window


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shot", help="save a png here instead of opening a window")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    result = load_fonts()
    print("loaded families:", ", ".join(result.families) or "none")
    print("missing:", ", ".join(result.missing) or "none")
    print("failed files:", ", ".join(result.failed_files) or "none")
    window = build_window()
    window.resize(720, 420)
    if args.shot:
        window.show()
        app.processEvents()
        window.grab().save(args.shot)
        print("saved", args.shot)
        return 0
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())