"""application start-up: wires config, logging, theme, state and the main window together.

    python -m jarvis                 open jarvis
    python -m jarvis --overlay       start in the compact overlay instead of the full window
    python -m jarvis --mock          open with a sample conversation (no model needed)
    python -m jarvis --selftest      build everything, then exit 0 (headless check)
    python -m jarvis --hardware-check  report which hardware commands work here (changes nothing)
"""

from __future__ import annotations

import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication

from jarvis import __version__
from jarvis.ai.errors import RemoteProviderBlockedError
from jarvis.ai.factory import CloudKeyMissingError, create_provider
from jarvis.ai.provider import AIProvider
from jarvis.ai.types import AUTH, MODEL_MISSING, READY, UNREACHABLE, ProviderStatus
from jarvis.commands.router import normalise
from jarvis.commands.runner import CommandRunner
from jarvis.core import config, logging_setup, paths
from jarvis.core.events import EventBus
from jarvis.core.secrets import (
    GROQ_KEY,
    KeyringStore,
    SecretStore,
    SecretStoreError,
    looks_like_api_key,
)
from jarvis.core.state import AppState, AssistantState, StateChanged
from jarvis.diagnostics.backups import ensure_recent_backup
from jarvis.diagnostics.checks import Env
from jarvis.diagnostics.commands import SelfCommands
from jarvis.google.api import GoogleApi
from jarvis.google.auth import GoogleAuth
from jarvis.google.connector import CONNECT, DISCONNECT, GoogleConnector
from jarvis.maps.geo import Maps
from jarvis.memory.learned import LearnedStore
from jarvis.memory.personal import Personal
from jarvis.memory.personal_commands import PersonalCommands
from jarvis.mock_backend import MockBackend
from jarvis.services.background import Actions, BackgroundService
from jarvis.services.chat_service import ChatService
from jarvis.skills.store import SkillStore
from jarvis.storage import db as database
from jarvis.storage.conversations import ConversationStore
from jarvis.system import memory as memory_use
from jarvis.system import monitor
from jarvis.system.autostart import Autostart
from jarvis.system.hardware import HardwareBackend
from jarvis.system.hardware_check import format_check, run_check
from jarvis.system.hotkey import GlobalHotkey, HotkeyBackend, WindowsHotkey
from jarvis.system.single_instance import SingleInstance
from jarvis.system.windows_hw import WindowsBackend
from jarvis.tools.builtin import register_builtin
from jarvis.tools.diagnose import register_diagnose
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.google import register_google
from jarvis.tools.hardware import register_hardware
from jarvis.tools.maps import register_maps
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.settings import CHANGEABLE, register_settings
from jarvis.tools.skills import register_skills
from jarvis.ui import reactor_awakening
from jarvis.ui.bridge import UiBridge
from jarvis.ui.conversation import Message
from jarvis.ui.icon import make_app_icon, set_taskbar_identity
from jarvis.ui.main_window import MainWindow
from jarvis.ui.memory_page import MemoryPage
from jarvis.ui.mock_data import mock_conversation
from jarvis.ui.mods import ModStore, validate
from jarvis.ui.overlay import OverlayWindow
from jarvis.ui.settings_page import SettingsPage
from jarvis.ui.shortcuts import bind_shortcut
from jarvis.ui.tasks_page import TasksPage
from jarvis.ui.text import ui_text
from jarvis.ui.theme import apply_theme, build_stylesheet
from jarvis.ui.tray import Tray

NOTE_CLOUD_OFF = (
    "the ai is off, so only offline commands work (volume, wifi, bluetooth, apps, screenshots, photos, battery, "
    "media). to turn it on, paste your groq api key here (it starts with gsk_). get a free one at "
    "console.groq.com/keys. jarvis keeps it in the windows credential manager and switches the ai on by itself."
)
NOTE_KEY_SAVED = "groq key saved. the ai is on."
NOTE_KEY_REMOVED = "key removed. the ai is off, and offline commands still work."
STYLE_RESET = re.compile(r"(?:reset|undo|remove|clear) (?:my |the |your )?(?:custom )?(?:style|look|theme|styling)")
SET_PICTURES = re.compile(r"(?:save|store|put|keep) (?:my )?(?:pictures|photos|screenshots|photos and screenshots|pictures and screenshots) (?:in|to|at) (.{3,260})", re.IGNORECASE)
AUTOSTART_ON = re.compile(r"(?:start|launch|run|open) (?:jarvis )?(?:with windows|at startup|on startup|at login|on login|on boot|when i sign in|when windows starts)")
AUTOSTART_OFF = re.compile(r"(?:(?:do not|dont|stop|never) (?:start|starting|launch|launching|run|running|open|opening) (?:jarvis )?(?:with windows|at startup|on startup|at login|on login|on boot)|"
                           r"(?:disable|remove|turn off) (?:jarvis )?(?:from )?(?:startup|autostart|start with windows))")
