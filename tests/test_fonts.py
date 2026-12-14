import hashlib

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from jarvis.ui import fonts
from jarvis.ui.font_manifest import ASSETS, EXPECTED_FAMILIES
from jarvis.ui.tokens import TYPE

HINT = "run: .\\.venv\\Scripts\\python.exe scripts\\fetch_fonts.py"


@pytest.mark.parametrize("asset", ASSETS, ids=lambda a: a.filename)
def test_bundled_file_exists_and_matches_pinned_checksum(asset):
    path = fonts.fonts_dir() / asset.filename
    assert path.exists(), f"{asset.filename} is missing. {HINT}"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == asset.sha256, (
        f"{asset.filename} does not match its pinned checksum. {HINT} --force"
    )


def test_all_expected_families_load(qapp):
    result = fonts.load_fonts()
    assert result.ok, f"missing={result.missing} failed={result.failed_files}. {HINT}"
    for family in EXPECTED_FAMILIES:
        assert family in result.families


def test_loading_twice_is_safe(qapp):
    first = fonts.load_fonts()
    second = fonts.load_fonts()
    assert first.families == second.families


def test_missing_folder_and_bad_files_do_not_raise(qapp, tmp_path):
    empty = fonts.load_fonts(tmp_path / "does-not-exist")
    assert not empty.ok and set(empty.missing) == set(EXPECTED_FAMILIES)
    (tmp_path / "broken.ttf").write_bytes(b"not a font" * 50)
    broken = fonts.load_fonts(tmp_path)
    assert "broken.ttf" in broken.failed_files and not broken.ok


def test_load_requires_an_application_object(monkeypatch):
    monkeypatch.setattr(fonts.QGuiApplication, "instance", staticmethod(lambda: None))
    with pytest.raises(RuntimeError):
        fonts.load_fonts()


def test_family_for_uses_fallback_when_not_installed():
    assert fonts.family_for("display", available=set()) == TYPE.fallback
    assert fonts.family_for("body", available={"Inter"}) == "Inter"
    with pytest.raises(ValueError):
        fonts.family_for("nonsense", available=set())


def _ink(font) -> int:
    """how much white text a font draws on a black image. bolder weight means more ink."""
    image = QImage(900, 90, QImage.Format.Format_Grayscale8)
    image.fill(0)
    painter = QPainter(image)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(10, 65, "jarvis system online")
    painter.end()
    return sum(bytes(image.constBits()))


@pytest.mark.parametrize("role", ["display", "body", "data"])
def test_weight_axis_changes_the_rendering(qapp, role):
    # measured by ink, not text width: some fonts barely change width between weights
    fonts.load_fonts()
    inks = []
    for weight in (300, 500, 700):
        font = fonts.make_font(role, 40, weight)
        assert font.family() == fonts.family_for(role)
        inks.append(_ink(font))
    assert inks[0] < inks[1] < inks[2]
    assert inks[2] > inks[0] * 1.3  # a real, visible difference


def test_make_font_falls_back_to_system_font_with_weight(qapp, monkeypatch):
    monkeypatch.setattr(fonts, "family_for", lambda role, available=None: TYPE.fallback)
    font = fonts.make_font("body", 14, 700)
    assert font.pixelSize() == 14
    assert font.weight() >= 700


def test_make_font_rejects_bad_weight(qapp):
    with pytest.raises(ValueError):
        fonts.make_font("body", 14, 1200)