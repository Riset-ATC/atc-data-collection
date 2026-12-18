"""API subjek dan shift.

Validasi duplikasi/bentrok di backend, data bertahan setelah restart, aksi penting
masuk event log, dan semua route wajib login.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.main import create_app
from app.models import SUBJECT_ID_RE, SessionEvent, Shift, ShiftStatus
from tests.conftest import login


def new_subject(client: TestClient, note: str | None = None) -> str:
    r = client.post("/api/admin/subjects", json={"note": note})
    assert r.status_code == 201, r.text
    return r.json()["subject_id"]


def new_shift(client: TestClient, a: str, b: str, **extra):
    body = {"label": "Shift pagi", "assignments": {"meja1": a, "meja2": b}, **extra}
    return client.post("/api/admin/shifts", json=body)


def events_of_type(type_: str) -> list[SessionEvent]:
    with Session(get_engine()) as db:
        return list(db.scalars(select(SessionEvent).where(SessionEvent.type == type_)))


# ---- Akses -------------------------------------------------------------------


def test_routes_require_login(client, admin):
    assert client.get("/api/admin/subjects").status_code == 401
    assert client.post("/api/admin/subjects", json={}).status_code == 401
    assert client.put("/api/admin/subjects/SUB-000000", json={"note": "x"}).status_code == 401
    assert client.delete("/api/admin/subjects/SUB-000000").status_code == 401
    assert client.get("/api/admin/shifts").status_code == 401
    assert client.put(
        "/api/admin/shifts/SH-00000000",
        json={"label": "x", "assignments": {"meja1": "SUB-000000", "meja2": "SUB-000001"}},
    ).status_code == 401


# ---- Meja & subjek -------------------------------------------------------------


def test_stations_follow_configuration(admin_client):
    # Status stream diuji di test_mediamtx_integration.py
    r = admin_client.get("/api/admin/stations")
    assert r.status_code == 200
    assert [(s["name"], s["label"]) for s in r.json()] == [("meja1", "Meja 1"), ("meja2", "Meja 2")]


def test_create_and_list_subjects(admin_client):
    sid = new_subject(admin_client, "  Inisial AB ")
    assert SUBJECT_ID_RE.fullmatch(sid)
    listed = admin_client.get("/api/admin/subjects").json()
    assert [s["subject_id"] for s in listed] == [sid]
    assert listed[0]["note"] == "Inisial AB"
    assert listed[0]["created_at"].endswith("Z") or listed[0]["created_at"].endswith("+00:00")
    assert events_of_type("subject_created")[0].payload["subject_id"] == sid


def test_subject_ids_unique(admin_client):
    ids = {new_subject(admin_client) for _ in range(20)}
    assert len(ids) == 20


@pytest.mark.parametrize("note", ["<b>x</b>", "a@b.com", "x" * 81])
def test_subject_note_validated(admin_client, note):
    r = admin_client.post("/api/admin/subjects", json={"note": note})
    assert r.status_code == 422
    assert admin_client.get("/api/admin/subjects").json() == []


def test_subject_can_be_edited_and_deleted_when_unused(admin_client):
    subject_id = new_subject(admin_client, "Inisial A")
    updated = admin_client.put(f"/api/admin/subjects/{subject_id}", json={"note": "Inisial B"})
    assert updated.status_code == 200 and updated.json()["note"] == "Inisial B"
    assert events_of_type("subject_updated")[-1].payload == {"subject_id": subject_id, "note": "Inisial B"}

    deleted = admin_client.delete(f"/api/admin/subjects/{subject_id}")
    assert deleted.status_code == 204
    assert admin_client.get("/api/admin/subjects").json() == []
    assert events_of_type("subject_deleted")[-1].payload == {"subject_id": subject_id, "note": "Inisial B"}


def test_subject_in_shift_cannot_be_deleted(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    new_shift(admin_client, a, b)

    response = admin_client.delete(f"/api/admin/subjects/{a}")
    assert response.status_code == 409
    assert "sudah dipakai" in response.json()["detail"]
    assert a in {s["subject_id"] for s in admin_client.get("/api/admin/subjects").json()}


def test_subject_with_calibration_cannot_be_deleted(admin_client):
    subject_id = new_subject(admin_client)
    admin_client.get("/api/admin/stations")
    calibration = admin_client.post(
        "/api/admin/labeling/calibrations",
        json={"station": "meja1", "subject_id": subject_id},
    )
    assert calibration.status_code == 201

    response = admin_client.delete(f"/api/admin/subjects/{subject_id}")
    assert response.status_code == 409


def test_subject_edit_validates_note_and_unknown_id(admin_client):
    subject_id = new_subject(admin_client)
    assert admin_client.put(f"/api/admin/subjects/{subject_id}", json={"note": "a@b.com"}).status_code == 422
    assert admin_client.put("/api/admin/subjects/SUB-000000", json={"note": "x"}).status_code == 404
    assert admin_client.delete("/api/admin/subjects/SUB-000000").status_code == 404


# ---- Membuat shift -------------------------------------------------------------


def test_create_shift_builds_only_session_1(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = new_shift(admin_client, a, b, note="Uji coba")
    assert r.status_code == 201, r.text
    shift = r.json()
    assert shift["shift_id"].startswith("SH-")
    assert shift["status"] == "prepared"
    assert shift["session_duration_min"] == 60
    assert shift["sessions_per_shift"] == 1 and shift["max_duration_min"] == 480
    assert shift["test_mode"] is False and shift["current_seq"] is None
    plan = {(x["seq"], x["station"]): x["subject_id"] for x in shift["assignments"]}
    assert plan == {(1, "meja1"): a, (1, "meja2"): b}  # sesi berikutnya dibuat saat Ganti sesi
    assert all(x["starts_at"] is None and x["ends_at"] is None for x in shift["assignments"])

    ev = events_of_type("shift_created")[0]
    assert ev.shift_id == shift["shift_id"] and ev.source == "admin"
    assert ev.payload["assignments"] == {"1": {"meja1": a, "meja2": b}}
    assert ev.payload["max_duration_min"] == 480


def test_subject_id_input_is_normalized(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = new_shift(admin_client, f" {a.lower()} ", b)
    assert r.status_code == 201, r.text


def test_same_subject_on_both_stations_rejected(admin_client):
    a = new_subject(admin_client)
    r = new_shift(admin_client, a, a)
    assert r.status_code == 422
    assert "dua meja" in r.json()["detail"]


def test_unknown_subject_rejected(admin_client):
    a = new_subject(admin_client)
    r = new_shift(admin_client, a, "SUB-ZZZZZZ")
    assert r.status_code == 422
    assert "SUB-ZZZZZZ" in r.json()["detail"]


@pytest.mark.parametrize("assignments", [{"meja1": "x"}, {"meja1": "x", "meja2": "y", "meja3": "z"}, {"mejaX": "x", "meja2": "y"}])
def test_assignments_must_cover_configured_stations(admin_client, assignments):
    r = admin_client.post("/api/admin/shifts", json={"label": "S", "assignments": assignments})
    assert r.status_code == 422


@pytest.mark.parametrize("label", ["", "   ", "x" * 49, "<script>"])
def test_shift_label_validated(admin_client, label):
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = admin_client.post("/api/admin/shifts", json={"label": label, "assignments": {"meja1": a, "meja2": b}})
    assert r.status_code == 422
    assert admin_client.get("/api/admin/shifts").json() == []


def test_subject_busy_in_open_shift_rejected(admin_client):
    a, b, c = (new_subject(admin_client) for _ in range(3))
    first = new_shift(admin_client, a, b).json()
    r = new_shift(admin_client, c, a)
    assert r.status_code == 409
    assert a in r.json()["detail"] and first["shift_id"] in r.json()["detail"]


def test_cancelled_shift_frees_subjects(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    first = new_shift(admin_client, a, b).json()
    r = admin_client.post(f"/api/admin/shifts/{first['shift_id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert new_shift(admin_client, b, a).status_code == 201
    assert len(events_of_type("shift_cancelled")) == 1


def test_finished_shift_frees_subjects(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    first = new_shift(admin_client, a, b).json()
    with Session(get_engine()) as db:
        db.get(Shift, first["shift_id"]).status = ShiftStatus.FINALIZED.value
        db.commit()
    assert new_shift(admin_client, a, b).status_code == 201


def test_two_prepared_shifts_with_different_subjects(admin_client):
    s = [new_subject(admin_client) for _ in range(4)]
    assert new_shift(admin_client, s[0], s[1]).status_code == 201
    assert new_shift(admin_client, s[2], s[3]).status_code == 201
    assert len(admin_client.get("/api/admin/shifts?status=prepared").json()) == 2


def test_prepared_shift_can_be_edited_and_assignments_are_replaced(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_TEST_MODE", "true")
    get_settings.cache_clear()
    a, b, c, d = (new_subject(admin_client) for _ in range(4))
    original = new_shift(
        admin_client,
        a,
        b,
        note="lama",
        session_duration_min=30,
        max_duration_min=120,
    ).json()

    response = admin_client.put(
        f"/api/admin/shifts/{original['shift_id']}",
        json={
            "label": "Shift diperbarui",
            "note": "baru",
            "assignments": {"meja1": c, "meja2": d},
            "session_duration_min": 45,
            "max_duration_min": 180,
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["label"] == "Shift diperbarui" and updated["note"] == "baru"
    assert updated["status"] == "prepared"
    assert updated["session_duration_min"] == 45 and updated["max_duration_min"] == 180
    assert updated["test_mode"] is True
    assert {(a["station"], a["subject_id"]) for a in updated["assignments"]} == {("meja1", c), ("meja2", d)}
    assert new_shift(admin_client, a, b).status_code == 201

    event = events_of_type("shift_updated")[-1]
    assert event.shift_id == original["shift_id"]
    assert event.payload["before"]["assignments"] == {"meja1": a, "meja2": b}
    assert event.payload["after"]["assignments"] == {"meja1": c, "meja2": d}
    assert event.payload["before"]["session_duration_min"] == 30
    assert event.payload["after"]["max_duration_min"] == 180


def test_shift_edit_rejects_busy_subjects_and_non_prepared_shift(admin_client):
    a, b, c, d = (new_subject(admin_client) for _ in range(4))
    first = new_shift(admin_client, a, b).json()
    second = new_shift(admin_client, c, d).json()
    path = f"/api/admin/shifts/{second['shift_id']}"
    conflict = admin_client.put(
        path,
        json={"label": "Shift bentrok", "assignments": {"meja1": a, "meja2": d}},
    )
    assert conflict.status_code == 409
    assigned = {
        item["station"]: item["subject_id"]
        for item in admin_client.get(path).json()["assignments"]
    }
    assert assigned == {"meja1": c, "meja2": d}

    with Session(get_engine()) as db:
        db.get(Shift, first["shift_id"]).status = ShiftStatus.RECORDING.value
        db.commit()
    locked = admin_client.put(
        f"/api/admin/shifts/{first['shift_id']}",
        json={"label": "Tidak bisa", "assignments": {"meja1": a, "meja2": b}},
    )
    assert locked.status_code == 409


def test_requires_exactly_two_stations(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_STATIONS", "meja1")
    get_settings.cache_clear()
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = admin_client.post("/api/admin/shifts", json={"label": "S", "assignments": {"meja1": a}})
    assert r.status_code == 422
    assert "tepat 2 meja" in r.json()["detail"]


# ---- Durasi & mode uji -------------------------------------------------------------


def test_custom_duration_rejected_outside_test_mode(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = new_shift(admin_client, a, b, session_duration_min=1)
    assert r.status_code == 422
    assert "mode uji" in r.json()["detail"]
    # Mengirim nilai default secara eksplisit tetap boleh.
    assert new_shift(admin_client, a, b, session_duration_min=60).status_code == 201


def test_custom_duration_allowed_and_labelled_in_test_mode(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_TEST_MODE", "true")
    get_settings.cache_clear()
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = new_shift(admin_client, a, b, session_duration_min=1)
    assert r.status_code == 201, r.text
    assert r.json()["session_duration_min"] == 1
    assert r.json()["test_mode"] is True
    c, d = new_subject(admin_client), new_subject(admin_client)
    assert new_shift(admin_client, c, d, session_duration_min=10_000).status_code == 422


def test_session_min_configurable(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_SESSION_MIN", "45")
    get_settings.cache_clear()
    a, b = new_subject(admin_client), new_subject(admin_client)
    r = new_shift(admin_client, a, b)
    assert r.json()["session_duration_min"] == 45 and r.json()["test_mode"] is False
    monkeypatch.setenv("ATC_SESSION_MIN", "60")
    get_settings.cache_clear()
    edited = admin_client.put(
        f"/api/admin/shifts/{r.json()['shift_id']}",
        json={"label": "Shift diperbarui", "assignments": {"meja1": a, "meja2": b}},
    )
    assert edited.status_code == 200
    assert edited.json()["session_duration_min"] == 45


# ---- Melihat & membatalkan --------------------------------------------------------


def test_get_shift_and_events(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    shift_id = new_shift(admin_client, a, b).json()["shift_id"]
    detail = admin_client.get(f"/api/admin/shifts/{shift_id}").json()
    assert detail["shift_id"] == shift_id and len(detail["assignments"]) == 2
    events = admin_client.get(f"/api/admin/shifts/{shift_id}/events").json()
    assert [e["type"] for e in events] == ["shift_created"]


def test_unknown_shift_returns_404(admin_client):
    for method, url in [
        ("GET", "/api/admin/shifts/SH-00000000"),
        ("GET", "/api/admin/shifts/SH-00000000/events"),
        ("POST", "/api/admin/shifts/SH-00000000/cancel"),
    ]:
        assert admin_client.request(method, url).status_code == 404


def test_cancel_is_idempotent_but_only_from_prepared(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    shift_id = new_shift(admin_client, a, b).json()["shift_id"]
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/cancel").status_code == 200
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/cancel").status_code == 200
    assert len(events_of_type("shift_cancelled")) == 1

    c, d = new_subject(admin_client), new_subject(admin_client)
    other = new_shift(admin_client, c, d).json()["shift_id"]
    with Session(get_engine()) as db:
        db.get(Shift, other).status = ShiftStatus.RECORDING.value
        db.commit()
    r = admin_client.post(f"/api/admin/shifts/{other}/cancel")
    assert r.status_code == 409


def test_data_survives_restart(admin_client):
    a, b = new_subject(admin_client), new_subject(admin_client)
    shift_id = new_shift(admin_client, a, b).json()["shift_id"]
    from app import db as app_db

    app_db.reset_engine()  # "restart": engine dan aplikasi baru, database yang sama
    fresh = TestClient(create_app())
    assert login(fresh).status_code == 200
    assert {s["subject_id"] for s in fresh.get("/api/admin/subjects").json()} == {a, b}
    assert fresh.get(f"/api/admin/shifts/{shift_id}").json()["status"] == "prepared"
