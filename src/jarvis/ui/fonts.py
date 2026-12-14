"""load the bundled fonts and build qfonts from design-token roles.

the bundled files are variable fonts. we set the weight through the font's "wght" axis because
qt's named-style handling of variable fonts differs between families and platforms.
if a bundled font is missing, text falls back to the system font instead of failing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication

from jarvis.ui.font_manifest import EXPECTED_FAMILIES
from jarvis.ui.tokens import TYPE

_log = logging.getLogger("jarvis.ui.fonts")

_ROLE_FAMILY = {"display": TYPE.display, "body": TYPE.body, "data": TYPE.data}
_installed: set[str] | None = None  # every installed family; asking qt for it takes ~3 ms, and fonts are built often
_loaded: dict[Path, tuple[str, ...]] = {}  # qt registers a font file once per process


def fonts_dir() -> Path:
    return Path(__file__).parent / "assets" / "fonts"


@dataclass(frozen=True)
class FontLoadResult:
    families: tuple[str, ...]  # every family provided by the files found
    missing: tuple[str, ...]  # expected families that were not provided
    failed_files: tuple[str, ...]  # files qt refused to load

    @property
    def ok(self) -> bool:
        return not self.missing and not self.failed_files


def load_fonts(directory: Path | None = None) -> FontLoadResult:
    """register every .ttf in the folder with qt. never raises for missing or bad files."""
    if QGuiApplication.instance() is None:
        raise RuntimeError("create a QGuiApplication before loading fonts")
    global _installed
    _installed = None  # the list of installed families is read again after fonts are added
    folder = directory or fonts_dir()
    families: set[str] = set()
    failed: list[str] = []
    files = sorted(folder.glob("*.ttf")) if folder.is_dir() else []
    for path in files:
        if path in _loaded:
            families.update(_loaded[path])
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id < 0:
            failed.append(path.name)
            _log.warning("font file could not be loaded", extra={"file": path.name})
            continue
        provided = tuple(QFontDatabase.applicationFontFamilies(font_id))
        _loaded[path] = provided
        families.update(provided)
    missing = tuple(f for f in EXPECTED_FAMILIES if f not in families)
    if missing:
        _log.warning("bundled fonts missing; using fallback", extra={"missing": ", ".join(missing)})
    return FontLoadResult(tuple(sorted(families)), missing, tuple(failed))


def family_for(role: str, available: set[str] | None = None) -> str:
    """the family for a role ('display', 'body', 'data'), or the fallback if it is not installed."""
    if role not in _ROLE_FAMILY:
        raise ValueError(f"unknown font role: {role}")
    global _installed
    if available is None:
        if _installed is None:
            _installed = set(QFontDatabase.families())
        installed = _installed
    else:
        installed = available
    wanted = _ROLE_FAMILY[role]
    return wanted if wanted in installed else TYPE.fallback


def make_font(role: str, pixel_size: int, weight: int = 400) -> QFont:
    """build a font for a role. weight is 100-900 (400 regular, 500 medium, 700 bold)."""
    if not 100 <= weight <= 900:
        raise ValueError("weight must be between 100 and 900")
    family = family_for(role)
    font = QFont(family)
    font.setPixelSize(pixel_size)
    if family == TYPE.fallback:
        font.setWeight(QFont.Weight(round(weight / 100) * 100))
    else:
        font.setVariableAxis(QFont.Tag("wght"), float(weight))
    return font
