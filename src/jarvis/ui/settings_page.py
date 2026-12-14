"""the settings page: the switches and choices that matter, each applied the moment it changes.
the page only shows and reports; the app applies a change and answers with a short note."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QWidget

from jarvis.core.config import Settings
from jarvis.ui.components import Button, Label, TextInput
from jarvis.ui.page_kit import PageScroll, Section, Toggle
from jarvis.ui.tokens import SPACING

# (setting path, title, one line of explanation)
GENERAL = (
    ("startup.start_with_windows", "start with windows", "jarvis starts quietly in the tray when you sign in."),
    ("startup.close_to_tray", "close button hides to the tray", "off means the close button quits jarvis."),
    ("performance.low_memory", "low memory mode", "gives memory back to windows whenever no jarvis window is open."),
    ("startup.play_awakening", "awakening animation", "play the reactor startup animation when jarvis launches."),
)
LOOK = (
    ("appearance.reduce_motion", "reduce motion", "no page fades and a calm reactor."),
    ("appearance.decorative_animation", "reactor animation", "animate the reactor. turn off to save power."),
)
AI_SETTINGS = (
    ("privacy.allow_cloud_providers", "allow the cloud ai", "lets jarvis send your questions to groq. off keeps everything on this computer."),
    ("ai.smart_routing", "stronger model for hard requests", "long or demanding requests go to the bigger model."),
)
HOTKEY_TOGGLES = (
    ("hotkeys.global_overlay", "overlay hotkey works everywhere", "also while another program has focus."),
    ("hotkeys.copilot_key", "copilot key opens jarvis", "for keyboards with a copilot key. windows may keep it for itself."),
)

INFO_LABELS = (
    ("model", "ai model"), ("ai_key", "groq key"), ("google", "google"),
    ("style", "look"), ("ram", "memory in use"), ("data_folder", "data folder"), ("version", "version"),
)


class SettingsPage(PageScroll):
    setting_changed = Signal(str, object)  # setting path, new value
    action_requested = Signal(str)  # remove_key, connect_google, disconnect_google, diagnostics, backup

    def __init__(self, settings: Settings, info: Callable[[], dict[str, str]], parent: QWidget | None = None) -> None:
        super().__init__("settings", "changes apply right away and are saved on this computer.", parent)
        self._settings = settings
        self._info = info
        self._toggles: dict[str, Toggle] = {}
        self._values: dict[str, Label] = {}

        self.add(self._toggle_section("general", GENERAL))
        look = self._toggle_section("appearance", LOOK,
                                    "you can also ask jarvis in chat to change how it looks. it shows you the change first, "
                                    "and reset style always brings the built-in look back.")
        self.reset_style = Button("reset custom style", "ghost")
        self.reset_style.clicked.connect(lambda: self.action_requested.emit("reset_style"))
        look.add(self.reset_style)
        self.add(look)

        ai = self._toggle_section("ai and privacy", AI_SETTINGS,
                                  "to set or replace the groq key, paste it into the chat. it is kept in the windows "
                                  "credential manager, never in a file.")
        self.remove_key = Button("remove saved ai key", "danger")
        self.remove_key.clicked.connect(lambda: self.action_requested.emit("remove_key"))
        ai.add(self.remove_key)
        self.add(ai)

        keys = self._toggle_section("hotkeys", HOTKEY_TOGGLES)
        self.hotkey_input = TextInput("ctrl+space")
        keys.add(Label("overlay hotkey (restart jarvis to use a new one)", tone="muted"))
        keys.add(self._input_row(self.hotkey_input, "hotkeys.overlay"))
        self.add(keys)

        storage = Section("storage")
        self.pictures_input = TextInput("c:\\users\\you\\pictures")
        storage.add(Label("folder for photos and screenshots", tone="muted"))
        storage.add(self._input_row(self.pictures_input, "storage.pictures_dir"))
        self.add(storage)

        google = Section("google", "gmail and calendar. jarvis asks before sending any mail or creating events.")
        row = QHBoxLayout()
        self.connect_button = Button("connect google", "primary")
        self.disconnect_button = Button("disconnect google", "ghost")
        self.connect_button.clicked.connect(lambda: self.action_requested.emit("connect_google"))
        self.disconnect_button.clicked.connect(lambda: self.action_requested.emit("disconnect_google"))
        row.addWidget(self.connect_button)
        row.addWidget(self.disconnect_button)
        row.addStretch(1)
        google.add_layout(row)
        self.add(google)

        care = Section("health and backups", "jarvis backs up its data once a day on its own.")
        row = QHBoxLayout()
        self.diagnostics_button = Button("run diagnostics", "default")
        self.backup_button = Button("back up now", "default")
        self.diagnostics_button.clicked.connect(lambda: self.action_requested.emit("diagnostics"))
        self.backup_button.clicked.connect(lambda: self.action_requested.emit("backup"))
        row.addWidget(self.diagnostics_button)
        row.addWidget(self.backup_button)
        row.addStretch(1)
        care.add_layout(row)
        self.add(care)

        about = Section("about this jarvis")
        for key, title in INFO_LABELS:
            line = QHBoxLayout()
            line.addWidget(Label(title, tone="muted"))
            value = Label("")
            value.setWordWrap(True)
            self._values[key] = value
            line.addWidget(value, 1)
            about.add_layout(line)
        self.add(about)
        self.refresh(load_info=False)  # the credential manager and google are only asked when the page is shown

    # -- building ------------------------------------------------------------------------

    def _toggle_section(self, title: str, rows: tuple, hint: str = "") -> Section:
        section = Section(title, hint)
        for path, name, explain in rows:
            line = QHBoxLayout()
            line.setSpacing(SPACING.md)
            text = Label(name)
            line.addWidget(text, 1)
            toggle = Toggle()
            toggle.setAccessibleName(name)
            toggle.setToolTip(explain)
            toggle.flipped.connect(lambda on, p=path: self.setting_changed.emit(p, on))
            self._toggles[path] = toggle
            line.addWidget(toggle)
            section.add_layout(line)
            hint_label = Label(explain, tone="muted")
            hint_label.setWordWrap(True)
            section.add(hint_label)
        return section

    def _input_row(self, field: TextInput, path: str) -> QWidget:
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(field, 1)
        save = Button("save", "primary")
        save.clicked.connect(lambda: self.setting_changed.emit(path, field.text()))
        field.returnPressed.connect(lambda: self.setting_changed.emit(path, field.text()))
        line.addWidget(save)
        return holder

    # -- showing the current state ---------------------------------------------------------

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self, load_info: bool = True) -> None:
        for path, toggle in self._toggles.items():
            section, name = path.split(".")
            toggle.set_on(bool(getattr(getattr(self._settings, section), name)))
        self.hotkey_input.setText(self._settings.hotkeys.overlay)
        self.pictures_input.setText(self._settings.storage.pictures_dir)
        if not load_info:
            return
        info = self._info()
        for key, label in self._values.items():
            label.set_verbatim(info.get(key, ""))
        google_on = info.get("google", "") == "connected"
        self.connect_button.setEnabled(not google_on)
        self.disconnect_button.setEnabled(google_on)
        self.remove_key.setEnabled(info.get("ai_key", "") == "saved")
        self.reset_style.setEnabled(info.get("style", "") == "custom")
