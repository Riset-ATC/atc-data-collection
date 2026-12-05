"""PVT-B (K2).

Bagian A memindahkan skenario `tests/pvt-web.test.js` branch `test-questionnaire`: protokol,
klasifikasi & ringkasan, aturan PRE/POST, idempotensi, validasi, kode akses — hasilnya harus SAMA.
Bagian B menguji sambungan ke sisi admin (status shift video → status PVT, ATC = penugasan shift).
Bagian C menguji kontrak HTTP halaman PVT (path, format error, pemisahan token, file statis).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import SessionEvent, Shift, ShiftStatus
from app.models_pvt import PvtResult, PvtTrial
from app.services import pvt
from app.services.questionnaire import QError, iso
from app.timeutil import utc_now

MIN = timedelta(minutes=1)
T0 = datetime(2026, 11, 21, 1, 0, 0, tzinfo=timezone.utc)
REPO = Path(__file__).resolve().parents[2]


# ---- Alat bantu ---------------------------------------------------------------


@pytest.fixture
def shift(admin_client) -> dict:
    a = admin_client.post("/api/admin/subjects", json={"note": "Bravo"}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={"note": "Alfa"}).json()["subject_id"]
    r = admin_client.post("/api/admin/shifts", json={"label": "Shift PVT", "assignments": {"meja1": a, "meja2": b}})
    assert r.status_code == 201, r.text
    return {"shift_id": r.json()["shift_id"], "A": b, "B": a}  # A = Alfa (meja2), B = Bravo (meja1)


def set_status(shift_id: str, status: ShiftStatus, at: datetime) -> None:
    """Simulasikan lifecycle video: start (recording), stop (stopping), finalisasi (finalized/error), batal."""
    with Session(get_engine()) as db:
        s = db.get(Shift, shift_id)
        s.status = status.value
        if status == ShiftStatus.RECORDING:
            s.start_requested_at = at
        if status in (ShiftStatus.STOPPING, ShiftStatus.FINALIZED, ShiftStatus.ERROR):
            s.stop_requested_at = s.stop_requested_at or at
        if status == ShiftStatus.FINALIZED:
            s.finalized_at = at
        db.commit()


def body(subject_id: str, shift_id: str, phase: str, now: datetime, *, run_id: str | None = None,
         status: str = "COMPLETED", elapsed_ms: int = 180_000) -> dict:
    """Hasil tes buatan (sama dengan branch kuesioner): RT 250, 600 (lapse), 50 (false start < 100),
    satu tekan sebelum stimulus, satu timeout, RT 300."""
    import secrets

    return {
        "pvt_run_id": run_id or f"run-{secrets.token_hex(5)}",
        "subject_id": subject_id, "shift_id": shift_id, "phase": phase, "status": status,
        "test_started_at_utc": iso(now - timedelta(milliseconds=elapsed_ms)), "test_ended_at_utc": iso(now),
        "elapsed_ms": elapsed_ms,
        "device": {"user_agent": "test", "input": "pointer"},
        "trials": [
            {"index": 1, "stimulus_onset_ms": 3000, "response_ms": 3250, "rt_ms": 250, "outcome": "VALID"},
            {"index": 2, "stimulus_onset_ms": 9000, "response_ms": 9600, "rt_ms": 600, "outcome": "LAPSE"},
            {"index": 3, "stimulus_onset_ms": 15000, "response_ms": 15050, "rt_ms": 50, "outcome": "VALID"},
            {"index": 4, "stimulus_onset_ms": None, "response_ms": 17000, "rt_ms": None, "outcome": "FALSE_START"},
            {"index": 5, "stimulus_onset_ms": 22000, "response_ms": None, "rt_ms": None, "outcome": "TIMEOUT"},
            {"index": 6, "stimulus_onset_ms": 30000, "response_ms": 30300, "rt_ms": 300, "outcome": "VALID"},
        ],
    }


def svc(fn, *args):  # noqa: ANN001
    with Session(get_engine(), expire_on_commit=False) as db:
        return fn(db, *args)


def record(b: dict, now: datetime) -> dict:
    return svc(pvt.record_result, get_settings(), b, now)


def overview(shift_id: str, subject_id: str) -> dict:
    return svc(pvt.subject_overview, get_settings(), shift_id, subject_id)


def raises(code: str, fn, *args) -> QError:  # noqa: ANN001
    with pytest.raises(QError) as info:
        fn(*args)
    assert info.value.code == code, (info.value.code, info.value.message)
    return info.value


# =====================================================================================
# A. Perilaku yang dipindah dari branch kuesioner (pvt-web.test.js)
# =====================================================================================


def test_protocol_pvt_b(app_db, monkeypatch):
    p = pvt.protocol(get_settings())
    assert (p["name"], p["version"], p["duration_s"]) == ("pvt-b-web", "2.0.0", 180)
    assert p["isi_ms"] == {"min": 1000, "max": 4000, "distribution": "uniform", "includes_feedback": True}
    assert (p["feedback_ms"], p["lapse_threshold_ms"], p["false_start_threshold_ms"], p["timeout_ms"]) == (1000, 355, 100, 30000)
    assert p["timeout_counts_as_lapse"] is True and "Basner" in p["reference"]
    assert (p["simulation_duration_s"], p["test_mode"]) == (30, False)

    monkeypatch.setenv("ATC_PVT_TEST_DURATION_S", "10")
    get_settings.cache_clear()
    assert pvt.protocol(get_settings())["duration_s"] == 180, "tanpa MODE UJI diabaikan"
    monkeypatch.setenv("ATC_TEST_MODE", "true")
    get_settings.cache_clear()
    p = pvt.protocol(get_settings())
    assert (p["name"], p["duration_s"], p["simulation_duration_s"], p["test_mode"]) == ("pvt-b-web-TEST", 10, 10, True)


def test_classify_and_summary_recomputed(app_db):
    proto = pvt.protocol(get_settings())

    def at(rt: int) -> str:
        return pvt.classify({"stimulus_onset_ms": 1000, "response_ms": 1000 + rt, "rt_ms": rt}, proto)

    assert [at(99), at(100), at(354), at(355), at(499), at(500)] == \
        ["FALSE_START", "VALID", "VALID", "LAPSE", "LAPSE", "LAPSE"], "ambang PVT-B: < 100 ms false start, ≥ 355 ms lapse"
    trials = [{**t, "outcome": pvt.classify(t, proto)} for t in body("x", "y", "PRE", T0)["trials"]]
    assert [t["outcome"] for t in trials] == ["VALID", "LAPSE", "FALSE_START", "FALSE_START", "TIMEOUT", "VALID"]
    # Stimulus valid: 250, 300, 600, dan tidak merespons (= 30 000 ms). False start: 50 ms dan tekan sebelum stimulus.
    assert pvt.summarize(trials, proto) == {
        "n_trials": 6, "n_valid": 2, "median_rt_ms": 450, "mean_rt_ms": 7787.5, "mean_inv_rt": 2.258,
        "slowest10_inv_rt": 0.033, "fastest10_rt_ms": 250, "lapses": 2, "false_starts": 2, "timeouts": 1,
        "performance_score": 33.3,
    }
    assert pvt.summarize([], proto)["performance_score"] is None


def test_shift_list_and_registered_atc(admin_client, shift):
    sid = shift["shift_id"]
    planned = svc(pvt.shift_subjects, sid)
    assert planned["shift"]["status"] == "PLANNED"
    assert [(s["display_name"], s["tablet_code"], s["pre_done"]) for s in planned["subjects"]] == \
        [("Alfa", "meja2", False), ("Bravo", "meja1", False)], "nama = catatan subjek, urut abjad"
    outsider = admin_client.post("/api/admin/subjects", json={"note": "Luar"}).json()["subject_id"]
    raises("subject_not_in_shift", overview, sid, outsider)
    raises("shift_not_found", svc, pvt.shift_subjects, "SH-TIDAKADA")

    ov = overview(sid, shift["A"])
    assert (ov["PRE"]["available"], ov["POST"]["available"]) == (True, False), "belum dimulai: hanya PVT sebelum shift"
    assert "setelah shift diakhiri" in ov["POST"]["reason"]

    set_status(sid, ShiftStatus.RECORDING, T0)
    ov = overview(sid, shift["A"])
    assert (ov["PRE"]["available"], ov["POST"]["available"]) == (False, False), "berjalan: keduanya terkunci"
    assert "sebelum shift dimulai" in ov["PRE"]["reason"]
    assert svc(pvt.list_shifts)[0]["status"] == "ACTIVE"

    set_status(sid, ShiftStatus.FINALIZED, T0 + 125 * MIN)
    ov = overview(sid, shift["A"])
    assert (ov["PRE"]["available"], ov["POST"]["available"]) == (False, True), "selesai: hanya PVT sesudah shift"
    assert [s["display_name"] for s in svc(pvt.shift_subjects, sid)["subjects"]] == ["Alfa", "Bravo"]
    assert [s["tablet_code"] for s in svc(pvt.shift_subjects, sid)["subjects"]] == [None, None]
    assert svc(pvt.list_shifts)[-1]["status"] == "CLOSED"


def test_record_rules_idempotency_and_phases(admin_client, shift):
    sid, a, b = shift["shift_id"], shift["A"], shift["B"]
    pre = body(a, sid, "PRE", T0)
    out = record(pre, T0)
    assert out["outcome"] == "created"
    r = out["result"]
    assert (r["median_rt_ms"], r["lapses"], r["timeouts"], r["performance_score"], r["false_starts"]) == (450, 2, 1, 33.3, 2)
    assert r["protocol_name"] == "pvt-b-web"
    assert r["flags"] == ["outcome_recomputed"], "RT 50 ms dikirim VALID oleh klien → diperbaiki server"
    assert record(pre, T0)["outcome"] == "duplicate", "kirim ulang identik"
    raises("pvt_run_id_conflict", record, pre | {"elapsed_ms": 170_000}, T0)
    raises("completed_exists", record, body(a, sid, "PRE", T0), T0)
    ov = overview(sid, a)
    assert (ov["PRE"]["available"], ov["PRE"]["done"]) == (False, True)
    assert svc(pvt.shift_subjects, sid)["subjects"][0]["pre_done"] is True
    aborted = record(body(a, sid, "PRE", T0, status="ABORTED", elapsed_ms=40_000), T0)
    assert aborted["result"]["status"] == "ABORTED", "percobaan batal boleh lebih dari satu"
    raises("pvt_phase_not_open", record, body(b, sid, "POST", T0), T0)  # POST sebelum shift dimulai
    outsider = admin_client.post("/api/admin/subjects", json={"note": "Luar"}).json()["subject_id"]
    raises("subject_not_in_shift", record, body(outsider, sid, "PRE", T0), T0)

    with Session(get_engine()) as db:
        row = db.scalars(select(PvtResult).where(PvtResult.pvt_run_id == pre["pvt_run_id"])).one()
        assert (row.shift_id, row.received_via, row.source_system) == (sid, "pvt_web", "pvt-b-web@2.0.0")
        assert (row.performance_score, row.mean_inv_rt, row.validation_status) == (33.3, 2.258, "UNVALIDATED")
        assert db.scalar(select(func.count()).select_from(PvtTrial).where(PvtTrial.pvt_result_id == row.pvt_result_id)) == 6
        assert row.payload["summary"]["median_rt_ms"] == 450 and row.payload["protocol"]["name"] == "pvt-b-web"

    # Shift dimulai: tes PRE yang sedang dikerjakan saat shift dimulai masih diterima sebentar (flag); sesudahnya ditolak.
    set_status(sid, ShiftStatus.RECORDING, T0)
    pre_b = record(body(b, sid, "PRE", T0), T0)
    assert "pre_after_shift_start" in pre_b["result"]["flags"]
    later = T0 + 10 * MIN
    raises("pvt_phase_closed", record, body(a, sid, "PRE", later, status="ABORTED", elapsed_ms=5000), later)
    raises("pvt_phase_not_open", record, body(a, sid, "POST", later), later)  # POST selama shift berjalan
    set_status(sid, ShiftStatus.STOPPING, T0 + 124 * MIN)
    raises("pvt_phase_not_open", record, body(a, sid, "POST", later), later)  # finalisasi belum selesai

    set_status(sid, ShiftStatus.FINALIZED, T0 + 125 * MIN)
    end = T0 + 130 * MIN
    post = record(body(a, sid, "POST", end, elapsed_ms=100_000), end)
    assert post["result"]["phase"] == "POST"
    assert "duration_mismatch" in post["result"]["flags"]

    with Session(get_engine()) as db:
        types = [e.type for e in db.scalars(select(SessionEvent).where(SessionEvent.shift_id == sid))]
    assert types.count("pvt_result_recorded") == 4  # PRE A, ABORTED A, PRE B, POST A


def test_invalid_input_and_unknown_shift(shift):
    sid, a = shift["shift_id"], shift["A"]
    raises("shift_not_found", record, body(a, "SH-TIDAKADA", "PRE", T0), T0)
    bad = body(a, sid, "PRE", T0)
    bad["trials"][1]["index"] = 7
    bad["phase"] = "MID"
    err = raises("invalid_input", record, bad, T0)
    assert err.status == 400
    assert any("phase" in m for m in err.detail) and any("trials[1]" in m for m in err.detail)
    for broken in ({"elapsed_ms": True}, {"device": None}, {"test_started_at_utc": "2026-11-21 01:00"},
                   {"trials": [{"index": True, "stimulus_onset_ms": 1, "response_ms": 2, "rt_ms": 1}]}):
        raises("invalid_input", record, body(a, sid, "PRE", T0) | broken, T0)


def test_access_code_expiry_and_normalization(app_db):
    settings = get_settings()
    code = svc(pvt.rotate_access_code, settings, T0)["code"]
    dev = svc(pvt.open_device_session, code, T0)["token"]
    assert svc(pvt.resolve_device_token, dev, T0)
    assert pvt.normalize_code("o1l-I0 ") == "01110"

    later = T0 + timedelta(hours=settings.tablet_link_ttl_hours) + MIN
    assert svc(pvt.resolve_device_token, dev, later) is False, "perangkat ikut kedaluwarsa bersama kode"
    raises("invalid_code", svc, pvt.open_device_session, code, later)
    assert svc(pvt.access_status, later)["expired"] is True


# =====================================================================================
# B. Sambungan ke sisi admin (status shift video)
# =====================================================================================


def test_cancelled_hidden_error_counts_as_closed(admin_client, shift):
    sid, a = shift["shift_id"], shift["A"]
    set_status(sid, ShiftStatus.RECORDING, T0)
    set_status(sid, ShiftStatus.ERROR, T0 + 125 * MIN)
    assert svc(pvt.shift_subjects, sid)["shift"]["status"] == "CLOSED"
    assert overview(sid, a)["POST"]["available"] is True, "shift error sudah berjalan: POST tetap boleh"
    assert record(body(a, sid, "POST", T0 + 130 * MIN), T0 + 130 * MIN)["outcome"] == "created"

    c = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    d = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    other = admin_client.post("/api/admin/shifts", json={"label": "Batal", "assignments": {"meja1": c, "meja2": d}}).json()
    assert admin_client.post(f"/api/admin/shifts/{other['shift_id']}/cancel").status_code == 200
    assert [s["label"] for s in svc(pvt.list_shifts)] == ["Shift PVT"], "shift batal tidak ditampilkan"
    raises("shift_not_found", svc, pvt.shift_subjects, other["shift_id"])
    raises("shift_not_found", record, body(c, other["shift_id"], "PRE", T0), T0)


def test_list_order_active_then_planned_then_closed(admin_client):
    ids = []
    for label in ("Lama", "Berjalan", "Baru", "Selesai"):
        a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
        b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
        ids.append(admin_client.post("/api/admin/shifts", json={"label": label, "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"])
    set_status(ids[3], ShiftStatus.RECORDING, T0)
    set_status(ids[3], ShiftStatus.FINALIZED, T0 + 125 * MIN)
    set_status(ids[1], ShiftStatus.RECORDING, T0 + 130 * MIN)
    listed = svc(pvt.list_shifts)
    assert [(s["label"], s["status"]) for s in listed] == [
        ("Berjalan", "ACTIVE"), ("Lama", "PLANNED"), ("Baru", "PLANNED"), ("Selesai", "CLOSED"),
    ]
    assert listed[0]["started_at_utc"] == iso(T0 + 130 * MIN) and listed[0]["scheduled_start_at_utc"] is None
    assert listed[3]["ended_at_utc"] == iso(T0 + 125 * MIN)


# =====================================================================================
# C. Kontrak HTTP halaman PVT
# =====================================================================================


def device_client(app, token: str | None) -> TestClient:
    c = TestClient(app)
    if token:
        c.headers["Authorization"] = f"Bearer {token}"
    return c


def test_access_code_many_devices_rotation_and_token_separation(admin_client, shift):
    app = admin_client.app
    anon = TestClient(app)

    def open_(code: str):  # noqa: ANN202
        return anon.post("/api/pvt/session", json={"code": code})

    assert admin_client.get("/api/admin/pvt-access").json()["code"] is None
    r = open_("ABC123")
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_code"
    assert anon.post("/api/admin/pvt-access/code").status_code == 401, "hanya admin yang membuat kode"
    made = admin_client.post("/api/admin/pvt-access/code")
    assert made.status_code == 201
    code = made.json()["code"]
    assert len(code) == 6 and all(ch in pvt.CODE_ALPHABET for ch in code)

    # Tiga perangkat bebas masuk dengan kode yang sama, ditulis kecil/berspasi.
    tokens = [open_(code.lower()).json()["token"], open_(f" {code[:3]}-{code[3:]} ").json()["token"], open_(code).json()["token"]]
    assert len(set(tokens)) == 3, "tiap perangkat dapat token sendiri"
    devs = [device_client(app, t) for t in tokens]
    for dev in devs:
        assert dev.get("/api/pvt/shifts").status_code == 200
    st = admin_client.get("/api/admin/pvt-access").json()
    assert (st["code"], st["devices"], st["devices_online"]) == (code, 3, 3)

    sid = shift["shift_id"]
    now = utc_now()
    ra = devs[0].post("/api/pvt/results", json=body(shift["A"], sid, "PRE", now))
    rb = devs[1].post("/api/pvt/results", json=body(shift["B"], sid, "PRE", now))
    assert (ra.status_code, rb.status_code) == (201, 201)
    assert devs[0].post("/api/pvt/results", json=body(shift["A"], sid, "PRE", now)).json()["error"]["code"] == "completed_exists"

    assert open_("ZZZZZZ").status_code == 401
    rotated = admin_client.post("/api/admin/pvt-access/code").json()
    assert rotated["code"] != code and rotated["devices"] == 0
    for dev in devs:
        assert dev.get("/api/pvt/shifts").status_code == 401, "perangkat lama dicabut"
    assert open_(code).status_code == 401, "kode lama tidak berlaku"
    dev = device_client(app, open_(rotated["code"]).json()["token"])

    # Token perangkat PVT tidak berlaku di rute admin & tablet; token lain tidak berlaku di /api/pvt.
    for url in ("/api/admin/shifts", "/api/admin/tablets", "/api/admin/pvt-access", "/api/participant/me/status"):
        assert dev.get(url).status_code == 401, url
    tablet_token = admin_client.post("/api/admin/stations/meja1/tablet-link").json()["token"]
    for token in (None, tablet_token):
        assert device_client(app, token).get("/api/pvt/shifts").status_code == 401
    assert admin_client.get("/api/pvt/shifts").status_code == 401, "login admin bukan token perangkat PVT"

    assert [s["label"] for s in dev.get("/api/pvt/shifts").json()["shifts"]] == ["Shift PVT"]
    subjects = dev.get(f"/api/pvt/shifts/{sid}/subjects").json()["subjects"]
    assert [s["display_name"] for s in subjects] == ["Alfa", "Bravo"]
    assert [s["pre_done"] for s in subjects] == [True, True]
    ov = dev.get(f"/api/pvt/shifts/{sid}/subjects/{shift['A']}").json()
    assert set(ov) == {"shift", "subject", "PRE", "POST", "protocol"}
    assert dev.get("/api/pvt/config").json()["protocol"]["name"] == "pvt-b-web"
    missing = dev.get("/api/pvt/shifts/SH-TIDAKADA/subjects")
    assert missing.status_code == 404 and missing.json()["error"]["message"] == "Shift tidak ditemukan"


def test_code_guessing_limited_per_ip(client, admin):
    failures = 0
    for _ in range(40):
        r = client.post("/api/pvt/session", json={"code": "WRONG1"})
        if r.status_code == 429:
            assert r.json()["error"]["code"] == "rate_limited"
            break
        failures += 1
    assert failures <= 31, f"tebakan diblokir setelah ~30 kegagalan (terjadi {failures})"


def test_result_body_validation_over_http(admin_client, shift):
    code = admin_client.post("/api/admin/pvt-access/code").json()["code"]
    dev = device_client(admin_client.app, TestClient(admin_client.app).post("/api/pvt/session", json={"code": code}).json()["token"])
    r = dev.post("/api/pvt/results", content=b"{", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
    r = dev.post("/api/pvt/results", json={"phase": "PRE"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_input" and isinstance(r.json()["error"]["detail"], list)


def test_pvt_page_served_separately_with_security_headers(client):
    page = client.get("/pvt/")
    assert page.status_code == 200 and "engine.js" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert client.get("/pvt/engine.js").status_code == 200
    participant_js = (REPO / "web" / "participant" / "app.js").read_text(encoding="utf-8")
    assert "/api/pvt" not in participant_js and "pvt-engine" not in participant_js, "halaman tablet tidak memuat PVT"


def test_device_info_in_exports(admin_client, shift):
    """Perangkat & orientasi (6/12) ikut di ekspor: CSV mentah sebagai JSON, ringkasan sebagai teks pendek."""
    sid, a, b = shift["shift_id"], shift["A"], shift["B"]
    hp = body(a, sid, "PRE", T0)
    hp["device"] = {"user_agent": "test", "form": "hp", "orientation": "portrait", "viewport": "360x640", "fullscreen": True}
    record(hp, T0)
    record(body(b, sid, "PRE", T0), T0)  # hasil lama tanpa info orientasi
    raw = admin_client.get(f"/api/admin/shifts/{sid}/export/pvt_results.csv")
    assert raw.status_code == 200 and "device_json" in raw.text and "portrait" in raw.text
    summary = admin_client.get(f"/api/admin/shifts/{sid}/summary/ringkasan_pvt.csv")
    assert summary.status_code == 200, summary.text
    assert "Perangkat" in summary.text and "HP · portrait · 360x640" in summary.text
