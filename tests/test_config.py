import json

import pytest
from pydantic import ValidationError

from jarvis.core import config


def test_defaults_when_file_missing(tmp_path):
    result = config.load(tmp_path / "settings.json")
    assert result.warning is None
    s = result.settings
    assert s.hotkeys.overlay == "ctrl+space"
    assert s.startup.play_awakening is True
    assert s.privacy.allow_cloud_providers is False
    assert s.sound.enabled is False


def test_save_and_reload_roundtrip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    s = config.Settings()
    s.startup.play_awakening = False
    s.ai.model = "llama3.2:1b"
    config.save(s, path)
    assert not path.with_name("settings.json.tmp").exists()
    loaded = config.load(path).settings
    assert loaded.startup.play_awakening is False
    assert loaded.ai.model == "llama3.2:1b"


def test_corrupt_file_is_backed_up_not_deleted(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{ not json", encoding="utf-8")
    result = config.load(path)
    assert result.warning
    assert result.settings == config.Settings()
    assert result.backup_path and result.backup_path.read_text(encoding="utf-8") == "{ not json"
    assert not path.exists()


def test_invalid_value_falls_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ai": {"timeout_seconds": -5}}), encoding="utf-8")
    result = config.load(path)
    assert result.warning
    assert result.backup_path is not None


def test_unknown_keys_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"future": 1, "sound": {"enabled": True, "x": 2}}), encoding="utf-8")
    result = config.load(path)
    assert result.warning is None
    assert result.settings.sound.enabled is True


def test_non_object_json_is_rejected(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert config.load(path).warning


def test_hotkey_is_normalised_and_validated():
    assert config.Hotkeys(overlay="Ctrl + SPACE").overlay == "ctrl+space"
    with pytest.raises(ValidationError):
        config.Hotkeys(overlay="space")


def test_url_validation_and_trailing_slash():
    assert config.AI(ollama_url="http://localhost:11434/").ollama_url == "http://localhost:11434"
    with pytest.raises(ValidationError):
        config.AI(ollama_url="localhost:11434")


def test_assignment_is_validated():
    s = config.Settings()
    with pytest.raises(ValidationError):
        s.ai.timeout_seconds = 0


def test_layout_defaults_and_roundtrip(tmp_path):
    from jarvis.core.config import Settings

    settings = Settings()
    assert settings.layout.nav_visible and settings.layout.system_visible
    settings.layout.nav_visible = False
    settings.layout.nav_width = 300
    path = tmp_path / "settings.json"
    config.save(settings, path)
    reloaded = config.load(path).settings
    assert reloaded.layout.nav_visible is False and reloaded.layout.nav_width == 300


def test_layout_widths_are_clamped_not_rejected(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"layout": {"nav_width": 5000, "system_width": 1}, "appearance": {"reduce_motion": true}}')
    result = config.load(path)
    assert result.warning is None
    assert result.settings.layout.nav_width == 400 and result.settings.layout.system_width == 220
    assert result.settings.appearance.reduce_motion is True  # other settings survive


def test_old_file_without_layout_still_loads(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"sound": {"enabled": true}}')
    result = config.load(path)
    assert result.warning is None and result.settings.layout.nav_width == 220