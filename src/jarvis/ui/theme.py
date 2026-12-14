"""the qt style sheet, generated entirely from design tokens, and theme installation.

the style sheet deliberately contains no font declarations: qss font properties would override
the variable-font weights set in code (see ui/fonts.py). colours, borders, radii and spacing
come from tokens only. widgets pick their look through dynamic properties
(variant, tone), never through hard-coded values in widget code.
"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from jarvis.ui.fonts import FontLoadResult, load_fonts, make_font
from jarvis.ui.tokens import COLORS, RADIUS, SPACING, TYPE, with_alpha


def build_stylesheet() -> str:
    c, r, s = COLORS, RADIUS, SPACING
    return f"""
QWidget {{ color: {c.text}; }}

QToolTip {{
    background: {c.panel_elevated}; color: {c.text};
    border: 1px solid {c.border_strong}; padding: {s.xs}px {s.sm}px;
}}

QFrame[variant="window"] {{ background: {c.background}; border: none; }}
QFrame[variant="panel"] {{
    background: {c.panel}; border: 1px solid {c.border}; border-radius: {r.lg}px;
}}
QFrame[variant="elevated"] {{
    background: {c.panel_elevated}; border: 1px solid {c.border}; border-radius: {r.lg}px;
}}
QFrame[variant="separator"] {{ background: {c.border}; border: none; }}

QLabel {{ background: transparent; border: none; }}
QLabel[tone="muted"] {{ color: {c.text_muted}; }}
QLabel[tone="accent"] {{ color: {c.cyan}; }}
QLabel[tone="success"] {{ color: {c.success}; }}
QLabel[tone="error"] {{ color: {c.error}; }}

QPushButton {{
    background: {c.panel_elevated}; color: {c.text};
    border: 1px solid {c.border}; border-radius: {r.md}px; padding: {s.sm}px {s.lg}px;
}}
QPushButton:hover {{ border-color: {c.border_strong}; background: {with_alpha(c.cyan, 0.10)}; }}
QPushButton:pressed {{ background: {with_alpha(c.cyan, 0.18)}; }}
QPushButton:focus {{ border: 1px solid {c.cyan}; }}
QPushButton:disabled {{ color: {c.text_muted}; background: transparent; border-color: {c.border}; }}

QPushButton[variant="primary"] {{
    background: {with_alpha(c.blue, 0.35)}; border: 1px solid {c.border_strong};
}}
QPushButton[variant="primary"]:hover {{
    background: {with_alpha(c.blue, 0.55)}; border-color: {c.cyan};
}}
QPushButton[variant="primary"]:pressed {{ background: {with_alpha(c.blue, 0.70)}; }}

QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; }}
QPushButton[variant="ghost"]:hover {{ background: {with_alpha(c.cyan, 0.08)}; }}

QPushButton[nav="true"] {{ text-align: left; padding: {s.sm}px {s.md}px; }}
QPushButton[nav="true"][selected="true"] {{
    color: {c.cyan}; background: {with_alpha(c.cyan, 0.12)}; border: 1px solid {c.border_strong};
}}

QPushButton[variant="danger"] {{ color: {c.error}; border: 1px solid {with_alpha(c.error, 0.5)}; }}
QPushButton[variant="danger"]:hover {{
    background: {with_alpha(c.error, 0.12)}; border-color: {c.error};
}}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {with_alpha(c.cyan, 0.18)}; }}

QFrame[bubble="user"] {{
    background: {with_alpha(c.blue, 0.28)}; border: 1px solid {c.border_strong};
    border-radius: {r.lg}px;
}}
QFrame[bubble="assistant"] {{
    background: {c.panel_elevated}; border: 1px solid {c.border}; border-radius: {r.lg}px;
}}
QFrame[bubble="system"] {{
    background: transparent; border: 1px dashed {c.border}; border-radius: {r.lg}px;
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {with_alpha(c.cyan, 0.25)}; border-radius: 4px; min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{ background: {with_alpha(c.cyan, 0.45)}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

QLineEdit {{
    background: {c.background_alt}; color: {c.text};
    border: 1px solid {c.border}; border-radius: {r.md}px; padding: {s.sm}px {s.md}px;
    selection-background-color: {c.blue}; selection-color: {c.text};
}}

QPlainTextEdit {{
    background: {c.background_alt}; color: {c.text};
    border: 1px solid {c.border}; border-radius: {r.md}px; padding: {s.sm}px {s.md}px;
    selection-background-color: {c.blue}; selection-color: {c.text};
}}
QPlainTextEdit:hover {{ border-color: {c.border_strong}; }}
QPlainTextEdit:focus {{ border: 1px solid {c.cyan}; }}

QLineEdit:hover {{ border-color: {c.border_strong}; }}
QLineEdit:focus {{ border: 1px solid {c.cyan}; }}
QLineEdit:disabled {{ color: {c.text_muted}; }}
"""


def apply_theme(app: QApplication) -> FontLoadResult:
    """load the bundled fonts, set the default font and install the style sheet."""
    result = load_fonts()
    app.setFont(make_font("body", TYPE.md, 400))
    app.setStyleSheet(build_stylesheet())
    return result