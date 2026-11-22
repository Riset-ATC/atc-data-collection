"""Lifecycle shift (kriteria review C7).

Start ditolak bila prasyarat gagal; kegagalan satu meja membatalkan start; timer dari
segmen pertama; tukar subjek di menit N tanpa PATCH; auto-stop di menit 2N dengan waktu
efektif = jadwal; stop manual idempoten; stopping bertahan sampai segmen akhir & manifest;
restart FastAPI/MediaMTX memulihkan status. Waktu disuntikkan (tanpa menunggu sungguhan).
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
from app.models import RecordingSegment, SessionEvent, Shift, ShiftAssignment, ShiftStatus
from app.services.lifecycle import FINALIZE_TIMEOUT_S, FIRST_SEGMENT_TIMEOUT_S, STOP_GRACE_S, Lifecycle, record_path
from app.services.mediamtx import MediaMTXClient

LOCAL = ("127.0.0.1", 50123)
WIB = timezone(timedelta(hours=7))
T0 = datetime(2026, 11, 20, 8, 0, 0, 500000, tzinfo=WIB)  # waktu di nama segmen pertama


class FakeMediaMTX:
    """Control API MediaMTX tiruan yang menyimpan state record/recordPath per path."""

    def __init__(self) -> None:
        self.conf = {n: {"record": False, "recordPath": "./var/recordings/_unassigned/x"} for n in ("meja1", "meja2")}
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
    r = admin_client.post("/api/admin/shifts", json={"label": "Uji C7", "assignments": {"meja1": a, "meja2": b}})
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
    assert event_types(shift_id)[-1] == "shift_start_requested"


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
    assert shift.swap_at == t0 + timedelta(minutes=60)
    # Sementara: akhir sesi 1 (60) + batas pergantian (2 menit) + sesi 2 penuh (60).
    assert shift.auto_stop_at == t0 + timedelta(minutes=122)
    rows = assignments(shift_id)
    assert rows[(1, "meja1")].starts_at == t0 and rows[(1, "meja1")].subject_id == a
    assert rows[(2, "meja1")].starts_at is None
    assert event_types(shift_id).count("recording_started") == 1  # meja2 tidak memasang ulang


def test_first_segment_fallback_when_hook_missing(admin_client, fake, lifecycle, shift_ab):
    shift_id = shift_ab[0]
    admin_client.post(f"/api/admin/shifts/{shift_id}/start")
    started = load(shift_id).start_requested_at
    tick(lifecycle, started + timedelta(seconds=FIRST_SEGMENT_TIMEOUT_S - 1))
    assert load(shift_id).first_segment_at is None
    tick(lifecycle, started + timedelta(seconds=FIRST_SEGMENT_TIMEOUT_S + 1))
    shift = load(shift_id)
    assert shift.first_segment_at == started and shift.auto_stop_at == started + timedelta(minutes=122)
    assert event(shift_id, "recording_started").payload["source"] == "fallback_waktu_start"


# ---- Tukar subjek di menit N ------------------------------------------------------------


def test_session_1_ends_at_minute_sixty_and_handover_begins(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    patches_before = len(fake.patches)

    tick(lifecycle, shift.swap_at - timedelta(seconds=1))
    assert admin_client.get(f"/api/admin/shifts/{shift_id}").json()["phase"] == "session_1"

    tick(lifecycle, shift.swap_at + timedelta(milliseconds=400))
    tick(lifecycle, shift.swap_at + timedelta(seconds=2))  # tick berulang tidak mengulang
    rows = assignments(shift_id)
    assert rows[(1, "meja1")].ends_at == shift.swap_at and rows[(1, "meja2")].ends_at == shift.swap_at
    assert rows[(2, "meja1")].starts_at is None and rows[(2, "meja2")].starts_at is None  # menunggu pergantian
    started = event(shift_id, "handover_started")
    assert started.payload["delay_s"] == pytest.approx(0.4)
    assert started.payload["session_2_planned"] == {"meja1": b, "meja2": a}
    assert started.payload["timeout_s"] == get_settings().handover_timeout_s == 120
    body = admin_client.get(f"/api/admin/shifts/{shift_id}").json()
    assert body["phase"] == "handover" and body["status"] == "recording"
    assert body["handover_deadline_at"] is not None
    # Rekaman tidak dihentikan selama masa pergantian.
    assert all(p.get("record") is not False for _, p in fake.patches[patches_before:])


def test_handover_done_starts_session_2_at_click_time(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    # Sebelum menit 60 tombol ditolak.
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/handover-done").status_code == 409
    tick(lifecycle, shift.swap_at + timedelta(seconds=1))
    click = shift.swap_at + timedelta(seconds=75)
    asyncio.run(lifecycle.complete_handover(shift_id, click))
    rows = assignments(shift_id)
    assert rows[(2, "meja1")].starts_at == click and rows[(2, "meja1")].subject_id == b
    assert rows[(2, "meja2")].subject_id == a
    done = event(shift_id, "handover_completed")
    assert done.payload["source"] == "manual" and done.payload["handover_duration_s"] == pytest.approx(75)
    assert done.source == "admin"
    # Sesi 2 mendapat 60 menit penuh sejak klik (auto-stop maju dari perkiraan menit 122).
    assert load(shift_id).auto_stop_at == click + timedelta(minutes=60)
    # Klik ulang & batas waktu otomatis sesudahnya tidak mengubah apa pun.
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/handover-done").status_code == 200
    tick(lifecycle, shift.swap_at + timedelta(seconds=200))
    assert event_types(shift_id).count("handover_completed") == 1
    assert admin_client.get(f"/api/admin/shifts/{shift_id}").json()["phase"] == "session_2"


def test_handover_completes_automatically_after_timeout(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    tick(lifecycle, shift.swap_at + timedelta(seconds=1))
    deadline = shift.swap_at + timedelta(seconds=120)
    tick(lifecycle, deadline - timedelta(seconds=1))
    assert assignments(shift_id)[(2, "meja1")].starts_at is None
    tick(lifecycle, deadline + timedelta(seconds=0.3))
    assert assignments(shift_id)[(2, "meja1")].starts_at == deadline  # waktu efektif = batas, bukan waktu tick
    done = event(shift_id, "handover_completed")
    assert done.payload["source"] == "otomatis_batas_waktu" and done.source == "system"
    assert done.payload["handover_duration_s"] == pytest.approx(120)
    assert load(shift_id).auto_stop_at == deadline + timedelta(minutes=60)


def test_handover_timeout_configurable(admin_client, fake, lifecycle, hooks_client, shift_ab, monkeypatch):
    monkeypatch.setenv("ATC_HANDOVER_TIMEOUT_S", "30")
    get_settings.cache_clear()
    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    tick(lifecycle, shift.swap_at + timedelta(seconds=31))
    assert assignments(shift_id)[(2, "meja1")].starts_at == shift.swap_at + timedelta(seconds=30)


def test_manual_stop_during_handover(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id = shift_ab[0]
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    tick(lifecycle, shift.swap_at + timedelta(seconds=1))
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/stop").status_code == 200
    rows = assignments(shift_id)
    assert rows[(2, "meja1")].starts_at is None and rows[(2, "meja1")].ends_at is None  # sesi 2 tidak pernah mulai
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/handover-done").status_code == 409


def test_stations_status_during_handover(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    current = {s["name"]: s["current"] for s in admin_client.get("/api/admin/stations").json()}
    assert current["meja1"]["subject_id"] == a and current["meja1"]["phase"] == "session_1"
    tick(lifecycle, shift.swap_at + timedelta(seconds=1))
    current = {s["name"]: s["current"] for s in admin_client.get("/api/admin/stations").json()}
    assert current["meja1"]["phase"] == "handover" and current["meja1"]["subject_id"] is None
    asyncio.run(lifecycle.complete_handover(shift_id, shift.swap_at + timedelta(seconds=60)))
    current = {s["name"]: s["current"] for s in admin_client.get("/api/admin/stations").json()}
    assert current["meja1"]["subject_id"] == b and current["meja2"]["subject_id"] == a


# ---- Auto-stop & finalisasi --------------------------------------------------------------


def test_auto_stop_and_finalize_with_manifest(admin_client, fake, lifecycle, hooks_client, shift_ab):
    shift_id, a, b = shift_ab
    shift = start_and_first_segment(admin_client, hooks_client, shift_id)
    tick(lifecycle, shift.swap_at + timedelta(seconds=1))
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
    # Dirapikan (22/11): <tanggal WIB>_<label>/Sesi1/Meja1/meja1_<tanggal>_segmen1.mp4; folder ID shift hilang.
    root = get_settings().resolved_recordings_dir
    assert final.recording_dir == "2026-11-20_Uji_C7"
    assert not (root / shift_id).exists()
    for station in ("meja1", "meja2"):
        moved = root / "2026-11-20_Uji_C7" / "Sesi1" / station.capitalize() / f"{station}_2026-11-20_segmen1.mp4"
        assert moved.is_file() and moved.stat().st_size == 100  # isi tidak berubah
    organized = event(shift_id, "recording_organized").payload
    assert organized["problems"] == [] and len(organized["moves"]) == 2
    assert organized["moves"][0]["from"].startswith(f"{shift_id}/")
    manifest_file = root / "2026-11-20_Uji_C7" / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest["shift"]["recording_dir"] == "2026-11-20_Uji_C7"
    assert {s["file_path"] for s in manifest["segments"]} == {
        "2026-11-20_Uji_C7/Sesi1/Meja1/meja1_2026-11-20_segmen1.mp4",
        "2026-11-20_Uji_C7/Sesi1/Meja2/meja2_2026-11-20_segmen1.mp4",
    }
    assert manifest["shift"]["status"] == "finalized" and manifest["shift"]["stop_reason"] == "auto_duration"
    assert {(x["seq"], x["station"]): x["subject_id"] for x in manifest["assignments"]} == {
        (1, "meja1"): a, (1, "meja2"): b, (2, "meja1"): b, (2, "meja2"): a,
    }
    assert [s["status"] for s in manifest["segments"]] == ["complete", "complete"]
    assert {"handover_started", "handover_completed"} <= {e["type"] for e in manifest["events"]}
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
    assert rows[(2, "meja1")].starts_at is None  # sesi 2 tidak pernah dimulai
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


def test_fastapi_restart_reconciles_from_disk_and_catches_up(admin_client, fake, hooks_client, shift_ab):
    """FastAPI mati saat merekam: hook segmen hilang, jadwal tukar & stop terlewat."""
    shift_id, a, b = shift_ab
    assert admin_client.post(f"/api/admin/shifts/{shift_id}/start").status_code == 200
    # Selama FastAPI mati, MediaMTX tetap menulis segmen (hook tidak sampai).
    for station in ("meja1", "meja2"):
        seg_path(shift_id, station, T0)
        seg_path(shift_id, station, T0 + timedelta(minutes=15))
    t0 = T0.astimezone(timezone.utc)
    restart_now = t0 + timedelta(minutes=125)  # lewat jadwal tukar (60) dan stop (120)

    fresh = Lifecycle(lambda: admin_client.app.state.mediamtx)  # instans baru = proses baru
    asyncio.run(fresh.reconcile(restart_now))

    shift = load(shift_id)
    assert shift.first_segment_at == t0  # dari segmen paling awal di disk
    assert shift.status == "stopping" and shift.stop_reason == "auto_duration"
    with Session(get_engine()) as db:
        segs = db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == shift_id)).all()
    assert len(segs) == 4
    # Jadwal menit 60 (akhir sesi 1) dan menit 62 (batas pergantian) dijalankan di menit 125.
    assert event(shift_id, "handover_started").payload["delay_s"] == pytest.approx(65 * 60)
    done = event(shift_id, "handover_completed")
    assert done.payload["source"] == "otomatis_batas_waktu" and done.payload["delay_s"] == pytest.approx(63 * 60)
    assert event(shift_id, "stop_requested").payload["delay_s"] == pytest.approx(3 * 60)  # auto-stop menit 122
    rows = assignments(shift_id)
    assert rows[(1, "meja1")].ends_at == shift.swap_at
    assert rows[(2, "meja1")].starts_at == shift.swap_at + timedelta(seconds=120)
    assert rows[(2, "meja1")].ends_at == shift.auto_stop_at
    assert "reconciled" in event_types(shift_id)


def test_shift_detail_endpoints_require_login(client, admin):
    for method, url in [
        ("POST", "/api/admin/shifts/SH-00000000/start"),
        ("POST", "/api/admin/shifts/SH-00000000/stop"),
        ("GET", "/api/admin/shifts/SH-00000000/segments"),
        ("GET", "/api/admin/shifts/SH-00000000/manifest"),
    ]:
        assert client.request(method, url).status_code == 401


def test_first_segment_schedule_set_once_under_race(admin_client, fake, shift_ab):
    """Regresi uji E2E C7: hook segmen pertama meja1 & meja2 tiba hampir bersamaan.

    Dua sesi DB sama-sama sudah membaca shift (first_segment_at kosong) sebelum salah satu
    menulis. Hanya satu yang boleh memasang jadwal; yang lain harus kalah tanpa menimpa.
    """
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
    assert shift.first_segment_at == t_meja1 and shift.swap_at == t_meja1 + timedelta(minutes=60)
    assert event_types(shift_id).count("recording_started") == 1
