"""left navigation: one button per section, exactly one selected.

keyboard: tab into the list, then the arrow keys move the selection; ctrl+1..4 jump straight
to a section from anywhere in the window (installed by the main window).
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QVBoxLayout, QWidget

from jarvis.ui.components import Button, Label, Panel
from jarvis.ui.tokens import SPACING


@dataclass(frozen=True)
class NavItem:
    key: str
    label: str


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem("chat", "chat"),
    NavItem("tasks", "tasks"),
    NavItem("memory", "memory"),
    NavItem("settings", "settings"),
)


class NavPanel(Panel):
    selected = Signal(str)  # key of the section that just became current

    def __init__(self, items: tuple[NavItem, ...] = NAV_ITEMS, parent: QWidget | None = None):
        super().__init__("panel", parent)
        if not items:
            raise ValueError("navigation needs at least one item")
        self._items = items
        self._buttons: dict[str, Button] = {}
        self._current = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING.md, SPACING.lg, SPACING.md, SPACING.lg)
        layout.setSpacing(SPACING.xs)
        layout.addWidget(Label("sections", role="data", tone="muted"))

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for index, item in enumerate(items, start=1):
            button = Button(item.label, "ghost")
            button.setProperty("nav", True)
            button.setCheckable(True)
            button.setToolTip(f"{item.label} (ctrl+{index})")
            button.setAccessibleName(item.label)
            button.toggled.connect(lambda on, key=item.key: self._on_toggled(key, on))
            self._group.addButton(button)
            self._buttons[item.key] = button
            layout.addWidget(button)
        layout.addStretch(1)

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(item.key for item in self._items)

    @property
    def current(self) -> str:
        return self._current

    def button(self, key: str) -> Button:
        return self._buttons[key]

    def select(self, key: str) -> None:
        if key not in self._buttons:
            raise KeyError(f"unknown section: {key}")
        self._buttons[key].setChecked(True)

    def _on_toggled(self, key: str, on: bool) -> None:
        button = self._buttons[key]
        button.setProperty("selected", on)
        style = button.style()
        style.unpolish(button)
        style.polish(button)
        if on and key != self._current:
            self._current = key
            self.selected.emit(key)