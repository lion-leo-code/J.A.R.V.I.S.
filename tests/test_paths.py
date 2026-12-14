from jarvis.core import config, paths


def test_jarvis_home_override(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "home"))
    assert paths.app_data_dir() == tmp_path / "home"
    assert paths.settings_file() == tmp_path / "home" / "settings.json"
    assert paths.database_file().name == "jarvis.db"
    assert paths.log_dir().parent == paths.app_data_dir()


def test_appdata_is_used_without_override(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_HOME", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert paths.app_data_dir() == tmp_path / "jarvis"


def test_ensure_dirs_creates_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "h"))
    paths.ensure_dirs()
    assert paths.log_dir().is_dir()
    assert paths.backup_dir().is_dir()


def test_config_default_path_follows_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    assert config.default_config_path() == tmp_path / "settings.json"