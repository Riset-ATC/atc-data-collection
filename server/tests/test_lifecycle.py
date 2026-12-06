"""Lifecycle shift: start, Ganti sesi, auto-stop, stop, finalisasi, dan pemulihan setelah restart.

Waktu disuntikkan, jadi tes tidak menunggu sungguhan.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import RecordingSegment, SessionEvent, Shift, ShiftAssignment
from app.services.lifecycle import FINALIZE_TIMEOUT_S, FIRST_SEGMENT_TIMEOUT_S, STOP_GRACE_S, Lifecycle, record_path
from app.services.mediamtx import MediaMTXClient

LOCAL = ("127.0.0.1", 50123)
WIB = timezone(timedelta(hours=7))
T0 = datetime(2026, 11, 20, 8, 0, 0, 500000, tzinfo=WIB)  # waktu di nama segmen pertama
MAX = timedelta(hours=8)  # ATC_SHIFT_MAX_HOURS bawaan


class FakeMediaMTX:
    """Control API MediaMTX tiruan yang menyimpan state record/recordPath per path."""

    def __init__(self) -> None:
        # Kamera atas ada di konfigurasi, tetapi streamnya belum ada
        paths = ("meja1", "meja1_atas", "meja2", "meja2_atas")
        self.conf = {n: {"record": False, "recordPath": "./var/recordings/_unassigned/x"} for n in paths}
        self.available = {"meja1": True, "meja2": True}
        self.fail_patch: set[str] = set()
        self.down = False
        self.patches: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("MediaMTX mati (uji)")
        path = request.url.path
        if path == "/v3/paths/list":
            items = [{"name": n, "available": a} for n, a in self.available.items()]
            return httpx.Response(200, json={"pageCount": 1, "items": items})
        name = path.rsplit("/", 1)[-1]
        if path.startswith("/v3/config/paths/get/"):
            return httpx.Response(200, json=dict(self.conf[name]))
        if path.startswith("/v3/config/paths/patch/"):
            body = json.loads(request.content)
            self.patches.append((name, body))
            if name in self.fail_patch:
                return httpx.Response(400, json={"status": "error", "error": "gagal (uji)"})
            self.conf[name].update(body)
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"error": "tidak ada"})


@pytest.fixture
def fake(admin_client, monkeypatch) -> FakeMediaMTX:
    # Ambang disk dimatikan: sisa disk mesin pengujian bukan bagian yang diuji (kecuali tes disk).
    monkeypatch.setenv("ATC_MIN_FREE_DISK_GB", "0")
    get_settings.cache_clear()
    f = FakeMediaMTX()
    admin_client.app.state.mediamtx = MediaMTXClient("http://mediamtx.test", transport=httpx.MockTransport(f.handler))
    return f


@pytest.fixture
def lifecycle(admin_client, fake) -> Lifecycle:
    return admin_client.app.state.lifecycle


@pytest.fixture
def hooks_client(admin_client) -> TestClient:
    return TestClient(admin_client.app, client=LOCAL)


@pytest.fixture
def shift_ab(admin_client) -> tuple[str, str, str]:
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    r = admin_client.post("/api/admin/shifts", json={"label": "Uji", "assignments": {"meja1": a, "meja2": b}})
    return r.json()["shift_id"], a, b


def load(shift_id: str) -> Shift:
    with Session(get_engine()) as db:
        shift = db.get(Shift, shift_id)
        db.expunge(shift)
        return shift


def assignments(shift_id: str) -> dict[tuple[int, str], ShiftAssignment]:
    with Session(get_engine()) as db:
        rows = db.scalars(select(ShiftAssignment).where(ShiftAssignment.shift_id == shift_id)).all()
        return {(a.seq, a.station.name): a for a in rows}


def event_types(shift_id: str) -> list[str]:
    with Session(get_engine()) as db:
        return list(db.scalars(select(SessionEvent.type).where(SessionEvent.shift_id == shift_id).order_by(SessionEvent.id)))


def event(shift_id: str, type_: str) -> SessionEvent:
    with Session(get_engine()) as db:
        return db.scalars(
            select(SessionEvent).where(SessionEvent.shift_id == shift_id, SessionEvent.type == type_)
        ).one()


def seg_name(station: str, at: datetime) -> str:
    return f"{station}_{at.strftime('%Y-%m-%d_%H-%M-%S-%f')}_+0700.mp4"


def seg_path(shift_id: str, station: str, at: datetime, size: int | None = 100) -> str:
    p = get_settings().resolved_recordings_dir / shift_id / seg_name(station, at)
    if size is not None:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\0" * size)
    return p.as_posix()


def hook(client: TestClient, name: str, **params):
    r = client.post(f"/internal/mediamtx/hooks/{name}", params=params)
    assert r.status_code == 204, r.text


def tick(lifecycle: Lifecycle, now: datetime, **kw) -> None:
    asyncio.run(lifecycle.tick(now, **kw))


def change(lifecycle: Lifecycle, shift_id: str, expected_seq: int, now: datetime) -> None:
    asyncio.run(lifecycle.change_session(shift_id, expected_seq, now))


def start_and_first_segment(admin_client, hooks_client, shift_id: str) -> Shift:
    r = admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    assert r.status_code == 200, r.text
    for station in ("meja1", "meja2"):
        hook(hooks_client, "segment-create", path=station, segment=seg_path(shift_id, station, T0))
    return load(shift_id)


# ---- Start --------------------------------------------------------------------------


def test_start_patches_both_stations(admin_client, fake, shift_ab):
    shift_id = shift_ab[0]
    r = admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "recording" and body["recording_dir"] == shift_id
    assert body["start_requested_at"] is not None
    assert body["first_segment_at"] is None and body["auto_stop_at"] is None  # timer belum jalan
    expected = record_path(get_settings(), shift_id)
    assert expected.endswith(f"/{shift_id}/%path_%Y-%m-%d_%H-%M-%S-%f_%z")
    assert fake.conf["meja1"] == {"record": True, "recordPath": expected}
    assert fake.conf["meja2"] == {"record": True, "recordPath": expected}
    # Kamera atas ikut dinyalakan walau streamnya belum ada
    assert fake.conf["meja1_atas"] == fake.conf["meja2_atas"] == {"record": True, "recordPath": expected}
    assert event_types(shift_id)[-1] == "shift_start_requested"


def test_top_camera_patch_failure_does_not_abort_start(admin_client, fake, shift_ab):
    shift_id = shift_ab[0]
    fake.fail_patch.add("meja2_atas")
    r = admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    assert r.status_code == 200, r.text
    assert load(shift_id).status == "recording"
    assert fake.conf["meja1"]["record"] and fake.conf["meja2"]["record"] and fake.conf["meja1_atas"]["record"]
    assert "meja2_atas" in event(shift_id, "optional_camera_record_failed").payload["errors"]


def test_top_camera_segments_are_tagged_and_do_not_start_timers(admin_client, fake, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/start").status_code == 200
    early = T0 - timedelta(seconds=2)  # kamera atas kebetulan mulai lebih dulu
    hook(hooks_client, "segment-create", path="meja1_atas", segment=seg_path(shift_id, "meja1_atas", early))
    assert load(shift_id).first_segment_at is None  # patokan sesi hanya dari kamera wajah
    hook(hooks_client, "segment-create", path="meja1", segment=seg_path(shift_id, "meja1", T0))
    assert load(shift_id).first_segment_at == T0.astimezone(timezone.utc)
    with Session(get_engine()) as db:
        segs = {s.file_path.rsplit("/", 1)[-1].split("_2026")[0]: s for s in db.scalars(select(RecordingSegment))}
        assert segs["meja1_atas"].camera == "atas" and segs["meja1_atas"].station.name == "meja1"
        assert segs["meja1"].camera == "wajah"
    r = hooks_client.post("/internal/mediamtx/hooks/available", params={"path": "meja3_atas"})
    assert r.status_code == 422


@pytest.mark.parametrize(
    "breakage, status, needle",
    [
        ("down", 503, "tidak bisa dihubungi"),
        ("meja2_unavailable", 503, "meja2"),
        ("disk", 409, "Sisa disk"),
    ],
)
def test_start_rejected_when_prerequisite_fails(admin_client, fake, shift_ab, monkeypatch, breakage, status, needle):
    shift_id = shift_ab[0]
    if breakage == "down":
        fake.down = True
    elif breakage == "meja2_unavailable":
        fake.available["meja2"] = False
    else:
        monkeypatch.setenv("ATC_MIN_FREE_DISK_GB", "1e9")
        get_settings.cache_clear()
    r = admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    assert r.status_code == status and needle in r.json()["detail"]
    assert load(shift_id).status == "prepared"
    assert fake.patches == []  # tidak ada meja yang sempat dinyalakan


def test_start_only_from_prepared_and_one_at_a_time(admin_client, fake, shift_ab):
    first = shift_ab[0]
    c = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    d = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    second = admin_client.post("/api/admin/shifts", json={"label": "S2", "assignments": {"meja1": c, "meja2": d}}).json()["shift_id"]
    assert admin_client.post(f"/api/admin/shifts/{first}/start").status_code == 200
    r = admin_client.post(f"/api/admin/shifts/{second}/start")
    assert r.status_code == 409 and first in r.json()["detail"]
    assert admin_client.post(f"/api/admin/shifts/{first}/start").status_code == 409  # sudah recording


def test_patch_failure_on_one_station_aborts_whole_start(admin_client, fake, shift_ab):
    shift_id = shift_ab[0]
    fake.fail_patch.add("meja2")
    r = admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    assert r.status_code == 503 and "dibatalkan" in r.json()["detail"]
    assert fake.conf["meja1"]["record"] is False  # meja1 yang sempat merekam dihentikan lagi
    shift = load(shift_id)
    assert shift.status == "prepared" and shift.start_requested_at is None
    assert "Start gagal" in shift.error_message
    failed = event(shift_id, "shift_start_failed")
    assert failed.payload["stations_started"] == ["meja1"]
    # Setelah penyebabnya beres, shift yang sama bisa di-start ulang.
    fake.fail_patch.clear()
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/start").status_code == 200


# ---- Timer dari segmen pertama ------------------------------------------------------------


def test_first_segment_sets_schedule(admin_client, fake, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    t0 = T0.astimezone(timezone.utc)
    assert shift.first_segment_at == t0  # dari nama file segmen, bukan waktu klik
    assert shift.swap_at is None  # tidak ada pergantian terjadwal (sesi fleksibel)
    assert shift.auto_stop_at == t0 + MAX and shift.max_duration_min == 480
    rows = assignments(shift_id)
    assert rows[(1, "meja1")].starts_at == t0 and rows[(1, "meja1")].subject_id == a
    assert set(rows) == {(1, "meja1"), (1, "meja2")}  # sesi berikutnya baru dibuat saat Ganti sesi
    assert event_types(shift_id).count("recording_started") == 1  # meja2 tidak memasang ulang


def test_first_segment_fallback_when_hook_missing(admin_client, fake, lifecycle, shift_ab):
    shift_id = shift_ab[0]
    admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    started = load(shift_id).start_requested_at
    tick(lifecycle, started + timedelta(seconds=FIRST_SEGMENT_TIMEOUT_S - 1))
    assert load(shift_id).first_segment_at is None
    tick(lifecycle, started + timedelta(seconds=FIRST_SEGMENT_TIMEOUT_S + 1))
    shift = load(shift_id)
    assert shift.first_segment_at == started and shift.auto_stop_at == started + MAX
    assert event(shift_id, "recording_started").payload["source"] == "fallback_waktu_start"


# ---- Ganti sesi ---------------------------------------------------------------------------


def test_no_automatic_session_change(admin_client, fake, lifecycle, hooks_client, shift_ab):
    """Tidak ada lagi pergantian di menit 60: sesi 1 berjalan sampai Ganti sesi / stop."""
    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    for minutes in (59, 61, 125, 7 * 60):
        tick(lifecycle, shift.first_segment_at + timedelta(minutes=minutes))
    body = admin_client.get(f"/api/admin/shifts/{shift_id}").json()
    assert body["status"] == "recording" and body["current_seq"] == 1 and body["sessions_per_shift"] == 1
    assert set(assignments(shift_id)) == {(1, "meja1"), (1, "meja2")}
    assert not {"session_changed", "handover_started", "handover_completed"} & set(event_types(shift_id))


def test_change_session_swaps_desks_at_click_time(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    patches_before = len(fake.patches)
    click = shift.first_segment_at + timedelta(seconds=3440)  # sebelum menit 60 (data rekaman asli)
    change(lifecycle, shift_id, 1, click)

    rows = assignments(shift_id)
    assert rows[(1, "meja1")].ends_at == rows[(1, "meja2")].ends_at == click
    assert rows[(2, "meja1")].subject_id == b and rows[(2, "meja2")].subject_id == a  # bertukar meja
    assert rows[(2, "meja1")].starts_at == rows[(2, "meja2")].starts_at == click  # tanpa jeda
    assert rows[(2, "meja1")].ends_at is None
    changed = event(shift_id, "session_changed")
    assert changed.source == "admin"
    assert changed.payload["from_seq"] == 1 and changed.payload["to_seq"] == 2
    assert changed.payload["session_duration_s"] == pytest.approx(3440)
    assert changed.payload["previous"] == {"meja1": a, "meja2": b}
    assert changed.payload["next"] == {"meja1": b, "meja2": a}
    body = admin_client.get(f"/api/admin/shifts/{shift_id}").json()
    assert body["current_seq"] == 2 and body["sessions_per_shift"] == 2
    assert body["current_session_started_at"].startswith(click.isoformat()[:19])
    # Semua kamera dipotong: record off lalu on, recordPath sama; auto-stop tetap
    expected = record_path(get_settings(), shift_id)
    assert fake.patches[patches_before:] == [
        p for name in ("meja1", "meja1_atas", "meja2", "meja2_atas")
        for p in ((name, {"record": False}), (name, {"record": True, "recordPath": expected}))
    ]
    assert all(fake.conf[n] == {"record": True, "recordPath": expected} for n in fake.conf)
    cut = event(shift_id, "recording_cut")
    assert cut.payload["reason"] == "session_changed" and cut.payload["errors"] == {}
    assert load(shift_id).auto_stop_at == shift.auto_stop_at
    # Klik ulang (retry) tidak memotong lagi.
    patches_after = len(fake.patches)
    change(lifecycle, shift_id, 1, click + timedelta(seconds=2))
    assert len(fake.patches) == patches_after


def test_change_session_still_valid_when_cut_fails(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    fake.fail_patch.add("meja2")
    change(lifecycle, shift_id, 1, shift.first_segment_at + timedelta(minutes=50))
    assert admin_client.get(f"/api/admin/shifts/{shift_id}").json()["current_seq"] == 2
    cut = event(shift_id, "recording_cut")
    assert "meja2" in cut.payload["errors"] and "meja1" in cut.payload["paths"]
    # Tick verifikasi menyalakan lagi kamera yang terlanjur berhenti setelah MediaMTX pulih.
    fake.fail_patch.clear()
    fake.conf["meja2"]["record"] = False
    tick(lifecycle, shift.first_segment_at + timedelta(minutes=51), force_verify=True)
    assert fake.conf["meja2"]["record"] is True


def test_change_session_unlimited_alternates_operators(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    t = shift.first_segment_at
    clicks = [t + timedelta(seconds=s) for s in (3440, 6562, 9900, 13000)]
    for seq, click in enumerate(clicks, start=1):
        change(lifecycle, shift_id, seq, click)
    rows = assignments(shift_id)
    assert max(seq for seq, _ in rows) == 5
    for seq in range(1, 6):
        expected = (a, b) if seq % 2 else (b, a)
        assert (rows[(seq, "meja1")].subject_id, rows[(seq, "meja2")].subject_id) == expected
    for seq, click in enumerate(clicks, start=1):  # akhir sesi k = awal sesi k+1
        assert rows[(seq, "meja1")].ends_at == rows[(seq + 1, "meja1")].starts_at == click
    assert load(shift_id).sessions_per_shift == 5
    assert event_types(shift_id).count("session_changed") == 4


def test_change_session_double_click_is_idempotent_and_stale_rejected(admin_client, fake, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    start_and_first_segment(admin_client, hooks_client, shift_id)
    url = f"/api/admin/shifts/{shift_id}/next-session"
    r1 = admin_client.post(url, json={"expected_seq": 1})
    r2 = admin_client.post(url, json={"expected_seq": 1})  # klik ganda / retry
    assert r1.status_code == r2.status_code == 200, r1.text
    assert r2.json()["current_seq"] == 2 and event_types(shift_id).count("session_changed") == 1
    r3 = admin_client.post(url, json={"expected_seq": 5})  # tampilan basi
    assert r3.status_code == 409 and "sesi 2" in r3.json()["detail"]
    assert admin_client.post(url, json={"expected_seq": 0}).status_code == 422
    assert admin_client.post(url, json={}).status_code == 422
    assert admin_client.post(url, json={"expected_seq": 2}).json()["current_seq"] == 3


def test_change_session_rejected_when_not_running(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    url = f"/api/admin/shifts/{shift_id}/next-session"
    assert admin_client.post(url, json={"expected_seq": 1}).status_code == 409  # prepared
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/start").status_code == 200
    r = admin_client.post(url, json={"expected_seq": 1})  # segmen pertama belum tiba
    assert r.status_code == 409 and "segmen pertama" in r.json()["detail"]
    for station in ("meja1", "meja2"):
        hook(hooks_client, "segment-create", path=station, segment=seg_path(shift_id, station, T0))
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/stop").status_code == 200
    assert admin_client.post(url, json={"expected_seq": 1}).status_code == 409  # sudah berhenti
    assert admin_client.post("/api/admin/shifts/SH-00000000/next-session", json={"expected_seq": 1}).status_code == 404


def test_stations_status_follows_session_change(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    current = {s["name"]: s["current"] for s in admin_client.get("/api/admin/stations").json()}
    assert current["meja1"]["subject_id"] == a and current["meja1"]["seq"] == 1
    change(lifecycle, shift_id, 1, shift.first_segment_at + timedelta(minutes=50))
    current = {s["name"]: s["current"] for s in admin_client.get("/api/admin/stations").json()}
    assert current["meja1"]["subject_id"] == b and current["meja2"]["subject_id"] == a
    assert current["meja1"]["seq"] == 2


def test_max_duration_only_in_test_mode(admin_client, fake, lifecycle, hooks_client, monkeypatch):
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    body = {"label": "Batas", "assignments": {"meja1": a, "meja2": b}, "max_duration_min": 90}
    r = admin_client.post("/api/admin/shifts", json=body)
    assert r.status_code == 422 and "ATC_SHIFT_MAX_HOURS" in r.json()["detail"]
    monkeypatch.setenv("ATC_TEST_MODE", "true")
    get_settings.cache_clear()
    r = admin_client.post("/api/admin/shifts", json=body)
    assert r.status_code == 201 and r.json()["test_mode"] is True and r.json()["max_duration_min"] == 90
    shift = start_and_first_segment(admin_client, hooks_client, r.json()["shift_id"])
    assert shift.auto_stop_at == shift.first_segment_at + timedelta(minutes=90)
    tick(lifecycle, shift.auto_stop_at + timedelta(seconds=1))
    assert load(shift.shift_id).stop_reason == "auto_duration"


def test_shift_max_hours_configurable(admin_client, fake, hooks_client, monkeypatch):
    monkeypatch.setenv("ATC_SHIFT_MAX_HOURS", "6")
    get_settings.cache_clear()
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    r = admin_client.post("/api/admin/shifts", json={"label": "Enam", "assignments": {"meja1": a, "meja2": b}})
    assert r.json()["max_duration_min"] == 360 and r.json()["test_mode"] is False
    shift = start_and_first_segment(admin_client, hooks_client, r.json()["shift_id"])
    assert shift.auto_stop_at == shift.first_segment_at + timedelta(hours=6)


# ---- Auto-stop & finalisasi --------------------------------------------------------------


def test_auto_stop_and_finalize_with_manifest(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    change(lifecycle, shift_id, 1, shift.first_segment_at + timedelta(minutes=57))
    stop_now = shift.auto_stop_at + timedelta(seconds=1)
    tick(lifecycle, stop_now)

    stopped = load(shift_id)
    assert stopped.status == "stopping" and stopped.stop_reason == "auto_duration"
    assert fake.conf["meja1"]["record"] is False and fake.conf["meja2"]["record"] is False
    rows = assignments(shift_id)
    assert rows[(2, "meja1")].ends_at == shift.auto_stop_at  # waktu efektif = jadwal
    assert event(shift_id, "stop_requested").payload["delay_s"] == pytest.approx(1.0)

    # Segmen terakhir belum tuntas -> tetap stopping.
    tick(lifecycle, stop_now + timedelta(seconds=STOP_GRACE_S + 1))
    assert load(shift_id).status == "stopping"
    for station in ("meja1", "meja2"):
        hook(hooks_client, "segment-complete", path=station, segment=seg_path(shift_id, station, T0), duration="7200.01")
    tick(lifecycle, stop_now + timedelta(seconds=STOP_GRACE_S + 2))

    final = load(shift_id)
    assert final.status == "finalized" and final.finalized_at is not None
    # Dirapikan ke <tanggal WIB>_<label>/Sesi1/Meja1/Wajah/meja1_<tanggal>_segmen1.mp4
    root = get_settings().resolved_recordings_dir
    assert final.recording_dir == "2026-11-20_Uji"
    assert not (root / shift_id).exists()
    for station in ("meja1", "meja2"):
        moved = root / "2026-11-20_Uji" / "Sesi1" / station.capitalize() / "Wajah" / f"{station}_2026-11-20_segmen1.mp4"
        assert moved.is_file() and moved.stat().st_size == 100  # isi tidak berubah
    organized = event(shift_id, "recording_organized").payload
    assert organized["problems"] == [] and len(organized["moves"]) == 2
    assert organized["moves"][0]["from"].startswith(f"{shift_id}/")
    manifest_file = root / "2026-11-20_Uji" / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest["shift"]["recording_dir"] == "2026-11-20_Uji"
    assert {s["file_path"] for s in manifest["segments"]} == {
        "2026-11-20_Uji/Sesi1/Meja1/Wajah/meja1_2026-11-20_segmen1.mp4",
        "2026-11-20_Uji/Sesi1/Meja2/Wajah/meja2_2026-11-20_segmen1.mp4",
    }
    assert manifest["shift"]["status"] == "finalized" and manifest["shift"]["stop_reason"] == "auto_duration"
    assert {(x["seq"], x["station"]): x["subject_id"] for x in manifest["assignments"]} == {
        (1, "meja1"): a, (1, "meja2"): b, (2, "meja1"): b, (2, "meja2"): a,
    }
    assert [s["status"] for s in manifest["segments"]] == ["complete", "complete"]
    assert "session_changed" in {e["type"] for e in manifest["events"]}
    assert manifest["shift"]["max_duration_min"] == 480 and manifest["shift"]["sessions_per_shift"] == 2
    # Manifest juga tersedia lewat API, dan segmen bisa dilihat.
    api_manifest = admin_client.get(f"/api/admin/shifts/{shift_id}/manifest")
    assert api_manifest.status_code == 200 and "attachment" in api_manifest.headers["content-disposition"]
    segs = admin_client.get(f"/api/admin/shifts/{shift_id}/segments").json()
    assert [s["station"] for s in segs] == ["meja1", "meja2"]
    # Subjek bebas dipakai shift baru setelah selesai.
    r = admin_client.post("/api/admin/shifts", json={"label": "Lagi", "assignments": {"meja1": b, "meja2": a}})
    assert r.status_code == 201


def test_finalize_completes_missing_hook_from_disk_after_timeout(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    start_and_first_segment(admin_client, hooks_client, shift_id)
    asyncio.run(lifecycle.stop(shift_id))
    stop_at = load(shift_id).stop_requested_at
    tick(lifecycle, stop_at + timedelta(seconds=FINALIZE_TIMEOUT_S - 1))
    assert load(shift_id).status == "stopping"
    tick(lifecycle, stop_at + timedelta(seconds=FINALIZE_TIMEOUT_S + 1))
    assert load(shift_id).status == "finalized"
    assert event_types(shift_id).count("segment_completed_from_disk") == 2


def test_finalize_error_when_segment_file_missing(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    start_and_first_segment(admin_client, hooks_client, shift_id)
    Path(seg_path(shift_id, "meja2", T0, size=None)).unlink()
    asyncio.run(lifecycle.stop(shift_id))
    tick(lifecycle, load(shift_id).stop_requested_at + timedelta(seconds=FINALIZE_TIMEOUT_S + 1))
    shift = load(shift_id)
    assert shift.status == "error" and "tidak ditemukan" in shift.error_message  # tidak dilaporkan sukses
    assert shift.finalized_at is None
    assert (get_settings().resolved_recordings_dir / shift_id / "manifest.json").exists()  # tetap ada jejak


def test_finalize_error_when_mediamtx_cannot_confirm_stop(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    start_and_first_segment(admin_client, hooks_client, shift_id)
    fake.down = True
    asyncio.run(lifecycle.stop(shift_id))
    shift = load(shift_id)
    assert shift.status == "stopping"  # stop tetap tercatat walau MediaMTX mati
    tick(lifecycle, shift.stop_requested_at + timedelta(seconds=FINALIZE_TIMEOUT_S + 1))
    assert "MediaMTX tidak bisa dipastikan" in load(shift_id).error_message


# ---- Stop manual ---------------------------------------------------------------------


def test_manual_stop_before_swap_is_idempotent(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    start_and_first_segment(admin_client, hooks_client, shift_id)
    r1 = admin_client.post(f"/api/admin/shifts/{shift_id}/stop")
    r2 = admin_client.post(f"/api/admin/shifts/{shift_id}/stop")
    assert r1.status_code == r2.status_code == 200
    assert r2.json()["status"] == "stopping" and r2.json()["stop_reason"] == "manual"
    assert event_types(shift_id).count("stop_requested") == 1
    rows = assignments(shift_id)
    assert rows[(1, "meja1")].ends_at is not None
    assert (2, "meja1") not in rows  # tidak ada Ganti sesi: hanya sesi 1
    assert fake.conf["meja1"]["record"] is False


def test_stop_rejected_when_not_recording(admin_client, fake, shift_ab):
    r = admin_client.post(f"/api/admin/shifts/{shift_ab[0]}/stop")
    assert r.status_code == 409


def test_cancel_rejected_while_recording(admin_client, fake, shift_ab):
    shift_id = shift_ab[0]
    admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/cancel").status_code == 409


# ---- Pemulihan ------------------------------------------------------------------------


def test_mediamtx_restart_resumes_recording(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    fake.conf["meja2"]["record"] = False  # MediaMTX restart: PATCH tidak persisten
    tick(lifecycle, shift.first_segment_at + timedelta(minutes=10), force_verify=True)
    assert fake.conf["meja2"] == {"record": True, "recordPath": record_path(get_settings(), shift_id)}
    assert "recording_resumed" in event_types(shift_id)
    assert load(shift_id).status == "recording"


def test_mediamtx_restart_closes_abandoned_segments_so_stop_is_quick(admin_client, fake, lifecycle, hooks_client, shift_ab):
    """Server mati saat merekam: file terakhir tidak mendapat hook selesai, Hentikan tidak menunggu 60 detik."""
    import os

    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    t0 = T0.astimezone(timezone.utc)
    for station in ("meja1", "meja2"):  # file ditulis 40 detik sebelum MediaMTX mati
        last_write = (t0 + timedelta(seconds=40)).timestamp()
        os.utime(get_settings().resolved_recordings_dir / shift_id / seg_name(station, T0), (last_write, last_write))
    for name in fake.conf:  # MediaMTX menyala lagi tanpa state record
        fake.conf[name]["record"] = False
    restart = shift.first_segment_at + timedelta(minutes=2)
    tick(lifecycle, restart, force_verify=True)
    with Session(get_engine()) as db:
        segs = db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == shift_id)).all()
    assert {s.status for s in segs} == {"complete"}
    assert [s.duration_s for s in segs] == [pytest.approx(40, abs=0.01)] * 2, "dari waktu tulis terakhir"
    assert fake.conf["meja1"]["record"] is True

    asyncio.run(lifecycle.stop(shift_id, now=restart + timedelta(minutes=1)))
    tick(lifecycle, load(shift_id).stop_requested_at + timedelta(seconds=STOP_GRACE_S))
    assert load(shift_id).status == "finalized"


def test_fastapi_restart_reconciles_from_disk_and_catches_up(admin_client, fake, hooks_client, shift_ab):
    """FastAPI mati saat merekam: hook segmen hilang, jadwal auto-stop terlewat."""
    shift_id, a, b = shift_ab
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/start").status_code == 200
    # Selama FastAPI mati, MediaMTX tetap menulis segmen (hook tidak sampai).
    for station in ("meja1", "meja2"):
        seg_path(shift_id, station, T0)
        seg_path(shift_id, station, T0 + timedelta(minutes=15))
    t0 = T0.astimezone(timezone.utc)
    restart_now = t0 + MAX + timedelta(minutes=5)  # lewat jadwal auto-stop (8 jam)

    fresh = Lifecycle(lambda: admin_client.app.state.mediamtx)  # instans baru = proses baru
    asyncio.run(fresh.reconcile(restart_now))

    shift = load(shift_id)
    assert shift.first_segment_at == t0  # dari segmen paling awal di disk
    assert shift.status == "stopping" and shift.stop_reason == "auto_duration"
    with Session(get_engine()) as db:
        segs = db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == shift_id)).all()
    assert len(segs) == 4
    assert event(shift_id, "stop_requested").payload["delay_s"] == pytest.approx(5 * 60)
    rows = assignments(shift_id)
    assert rows[(1, "meja1")].starts_at == t0 and rows[(1, "meja1")].ends_at == shift.auto_stop_at == t0 + MAX
    assert set(rows) == {(1, "meja1"), (1, "meja2")}
    assert "reconciled" in event_types(shift_id)


def test_shift_detail_endpoints_require_login(client, admin):
    for method, url in [
        ("POST", "/api/admin/shifts/SH-00000000/start"),
        ("POST", "/api/admin/shifts/SH-00000000/stop"),
        ("GET", "/api/admin/shifts/SH-00000000/segments"),
        ("GET", "/api/admin/shifts/SH-00000000/manifest"),
        ("POST", "/api/admin/shifts/SH-00000000/next-session"),
    ]:
        assert client.request(method, url).status_code == 401


def test_first_segment_schedule_set_once_under_race(admin_client, fake, shift_ab):
    """Hook segmen pertama kedua meja tiba bersamaan: hanya satu yang memasang jadwal."""
    from app.services.lifecycle import mark_first_segment

    shift_id = shift_ab[0]
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/start").status_code == 200
    t_meja1 = T0.astimezone(timezone.utc)
    t_meja2 = t_meja1 - timedelta(milliseconds=3)
    with Session(get_engine()) as s1, Session(get_engine()) as s2:
        shift1, shift2 = s1.get(Shift, shift_id), s2.get(Shift, shift_id)
        assert shift1.first_segment_at is None and shift2.first_segment_at is None
        assert mark_first_segment(s1, shift1, t_meja1, "hook_segment_create") is True
        s1.commit()
        assert mark_first_segment(s2, shift2, t_meja2, "hook_segment_create") is False
        s2.commit()
        assert shift2.first_segment_at == t_meja1  # nilai pemenang terbaca ulang
    shift = load(shift_id)
    assert shift.first_segment_at == t_meja1 and shift.auto_stop_at == t_meja1 + MAX
    assert event_types(shift_id).count("recording_started") == 1
