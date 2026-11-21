import time

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_ok():
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["server_time_utc"].endswith("+00:00")


def test_time_returns_ordered_server_timestamps():
    t0 = time.time_ns() / 1_000_000
    r = client.get("/api/time")
    t3 = time.time_ns() / 1_000_000
    assert r.status_code == 200
    body = r.json()
    assert t0 <= body["t1"] <= body["t2"] <= t3


def test_ui_config_exposes_stations_and_timezone():
    r = client.get("/api/ui-config")
    assert r.status_code == 200
    body = r.json()
    assert body["stations"]  # minimal satu meja terkonfigurasi
    assert all(isinstance(s, str) and s for s in body["stations"])
    assert body["display_tz"]


def test_health_reports_database_schema_state(db_path, monkeypatch):
    from alembic import command

    from app import db as app_db
    from app.config import get_settings
    from tests.conftest import alembic_config

    monkeypatch.setenv("ATC_DB_PATH", str(db_path))
    get_settings.cache_clear()
    app_db.reset_engine()
    try:
        before = client.get("/api/health").json()["database"]
        assert before["status"] == "needs_migration"
        assert before["current"] is None

        command.upgrade(alembic_config(db_path), "head")
        after = client.get("/api/health").json()["database"]
        assert after["status"] == "ok"
        assert after["current"] == after["head"]
    finally:
        app_db.reset_engine()
        get_settings.cache_clear()
