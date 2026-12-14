"""base widgets. every one of them applies the lowercase rule to the text jarvis authors.

- text, tooltips, accessible names and placeholders passed to these widgets are lowercased
  with ui_text (protected spans such as urls, file names and code keep their case)
- text that must keep its case (file names, email subjects, other external content) goes in
  through set_verbatim(), or set_fmt() where it is a value inside a jarvis-authored sentence
- text typed by the user into a TextInput is never changed
- looks come from the style sheet via the dynamic properties `variant` and `tone`
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QWidget

from jarvis.ui.fonts import make_font
from jarvis.ui.text import ui_fmt, ui_text
from jarvis.ui.tokens import TYPE

PANEL_VARIANTS = ("window", "panel", "elevated")
BUTTON_VARIANTS = ("default", "primary", "ghost", "danger")
LABEL_TONES = ("text", "muted", "accent", "success", "error")
# role -> (font role, pixel size, weight)
LABEL_ROLES = {
    "body": ("body", TYPE.md, 400),
    "heading": ("display", TYPE.xl, 500),
    "title": ("display", TYPE.xxl, 500),
    "data": ("data", TYPE.sm, 500),
}


def _restyle(widget: QWidget) -> None:
    """make qt re-evaluate the style sheet after a dynamic property changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _check(value: str, allowed: tuple[str, ...], what: str) -> str:
    if value not in allowed:
        raise ValueError(f"unknown {what}: {value!r} (use one of {', '.join(allowed)})")
    return value


class _Lowercase:
    """mixin: tooltips and accessible text authored by jarvis are always lowercase."""

    def setToolTip(self, text: str) -> None:  # noqa: N802 - qt naming
        super().setToolTip(ui_text(text))  # type: ignore[misc]

    def setAccessibleName(self, text: str) -> None:  # noqa: N802
        super().setAccessibleName(ui_text(text))  # type: ignore[misc]

    def setAccessibleDescription(self, text: str) -> None:  # noqa: N802
        super().setAccessibleDescription(ui_text(text))  # type: ignore[misc]


class Panel(QFrame):
    def __init__(self, variant: str = "panel", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.set_variant(variant)

    def set_variant(self, variant: str) -> None:
        self.setProperty("variant", _check(variant, PANEL_VARIANTS, "panel variant"))
        _restyle(self)


class Separator(QFrame):
    def __init__(
        self,
        orientation: Qt.Orientation = Qt.Orientation.Horizontal,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("variant", "separator")
        if orientation == Qt.Orientation.Horizontal:
            self.setFixedHeight(1)
        else:
            self.setFixedWidth(1)


class Label(_Lowercase, QLabel):
    def __init__(
        self, text: str = "", role: str = "body", tone: str = "text", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)  # never interpret html in any text
        font_role, size, weight = LABEL_ROLES[_check(role, tuple(LABEL_ROLES), "label role")]
        self.setFont(make_font(font_role, size, weight))
        self.setProperty("tone", _check(tone, LABEL_TONES, "label tone"))
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(ui_text(text))

    def set_fmt(self, template: str, **values: object) -> None:
        """lowercase template, values inserted untouched."""
        super().setText(ui_fmt(template, **values))

    def set_verbatim(self, text: str) -> None:
        """show external or user-written text exactly as given."""
        super().setText(text)


class Button(_Lowercase, QPushButton):
    def __init__(self, text: str = "", variant: str = "default", parent: QWidget | None = None):
        super().__init__(parent)
        self.setFont(make_font("body", TYPE.md, 500))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.set_variant(variant)
        self.setText(text)

    def set_variant(self, variant: str) -> None:
        self.setProperty("variant", _check(variant, BUTTON_VARIANTS, "button variant"))
        _restyle(self)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(ui_text(text))

    def set_fmt(self, template: str, **values: object) -> None:
        super().setText(ui_fmt(template, **values))

    def set_verbatim(self, text: str) -> None:
        super().setText(text)


class TextInput(_Lowercase, QLineEdit):
    """single-line input. what the user types is never changed; the placeholder is lowercased."""

    def __init__(self, placeholder: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFont(make_font("body", TYPE.lg, 400))
        self.setPlaceholderText(placeholder)

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802
        super().setPlaceholderText(ui_text(text))

class TextArea(_Lowercase, QPlainTextEdit):
    """multi-line input. what the user types is never changed; the placeholder is lowercased."""

    def __init__(self, placeholder: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFont(make_font("body", TYPE.lg, 400))
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0)
        self.setPlaceholderText(placeholder)

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802
        super().setPlaceholderText(ui_text(text))