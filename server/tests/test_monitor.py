"""Data untuk dashboard Monitor (C8): event terbaru, statistik meja, konfigurasi UI."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from tests.test_lifecycle import (  # noqa: F401 - fixture dipakai lewat nama parameter
    T0,
    fake,
    hook,
    hooks_client,
    lifecycle,
    seg_path,
    shift_ab,
    start_and_first_segment,
    tick,
)


def test_events_endpoint_requires_login(client, admin):
    assert client.get("/api/admin/events").status_code == 401


def test_recent_events_and_polling_after_id(admin_client):
    for i in range(5):
        admin_client.post("/api/admin/subjects", json={"note": f"S{i}"})
    latest = admin_client.get("/api/admin/events?limit=3").json()
    assert [e["type"] for e in latest] == ["subject_created"] * 3
    ids = [e["id"] for e in latest]
    assert ids == sorted(ids)  # urut naik walau mengambil yang terakhir
    assert latest[-1]["payload"]["note"] == "S4"

    admin_client.post("/api/admin/subjects", json={"note": "baru"})
    newer = admin_client.get(f"/api/admin/events?after_id={ids[-1]}").json()
    assert [e["payload"]["note"] for e in newer] == ["baru"]
    assert admin_client.get(f"/api/admin/events?after_id={newer[-1]['id']}").json() == []


def test_events_limit_validated(admin_client):
    assert admin_client.get("/api/admin/events?limit=0").status_code == 422
    assert admin_client.get("/api/admin/events?limit=501").status_code == 422


def test_stations_without_recording_shift(admin_client, fake):
    body = admin_client.get("/api/admin/stations").json()
    assert all(s["recording"] is None and s["current"] is None for s in body)
    assert body[0]["stream"]["available"] is True  # dari MediaMTX tiruan


def test_stations_show_segment_stats_and_stream_events(admin_client, fake, hooks_client, lifecycle, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    # Segmen pertama meja1 selesai, segmen kedua sedang ditulis.
    hook(hooks_client, "segment-complete", path="meja1", segment=seg_path(shift_id, "meja1", T0, size=5000), duration="900")
    hook(hooks_client, "segment-create", path="meja1", segment=seg_path(shift_id, "meja1", T0 + timedelta(minutes=15)))
    hook(hooks_client, "unavailable", path="meja2")

    body = {s["name"]: s for s in admin_client.get("/api/admin/stations").json()}
    rec1, rec2 = body["meja1"]["recording"], body["meja2"]["recording"]
    assert rec1["shift_id"] == shift_id and rec1["first_segment_at"] is not None
    assert rec1["segments"] == 2 and rec1["writing"] == 1 and rec1["completed_bytes"] == 5000
    assert rec2["segments"] == 1 and rec2["writing"] == 1 and rec2["completed_bytes"] == 0
    assert body["meja1"]["current"]["subject_id"] == a
    assert body["meja2"]["last_stream_event"]["type"] == "stream_unavailable"
    assert body["meja1"]["last_stream_event"] is None


def test_ui_config_exposes_shift_settings(monkeypatch):
    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("ATC_TEST_MODE", "true")
    monkeypatch.setenv("ATC_SHIFT_MAX_HOURS", "6")
    get_settings.cache_clear()
    body = TestClient(create_app()).get("/api/ui-config").json()
    assert body["session_min"] == 60 and body["shift_max_hours"] == 6 and body["test_mode"] is True
    assert "handover_timeout_s" not in body
