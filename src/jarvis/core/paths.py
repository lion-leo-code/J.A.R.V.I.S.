"""where jarvis keeps its files. user data lives outside the install folder and the repo.

JARVIS_HOME overrides the location (used by tests and for portable dev runs).
"""

from __future__ import annotations

import os
from pathlib import Path


def app_data_dir() -> Path:
    override = os.environ.get("JARVIS_HOME")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "jarvis"


def settings_file() -> Path:
    return app_data_dir() / "settings.json"


def database_file() -> Path:
    return app_data_dir() / "jarvis.db"


def log_dir() -> Path:
    return app_data_dir() / "logs"


def backup_dir() -> Path:
    return app_data_dir() / "backups"


def skills_dir() -> Path:
    """skills jarvis wrote for itself (python files, every version kept)."""
    return app_data_dir() / "skills"


def google_client_file() -> Path:
    """the oauth client json the user downloads from google cloud (it holds no user data or tokens)."""
    return app_data_dir() / "google_client.json"


def screenshots_dir() -> Path:
    r"""the default place for photos and screenshots: Documents\Pictures, or inside the jarvis data folder
    when JARVIS_HOME is set (tests). the user can choose another folder with `storage.pictures_dir`."""
    if os.environ.get("JARVIS_HOME"):
        return app_data_dir() / "screenshots"
    return Path.home() / "Documents" / "Pictures"


def ensure_dirs() -> None:
    for folder in (app_data_dir(), log_dir(), backup_dir()):
        folder.mkdir(parents=True, exist_ok=True)
