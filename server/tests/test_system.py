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