RAM_ASK = re.compile(r"(?:how much (?:ram|memory)(?: (?:are|do) you (?:using|use|taking))?|(?:ram|memory) (?:usage|use)|what(?:s| is) your (?:ram|memory)(?: usage)?)")
FORGET_KEY = re.compile(r"(?:forget|remove|delete|clear|reset) (?:my |the )?(?:groq )?(?:api )?key")


class _StateBridge(QObject):
    """moves state changes onto the ui thread (events may come from worker threads)."""

    changed = Signal(object)


class Application:
    COMPLETED_PULSE_MS = 700

    def __init__(self, qt_app: QApplication, mock: bool = False, provider: AIProvider | None = None,
                 use_ai: bool = True, hardware: HardwareBackend | None = None,
                 secrets: SecretStore | None = None, safe_mode: bool = False) -> None:
        paths.ensure_dirs()
        self.log = logging_setup.setup_logging(console=False)
        loaded = config.load()
        self.settings = loaded.settings
        if loaded.warning:
            self.log.warning(loaded.warning)

        self.qt_app = qt_app
        qt_app.setApplicationName(ui_text("jarvis"))
        qt_app.setApplicationVersion(__version__)
        self.icon = make_app_icon()
        qt_app.setWindowIcon(self.icon)  # taskbar, title bar and alt-tab
        fonts = apply_theme(qt_app)
        self.safe_mode = safe_mode  # starts with the built-in look only, ignoring any custom style
        self.mods = ModStore(paths.app_data_dir() / "mods")
        self.ui_bridge = UiBridge()
        self._apply_style()
        if not fonts.ok:
            self.log.warning("fonts missing: %s", ", ".join(fonts.missing))

        monitor.prime()
        self.bus = EventBus()
        self.state = AppState(self.bus)
        self.window = MainWindow()
        self.window.set_motion(not self.settings.appearance.reduce_motion)
        self.window.set_reactor_motion(self.reactor_motion)
        self.window.apply_layout(**self.settings.layout.model_dump())
        self.LAYOUT_SAVE_MS = 500
        self._layout_timer = QTimer()
        self._layout_timer.setSingleShot(True)
        self._layout_timer.timeout.connect(self.save_layout)
        self.window.layout_changed.connect(self._schedule_layout_save)
        if mock:
            self.window.conversation.add_messages(mock_conversation())

        self.overlay = OverlayWindow()
        self.overlay.set_reactor_motion(self.reactor_motion)
        self.overlay.dismissed.connect(self._leave_overlay)
        self.overlay.expand_requested.connect(self.dismiss_overlay)
        self.window.overlay_requested.connect(self.show_overlay)
        hotkey = self.settings.hotkeys.overlay
        if not self.window.bind_overlay_hotkey(hotkey):
            self.log.warning("overlay hotkey %r is not a usable key combination", hotkey)
        bind_shortcut(self.overlay, hotkey, self._leave_overlay)
        self.background: BackgroundService | None = None
        self.single_instance: SingleInstance | None = None

        self._mock = MockBackend() if mock else None
        if self._mock is not None:
            self._mock.started.connect(self.window.chat.begin_reply)
            self._mock.chunk.connect(self.window.chat.append_reply)
            self._mock.finished.connect(self._on_reply_finished)
        self.window.chat.message_submitted.connect(self._on_message)

        self._bridge = _StateBridge()
        self._bridge.changed.connect(self.window.show_state, Qt.ConnectionType.QueuedConnection)
        self._bridge.changed.connect(self.overlay.show_state, Qt.ConnectionType.QueuedConnection)
        self._unsubscribe = self.bus.subscribe(
            StateChanged, lambda event: self._bridge.changed.emit(event.new)
        )

        registry = register_builtin(ToolRegistry())
        register_hardware(registry, hardware or WindowsBackend(), self.pictures_dir)
        self.secrets: SecretStore = secrets or KeyringStore()
        self.google = GoogleAuth(self.secrets, paths.google_client_file())
        register_google(registry, GoogleApi(self.google))
        register_maps(registry, Maps())
        self.skills = SkillStore(paths.skills_dir())
        register_skills(registry, self.skills, self.pictures_dir)
        self.google_connector = GoogleConnector(self.google)
        env = Env(paths.database_file(), paths.backup_dir(), config.default_config_path(), paths.log_dir(),
                  self.pictures_dir, lambda: self.settings, self.secrets,
                  lambda: self.chat_service.status if self.chat_service is not None else None, self.google)
        register_diagnose(registry, env)
        register_settings(registry, self, self.ui_bridge.call)
        self.self_care = SelfCommands(
            env, lambda: self._db.connection if self._db is not None else None,
            lambda: self.chat_service is not None and self.chat_service.busy, self.new_chat)
        self.tools = ToolExecutor(registry)
        self.commands = CommandRunner(self.tools)
        self.chat_service: ChatService | None = None
        self._provider: AIProvider | None = None
        self._db = None
        self.personal: Personal | None = None
        self.personal_commands: PersonalCommands | None = None

        self._install_settings()
        self.state.set(AssistantState.INITIALISING)
        self.state.set(AssistantState.IDLE)
        if not mock and use_ai:
            self._start_ai(provider)
        self.log.info("jarvis %s started", __version__)

    # -- the assistant ----------------------------------------------------------------

    def _start_ai(self, provider: AIProvider | None) -> None:
        """connect the chat to saved conversations, offline commands and (if allowed) an ai model."""
        ai = self.settings.ai
        note = ""  # why there is no ai model, shown to the user
        label = None
        try:
            self._provider = provider or create_provider(self.settings, secrets=self.secrets)
        except RemoteProviderBlockedError:
            self.log.warning("remote provider blocked: cloud providers are off")
            note = NOTE_CLOUD_OFF
            label = ("ai is off", "muted")
        except CloudKeyMissingError as exc:
            self.log.warning("cloud api key missing: %s", exc.detail)
            note = exc.user_message
            label = ("no api key", "error")
        try:
            self._db = database.open_database(paths.database_file(), paths.backup_dir())
            store = ConversationStore(self._db.connection)
        except Exception as exc:  # noqa: BLE001 - a broken data file must not stop jarvis opening
            self.log.error("could not open the database: %s", exc.__class__.__name__)
            self.window.chat.system_note("the data file could not be opened, so chats will not be saved or sent.")
            return
        if self._db.warning:
            self.window.chat.system_note(self._db.warning)
        self.personal = Personal(self._db.connection)
        self.personal_commands = PersonalCommands(self.personal)
        self._install_pages(LearnedStore(self._db.connection))
        try:
            ensure_recent_backup(self._db.connection, paths.backup_dir())  # one automatic copy a day
        except (OSError, sqlite3.Error) as exc:
            self.log.warning("automatic backup failed: %s", exc.__class__.__name__)
        service = ChatService(self._provider, store, self.state, ai, self.log, commands=self.commands,
                              unavailable_note=note, tools=self.tools, learned=LearnedStore(self._db.connection),
                              personal=self.personal)
        self.chat_service = service
        chat = self.window.chat
        service.reply_started.connect(lambda: (chat.begin_reply(waiting=True), chat.set_busy(True, stoppable=True)))
        service.reply_chunk.connect(chat.append_reply)
        service.reply_finished.connect(self._on_service_finished)
        service.reply_failed.connect(self._on_service_failed)
        service.notice.connect(chat.system_note)
        service.status_changed.connect(self._on_provider_status)
        service.usage_changed.connect(self.window.show_usage)
        service.warming_changed.connect(self._on_warming)
        service.model_changed.connect(lambda _m: self._show_model_label())
        chat.stop_requested.connect(service.cancel)
        service.approval_requested.connect(chat.ask_approval)
        self.google_connector.finished.connect(chat.system_note)
        chat.approval_answered.connect(service.answer_approval)
        chat.new_chat_requested.connect(self.new_chat)
        label = label or (self._model_label(), "muted")
        self.window.show_model(*label)
        for stored in service.load_latest():
            role = stored.role if stored.role in ("user", "assistant", "system") else "system"
            chat.conversation.add_message(Message(role, stored.content, datetime.fromtimestamp(stored.created_at)))
        if note:
            chat.system_note(note)
        service.start()

    def _on_service_finished(self, how: str) -> None:
        chat = self.window.chat
        chat.set_busy(False)
        if how == "cancelled":
            chat.cancel_reply()
        else:
            chat.end_reply()

    def _on_service_failed(self, note: str) -> None:
        chat = self.window.chat
        chat.set_busy(False)
        chat.fail_reply(note)

    def _on_provider_status(self, status: ProviderStatus) -> None:
        if self._provider is None:
            return
        model = self._model_label()
        offline = "cloud unreachable" if self.settings.ai.provider == "cloud" else "ollama offline"
        text, tone = {
            READY: (model, "success"),
            UNREACHABLE: (offline, "error"),
            MODEL_MISSING: (f"{model} missing", "error"),
            AUTH: ("key rejected", "error"),
        }.get(status.state, ("unavailable", "error"))
        self.window.show_model(text, tone)

    def _on_warming(self, warming: bool) -> None:
        if warming:
            self.window.show_model(f"{self._model_label()} (loading)", "muted")
        elif self.chat_service is not None and self.chat_service.status is not None:
            self._on_provider_status(self.chat_service.status)

    def pictures_dir(self) -> Path:
        chosen = self.settings.storage.pictures_dir.strip()
        return Path(chosen).expanduser() if chosen else paths.screenshots_dir()

    def _set_pictures_dir(self, text: str) -> None:
        self.window.chat.system_note(self._apply_pictures_dir(text))

    # -- jarvis changing itself: the editor the settings tools use (always called on the ui thread) ----

    def _apply_style(self) -> None:
        extra = "" if self.safe_mode else self.mods.current()
        self.qt_app.setStyleSheet(build_stylesheet() + ("\n" + extra if extra.strip() else ""))

    def list_settings(self, paths_: list[str]) -> dict[str, str]:
        out = {}
        for path in paths_:
            section, _, attr = path.partition(".")
            out[path] = str(getattr(getattr(self.settings, section), attr)).lower()
        return out

    def change_setting(self, path: str, value) -> str:
        if path not in CHANGEABLE:
            return "i cannot change that setting."
        note = self.apply_setting(path, value)
        if hasattr(self, "settings_page"):
            self.settings_page.refresh()
        return note

    def current_style(self) -> str:
        return self.mods.current()

    def set_style(self, css: str) -> str:
        reason = validate(css)
        if reason:
            return reason
        self.mods.save(css)
        self._apply_style()
        return "the new look is on. say reset style to go back to the built-in look."

    def reset_style(self) -> str:
        changed = self.mods.reset()
        self._apply_style()
        return "back to the built-in look." if changed else "there is no custom style to reset."

    def _apply_pictures_dir(self, text: str) -> str:
        """change the photo folder. returns a lowercase note saying what happened."""
        if not text.strip():
            self.settings.storage.pictures_dir = ""
            self._save_settings()
            return f"photos and screenshots will be saved in {paths.screenshots_dir()}"
        target = Path(text.strip().strip("\"'")).expanduser()
        if not target.is_absolute():
            return "give the full folder path, for example: save pictures in c:\\users\\you\\pictures"
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError:
            return "that folder could not be created or opened."
        self.settings.storage.pictures_dir = str(target)
        self._save_settings()
        return f"photos and screenshots will be saved in {target}"

    def _model_label(self) -> str:
        """the model name, marked when it runs in the cloud so the user always knows where data goes."""
        ai = self.settings.ai
        model = self.chat_service.model if self.chat_service is not None else ai.active_model
        return f"{model} (cloud)" if ai.provider == "cloud" else model

    def _show_model_label(self) -> None:
        status = self.chat_service.status if self.chat_service is not None else None
        tone = "success" if status is not None and status.state == READY else "muted"
        self.window.show_model(self._model_label(), tone)

    # -- turning the ai on and off from the chat -------------------------------------------------

    def _save_key(self, key: str) -> None:
        chat = self.window.chat
        try:
            self.secrets.set(GROQ_KEY, key)
        except SecretStoreError as exc:
            chat.system_note(exc.user_message)
            return
        # pasting a key is the user's consent to use the cloud model
        self.settings.ai.provider = "cloud"
        self.settings.privacy.allow_cloud_providers = True
        self._save_settings()
        try:
            provider = create_provider(self.settings, secrets=self.secrets)
        except (RemoteProviderBlockedError, CloudKeyMissingError) as exc:
            self.log.error("could not start the ai after saving a key: %s", exc.__class__.__name__)
            chat.system_note("the key was saved, but the ai could not start. restart jarvis and try again.")
            return
        self._provider = provider
        self.chat_service.set_provider(provider)
        self.window.show_model(self._model_label(), "muted")
        chat.system_note(NOTE_KEY_SAVED)

    def _forget_key(self) -> None:
        self.secrets.delete(GROQ_KEY)
        self.settings.privacy.allow_cloud_providers = False
        self._save_settings()
        self._provider = None
        self.chat_service.set_provider(None, NOTE_CLOUD_OFF)
        self.window.show_model("ai is off", "muted")
        self.window.chat.system_note(NOTE_KEY_REMOVED)

    def _save_settings(self) -> None:
        try:
            config.save(self.settings)
        except OSError as exc:
            self.log.warning("could not save settings: %s", exc.__class__.__name__)

    def new_chat(self) -> None:
        if self.chat_service is not None and self.chat_service.new_conversation():
            self.window.chat.clear_conversation()

    def _on_message(self, text: str) -> None:
        if self.chat_service is not None:
            if self.personal is not None and not looks_like_api_key(text):
                try:
                    text = self.personal.shortcuts.expand(text)  # a saved shortcut stands for its command
                except Exception:  # noqa: BLE001 - a locked data file must not stop the chat
                    self.log.warning("could not read shortcuts")
            if looks_like_api_key(text):  # never stored as a message, never logged
                self._save_key(text.strip())
            elif self.personal_commands is not None and (reply := self.personal_commands.handle(text)) is not None or (reply := self.self_care.handle(text)) is not None:
                self.window.chat.system_note(reply)
            elif STYLE_RESET.fullmatch(normalise(text)):
                self.window.chat.system_note(self.reset_style())
            elif AUTOSTART_ON.fullmatch(normalise(text)):
                self.window.chat.system_note(self.set_autostart(True))
            elif AUTOSTART_OFF.fullmatch(normalise(text)):
                self.window.chat.system_note(self.set_autostart(False))
            elif RAM_ASK.fullmatch(normalise(text)):
                self.window.chat.system_note(self.memory_note())
            elif CONNECT.fullmatch(normalise(text)):
                self.window.chat.system_note(self.google_connector.connect_google() or "")
            elif DISCONNECT.fullmatch(normalise(text)):
                self.window.chat.system_note(self.google_connector.disconnect_google())
            elif FORGET_KEY.fullmatch(normalise(text)):
                self._forget_key()
            elif (m := SET_PICTURES.fullmatch(text.strip())):
                self._set_pictures_dir(m.group(1))
            else:
                self.chat_service.submit(text)
            return
        if self._mock is None:
            self.window.chat.system_note("no model is connected yet. the ai provider arrives in phase 5")
            return
        self.state.set(AssistantState.THINKING)
        self.window.chat.set_busy(True)
        self._mock.reply(text)

    def _on_reply_finished(self) -> None:
        self.state.set(AssistantState.COMPLETED)
        self.window.chat.end_reply()
        QTimer.singleShot(self.COMPLETED_PULSE_MS, self._back_to_idle)

    def _back_to_idle(self) -> None:
        if self.state.state is AssistantState.COMPLETED:
            self.state.set(AssistantState.IDLE)
        self.window.chat.set_busy(False)

    # -- remembering the layout -------------------------------------------------

    def _schedule_layout_save(self) -> None:
        self._layout_timer.start(self.LAYOUT_SAVE_MS)  # a drag fires many moves; save once

    def save_layout(self) -> None:
        self._layout_timer.stop()
        state = self.window.layout_state()
        for name, value in state.items():
            setattr(self.settings.layout, name, value)
        try:
            config.save(self.settings)
        except OSError as exc:
            self.log.warning("could not save the layout: %s", exc.__class__.__name__)

    # -- the two window modes ----------------------------------------------------
    # the chat page lives in the full window or in the overlay, never both.

    @property
    def overlay_active(self) -> bool:
        return self.overlay.hosting

    def show_overlay(self) -> None:
        if self.overlay.hosting:
            return
        self.overlay.host(self.window.release_page("chat"))
        self.window.hide()
        self.overlay.present()

    def dismiss_overlay(self, show_main: bool = True) -> None:
        """back to the full window. (once the tray exists, escape will hide to the tray.)"""
        if not self.overlay.hosting:
            return
        self.window.set_page("chat", self.overlay.release())
        self.overlay.hide()
        if show_main:
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()
            if self.window.current_page == "chat":
                self.window.chat.focus_input()

    @property
    def reactor_motion(self) -> bool:
        """the reactors animate unless motion is reduced or decorative animation is off."""
        appearance = self.settings.appearance
        return not appearance.reduce_motion and appearance.decorative_animation

    def should_play_awakening(self, real_launch: bool = True) -> bool:
        return reactor_awakening.should_play(
            play_awakening=self.settings.startup.play_awakening,
            reduce_motion=self.settings.appearance.reduce_motion,
            decorative_animation=self.settings.appearance.decorative_animation,
            real_launch=real_launch,
        )

    def play_awakening(self) -> bool:
        """the gold awakening over the main window; only ever called for a real launch."""
        return self.should_play_awakening() and self.window.play_startup()

    def _leave_overlay(self) -> None:
        """escape or the hotkey inside the overlay: back to the tray if there is one, else to the window."""
        if self.background is not None and self.background.tray is not None:
            self.hide_to_tray()
        else:
            self.dismiss_overlay()

    def hide_to_tray(self) -> None:
        self.dismiss_overlay(show_main=False)
        self.window.hide()

    def toggle_overlay(self) -> None:
        """the global hotkey: pop the compact overlay up from anywhere, or put it away."""
        if self.overlay.hosting:
            self._leave_overlay()
        else:
            self.show_overlay()

    def show_main(self) -> None:
        if self.overlay.hosting:
            self.dismiss_overlay(show_main=True)
            return
        self.window.show()
        self.window.setWindowState(self.window.windowState() & ~Qt.WindowState.WindowMinimized)
        self.window.raise_()
        self.window.activateWindow()
        if self.window.current_page == "chat":
            self.window.chat.focus_input()

    def quit(self) -> None:
        self.window.close_to_tray = False
        self.qt_app.quit()

    def enable_background(self, tray: Tray | None = None, hotkey_backend: HotkeyBackend | None = None,
                          autostart: Autostart | None = None, trimmer=None,
                          copilot_backend: HotkeyBackend | None = None) -> list[str]:
        """tray icon, global hotkey and small-footprint mode. the pieces can be replaced (tests do).
        without a tray icon the window is never hidden by its close button, so jarvis cannot get lost."""
        if self.background is not None:
            return []
        if tray is None and Tray.available():
            tray = Tray()
        if hotkey_backend is None:
            hotkey_backend = WindowsHotkey(self.qt_app)
        if copilot_backend is None:
            copilot_backend = WindowsHotkey(self.qt_app, WindowsHotkey.COPILOT_ID)
        autostart = autostart or Autostart()
        actions = Actions(self.show_main, self.show_overlay, self.toggle_overlay, self.quit, self._autostart_changed)
        self.background = BackgroundService(actions, tray, GlobalHotkey(hotkey_backend), autostart,
                                            trimmer or memory_use.trim, self.settings.performance.low_memory,
                                            copilot=GlobalHotkey(copilot_backend))
        self.background.watch(self.window)
        self.background.watch(self.overlay)
        self._bridge.changed.connect(self.background.show_state, Qt.ConnectionType.QueuedConnection)
        if tray is not None:
            self.qt_app.setQuitOnLastWindowClosed(False)
            self.window.close_to_tray = self.settings.startup.close_to_tray
        notes = self.background.start(self.settings.hotkeys.overlay, self.settings.hotkeys.global_overlay,
                                      self.settings.hotkeys.copilot_key)
        self.settings.startup.start_with_windows = autostart.enabled()
        for note in notes:
            self.window.chat.system_note(note)
        return notes

    def _autostart_changed(self, enabled: bool) -> None:
        self.settings.startup.start_with_windows = enabled
        self._save_settings()

    def set_autostart(self, enabled: bool) -> str:
        if self.background is None:
            return "start with windows is only available once jarvis runs in the background."
        try:
            self.background._autostart.set(enabled)
        except OSError:
            return "windows did not allow that change."
        if self.background.tray is not None:
            self.background.tray.set_autostart(enabled)
        self._autostart_changed(enabled)
        return "jarvis will start with windows, quietly in the tray." if enabled else "jarvis will no longer start with windows."

    # -- memory, tasks and settings pages ---------------------------------------------------

    def _install_pages(self, learned: LearnedStore) -> None:
        if self.personal is None:
            return
        self.window.set_page("memory", MemoryPage(self.personal, learned))
        self.window.set_page("tasks", TasksPage(self.personal.tasks))

    def _install_settings(self) -> None:
        self.settings_page = SettingsPage(self.settings, self._settings_info)
        self.settings_page.setting_changed.connect(self._on_setting_changed)
        self.settings_page.action_requested.connect(self._on_settings_action)
        self.window.set_page("settings", self.settings_page)

    def _settings_info(self) -> dict[str, str]:
        try:
            key_saved = bool(self.secrets.get(GROQ_KEY))
        except Exception:  # noqa: BLE001 - an unreadable credential store just shows as not saved
            key_saved = False
        try:
            google_on = self.google.connected()
        except Exception:  # noqa: BLE001
            google_on = False
        return {
            "model": self._model_label() if self.chat_service is not None else "none",
            "ai_key": "saved" if key_saved else "not saved",
            "google": "connected" if google_on else "not connected",
            "ram": f"{memory_use.rss_mb():.0f} mb",
            "data_folder": str(paths.app_data_dir()),
            "version": __version__,
            "style": "custom" if self.mods.active else "built-in",
        }

    def _on_setting_changed(self, path: str, value: object) -> None:
        note = self.apply_setting(path, value)
        self.settings_page.refresh()
        self.settings_page.say(note)

    def apply_setting(self, path: str, value: object) -> str:
        """change one setting, save it and apply it at once where that is possible.
        returns a short lowercase note for the user."""
        section_name, _, attr = path.partition(".")
        section = getattr(self.settings, section_name, None)
        if section is None or attr not in type(section).model_fields:
            return "that setting does not exist."
        if path == "storage.pictures_dir":
            return self._apply_pictures_dir(str(value))
        old = getattr(section, attr)
        try:
            setattr(section, attr, value)  # validated by the settings model
        except ValueError as exc:
            setattr(section, attr, old)
            return str(exc).splitlines()[-1][:120].lower() if str(exc) else "that value is not allowed."
        self._save_settings()
        if path == "startup.start_with_windows":
            setattr(section, attr, old)  # set_autostart records the result itself
            return self.set_autostart(bool(value))
        if path == "startup.close_to_tray":
            self.window.close_to_tray = bool(value) and self.background is not None and self.background.tray is not None
            return "the close button now hides jarvis to the tray." if value else "the close button now quits jarvis."
        if path == "performance.low_memory":
            if self.background is not None:
                self.background.low_memory = bool(value)
            return "low memory mode is on." if value else "low memory mode is off."
        if path in ("appearance.reduce_motion", "appearance.decorative_animation"):
            self.window.set_motion(not self.settings.appearance.reduce_motion)
            self.window.set_reactor_motion(self.reactor_motion)
            self.overlay.set_reactor_motion(self.reactor_motion)
            return "saved."
        if path == "privacy.allow_cloud_providers":
            return self._apply_cloud_permission(bool(value))
        if path == "hotkeys.copilot_key":
            if self.background is None:
                return "saved. it applies the next time jarvis starts."
            notes = self.background.set_copilot(bool(value))
            if notes:
                setattr(section, attr, False)  # windows refused it, so do not claim it is on
                self._save_settings()
                return notes[0]
            return "the copilot key now opens jarvis." if value else "the copilot key is released."
        if path in ("hotkeys.overlay", "hotkeys.global_overlay"):
            return self._rebind_hotkey()
        return "saved."

    def _apply_cloud_permission(self, allowed: bool) -> str:
        if self.chat_service is None:
            return "saved."
        if not allowed:
            self._provider = None
            self.chat_service.set_provider(None, NOTE_CLOUD_OFF)
            self.window.show_model("ai is off", "muted")
            return "the cloud ai is off. nothing is sent anywhere."
        try:
            provider = create_provider(self.settings, secrets=self.secrets)
        except (RemoteProviderBlockedError, CloudKeyMissingError):
            self.settings.privacy.allow_cloud_providers = False
            self._save_settings()
            return "there is no groq key yet. paste your key into the chat first."
        self._provider = provider
        self.chat_service.set_provider(provider)
        self.window.show_model(self._model_label(), "muted")
        return "the cloud ai is on."

    def _rebind_hotkey(self) -> str:
        if self.background is None:
            return "saved. it applies the next time jarvis starts."
        notes = self.background.rebind_hotkey(self.settings.hotkeys.overlay, self.settings.hotkeys.global_overlay)
        return notes[0] if notes else "saved. the overlay hotkey was updated; the in-window shortcut changes after a restart."

    def _on_settings_action(self, action: str) -> None:
        page = self.settings_page
        if action == "remove_key":
            if self.chat_service is not None:
                self._forget_key()
            else:
                self.secrets.delete(GROQ_KEY)
            note = NOTE_KEY_REMOVED
        elif action == "connect_google":
            note = self.google_connector.connect_google() or "check your browser to finish signing in."
        elif action == "disconnect_google":
            note = self.google_connector.disconnect_google()
        elif action == "reset_style":
            note = self.reset_style()
        elif action == "diagnostics":
            note = self.self_care.handle("run diagnostics") or "diagnostics are not available."
        elif action == "backup":
            note = self.self_care.handle("back up now") or "backups are not available."
        else:
            note = "that action does not exist."
        page.refresh()
        page.say(note)

    def memory_note(self) -> str:
        mb = memory_use.rss_mb()
        mode = "low memory mode is on" if self.settings.performance.low_memory else "low memory mode is off"
        return f"jarvis is using {mb:.0f} mb of ram right now. {mode}: it gives memory back whenever no window is open."

    def show(self, overlay: bool = False, startup: bool = False, background: bool = False) -> None:
        """show jarvis. `startup=True` marks a real launch, which plays the awakening;
        opening the overlay, or showing the window again later, never does. `background=True` starts
        quietly in the tray (only when a tray icon exists, or jarvis could not be found again)."""
        if background and self.background is not None and self.background.tray is not None:
            self.log.info("started in the background")
            return
        if overlay:
            self.show_overlay()
            return
        self.window.show()
        if startup:
            self.play_awakening()

    def shutdown(self) -> None:
        if self.background is not None:
            self.background.stop()
        if self.single_instance is not None:
            self.single_instance.release()
        self.dismiss_overlay(show_main=False)
        if self._layout_timer.isActive():
            self.save_layout()  # do not lose a change made just before closing
        self.google_connector.stop()
        self.google_connector.blockSignals(True)
        if self.chat_service is not None:
            self.chat_service.stop()
            self.chat_service.blockSignals(True)  # late results must not touch a closing window
        self.state.set(AssistantState.OFFLINE)
        self._unsubscribe()
        if self._provider is not None:
            self._provider.close()
        if self._db is not None:
            self._db.connection.close()  # release the file on windows
        self.log.info("jarvis stopped")
        logging_setup.shutdown_logging()


def run(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    selftest = "--selftest" in args
    mock = "--mock" in args
    overlay = "--overlay" in args
    if "--hardware-check" in args:  # read-only: reports which hardware commands work on this computer
        print(format_check(run_check(WindowsBackend())))
        return 0
    background = "--background" in args
    set_taskbar_identity()  # the taskbar shows the jarvis icon, not python's
    qt_app = QApplication.instance() or QApplication(sys.argv[:1])
    holder: list[Application] = []
    single = None
    if not (selftest or mock or "--allow-multiple" in args):  # a second launch just shows the first
        single = SingleInstance(lambda: holder[0].show_main() if holder else None)
        if not single.claim():
            return 0
    app = Application(qt_app, mock=mock, use_ai=not selftest, safe_mode="--safe-mode" in args)
    holder.append(app)
    app.single_instance = single
    try:
        if not (selftest or mock):
            app.enable_background()
        app.show(overlay=overlay, startup=not selftest and not background, background=background)
        if selftest:
            qt_app.processEvents()
            return 0
        return qt_app.exec()
    finally:
        app.shutdown()
