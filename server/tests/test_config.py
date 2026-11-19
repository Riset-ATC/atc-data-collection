from app.config import Settings


def test_defaults_derive_paths_from_data_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("ATC_RECORDINGS_DIR", raising=False)
    monkeypatch.delenv("ATC_DB_PATH", raising=False)
    monkeypatch.setenv("ATC_DATA_DIR", str(tmp_path))
    s = Settings(_env_file=None)
    assert s.resolved_recordings_dir == tmp_path / "recordings"
    assert s.resolved_db_path == tmp_path / "data" / "atc.sqlite3"
    assert s.stations == ["meja1", "meja2"]


def test_explicit_paths_and_stations(monkeypatch, tmp_path):
    rec = tmp_path / "recordings"  # path absolut (portabel Windows/Fedora)
    monkeypatch.setenv("ATC_RECORDINGS_DIR", str(rec))
    monkeypatch.setenv("ATC_STATIONS", " meja1 , meja2 ,")
    s = Settings(_env_file=None)
    assert s.resolved_recordings_dir == rec
    assert s.stations == ["meja1", "meja2"]


def test_relative_data_dir_resolves_from_repo_root(monkeypatch):
    from app.config import REPO_ROOT

    monkeypatch.setenv("ATC_DATA_DIR", "./var")
    s = Settings(_env_file=None)
    assert s.data_dir == (REPO_ROOT / "var").resolve()


def test_cookie_secure_follows_environment_unless_overridden(monkeypatch):
    monkeypatch.delenv("ATC_COOKIE_SECURE", raising=False)
    monkeypatch.setenv("ATC_ENVIRONMENT", "development")
    assert Settings(_env_file=None).cookie_secure is False
    monkeypatch.setenv("ATC_ENVIRONMENT", "production")
    assert Settings(_env_file=None).cookie_secure is True
    monkeypatch.setenv("ATC_COOKIE_SECURE", "false")
    assert Settings(_env_file=None).cookie_secure is False
