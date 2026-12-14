"""persistent settings: one validated model, one json file, atomic saves.

a missing file gives defaults. a corrupt or invalid file is renamed aside (never deleted) and
defaults are used, with a warning the caller can show to the user.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from jarvis.core import paths

SCHEMA_VERSION = 1


class _Section(BaseModel):
    # unknown keys are ignored so a newer config file does not break an older build
    model_config = ConfigDict(extra="ignore", validate_assignment=True)


class Appearance(_Section):
    reduce_motion: bool = False
    decorative_animation: bool = True


class Startup(_Section):
    play_awakening: bool = True
    start_with_windows: bool = False
    ambient_reactor: bool = False
    close_to_tray: bool = True  # closing the window keeps jarvis in the tray; quit is in the tray menu


class Performance(_Section):
    low_memory: bool = True  # give memory back whenever no window is showing


class Hotkeys(_Section):
    overlay: str = "ctrl+space"
    global_overlay: bool = True  # also work while another program has focus
    copilot_key: bool = False  # the copilot key (win+shift+f23) opens jarvis; windows may refuse it

    @field_validator("overlay")
    @classmethod
    def _normalise(cls, value: str) -> str:
        parts = [p.strip().lower() for p in value.split("+") if p.strip()]
        if len(parts) < 2:
            raise ValueError("hotkey needs at least one modifier and one key, e.g. ctrl+space")
        return "+".join(parts)


DEMANDING_START = ("write ", "draft ", "explain in detail", "analyze ", "analyse ", "compare ", "debug ", "solve ",
                   "prove ", "plan ", "summarize ", "summarise ", "translate ", "create a ", "design ")


def looks_demanding(text: str) -> bool:
    """a cheap guess that a request needs the stronger model: long, code, or an obvious heavy verb."""
    t = text.strip().lower()
    return len(t) > 500 or "```" in t or t.startswith(DEMANDING_START) or "step by step" in t


class AI(_Section):
    provider: Literal["ollama", "cloud"] = "cloud"  # groq by default; ollama stays available but is off
    ollama_url: str = "http://127.0.0.1:11434"
    model: str = "llama3.2:3b"
    warm_up: bool = True  # load the local model into memory at start, so the first reply is not slow
    keep_alive: str = "30m"  # how long ollama keeps the model in memory after the last reply
    # the optional cloud provider (any openai-style service). the key is read from an environment
    # variable, never stored here. it is used only if privacy.allow_cloud_providers is on.
    cloud_url: str = "https://api.groq.com/openai/v1"
    cloud_model: str = "openai/gpt-oss-20b"  # fast and free on groq; llama-3.1-8b-instant is now enterprise-only
    cloud_key_env: str = "GROQ_API_KEY"  # fallback when no key was saved in the credential manager
    # automatic model switching (same provider, so nothing new leaves the computer):
    cloud_fallback_models: list[str] = ["openai/gpt-oss-120b"]  # tried in order if the main model is rate limited
    smart_routing: bool = True  # long or demanding requests go straight to the stronger model
    cloud_smart_model: str = "openai/gpt-oss-120b"
    timeout_seconds: float = Field(default=120.0, gt=0, le=1800)
    context_tokens: int = Field(default=4096, ge=512, le=131072)  # the context window asked of the model
    reply_reserve_tokens: int = Field(default=512, ge=64, le=8192)  # room kept free for the answer

    def model_chain(self, text: str = "") -> list[str]:
        """the models to try for this message, best first. only the first is used unless it fails."""
        if self.provider != "cloud":
            return [self.model]
        chain = [self.cloud_model, *self.cloud_fallback_models]
        if self.smart_routing and looks_demanding(text):
            chain = [self.cloud_smart_model, *chain]
        return list(dict.fromkeys(m for m in chain if m))

    @property
    def active_model(self) -> str:
        return self.cloud_model if self.provider == "cloud" else self.model

    @field_validator("ollama_url", "cloud_url")
    @classmethod
    def _url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return value.rstrip("/")


class Storage(_Section):
    pictures_dir: str = ""  # where photos and screenshots are saved; empty means ~/Documents/Pictures


class Privacy(_Section):
    # cloud use is off until the user turns it on; there is no silent fallback to a cloud provider
    allow_cloud_providers: bool = False
    memory_enabled: bool = True


NAV_WIDTH_RANGE = (160, 400)
SYSTEM_WIDTH_RANGE = (220, 480)


def _clamp(value: int, low_high: tuple[int, int]) -> int:
    low, high = low_high
    return max(low, min(high, value))


class Layout(_Section):
    """which side panels are shown and how wide they are. widths are clamped, not rejected,
    so a hand-edited file never resets the rest of the settings."""

    nav_visible: bool = True
    system_visible: bool = True
    nav_width: int = 220
    system_width: int = 280

    @field_validator("nav_width")
    @classmethod
    def _nav(cls, value: int) -> int:
        return _clamp(value, NAV_WIDTH_RANGE)

    @field_validator("system_width")
    @classmethod
    def _system(cls, value: int) -> int:
        return _clamp(value, SYSTEM_WIDTH_RANGE)


class Sound(_Section):
    enabled: bool = False


class Settings(_Section):
    schema_version: int = SCHEMA_VERSION
    appearance: Appearance = Field(default_factory=Appearance)
    startup: Startup = Field(default_factory=Startup)
    performance: Performance = Field(default_factory=Performance)
    hotkeys: Hotkeys = Field(default_factory=Hotkeys)
    ai: AI = Field(default_factory=AI)
    privacy: Privacy = Field(default_factory=Privacy)
    storage: Storage = Field(default_factory=Storage)
    sound: Sound = Field(default_factory=Sound)
    layout: Layout = Field(default_factory=Layout)


@dataclass(frozen=True)
class LoadResult:
    settings: Settings
    warning: str | None = None  # set when defaults replaced a bad file
    backup_path: Path | None = None


SETTINGS_BACKUP_SECONDS = 12 * 3600


def default_config_path() -> Path:
    return paths.settings_file()


def load(path: Path | None = None) -> LoadResult:
    path = path or default_config_path()
    if not path.exists():
        return LoadResult(Settings())
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("settings file is not a json object")
        return LoadResult(Settings.model_validate(raw))
    except (OSError, ValueError, ValidationError) as exc:
        backup = path.with_name(f"{path.stem}.corrupt-{int(time.time())}{path.suffix}")
        try:
            path.replace(backup)
        except OSError:
            backup = None
        reason = exc.__class__.__name__
        return LoadResult(
            Settings(),
            warning=f"settings could not be read ({reason}); defaults are in use",
            backup_path=backup,
        )


def save(settings: Settings, path: Path | None = None) -> Path:
    """write atomically: temp file in the same folder, then replace."""
    path = path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    keep = path.with_name(path.name + ".bak")
    if path.exists() and (not keep.exists() or time.time() - keep.stat().st_mtime > SETTINGS_BACKUP_SECONDS):
        with contextlib.suppress(OSError):  # an older good copy, so a bad change can be undone
            shutil.copy2(path, keep)
    os.replace(tmp, path)
    return path
