"""Integrasi MediaMTX.

- Klien Control API async, error jelas bila MediaMTX mati.
- Auth HTTP MediaMTX: publish hanya lokal, live view hanya dengan token sah.
- Hook: dipetakan ke shift + meja dari path segmen, idempoten, tidak membuang rekaman.
- Endpoint internal hanya untuk proses lokal.

Format nilai hook mengikuti MediaMTX v1.21.3:
`MTX_SEGMENT_DURATION` = detik desimal (mis. "5.299999999"), nama file berisi jam
lokal + `%z` (mis. `meja1_2026-11-19_14-16-38-651332_+0700.mp4`), path absolut.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.main import create_app
from app.models import RecordingSegment, SessionEvent, Shift, ShiftStatus
from app.services.hooks import parse_go_duration, resolve_segment
from app.services.mediamtx import MediaMTXClient, MediaMTXError, summarize_path
from tests.conftest import login

LOCAL = ("127.0.0.1", 50123)
PATH_ITEM = {
    "name": "meja1",
    "available": True,
    "availableTime": "2026-11-19T14:16:18+07:00",
    "online": True,
    "tracks2": [{"codec": "H264", "codecProps": {"width": 848, "height": 480, "profile": "baseline"}}],
    "readers": [{"type": "webRTCSession", "id": "x"}],
    "inboundBytes": 8006051,
    "inboundFramesInError": 0,
}


def mock_mediamtx(handler) -> MediaMTXClient:  # noqa: ANN001
    return MediaMTXClient("http://mediamtx.test", transport=httpx.MockTransport(handler))


@pytest.fixture
def local_client(app_db) -> TestClient:
    """Klien yang tampil sebagai proses lokal (127.0.0.1), seperti curl hook MediaMTX."""
    return TestClient(create_app(), client=LOCAL)


@pytest.fixture
def shift_id(admin_client) -> str:
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    r = admin_client.post("/api/admin/shifts", json={"label": "Uji", "assignments": {"meja1": a, "meja2": b}})
    return r.json()["shift_id"]


def set_status(shift_id: str, status: ShiftStatus) -> None:
    with Session(get_engine()) as db:
        db.get(Shift, shift_id).status = status.value
        db.commit()


def segment_path(shift_id: str, name: str = "meja1_2026-11-19_14-16-38-651332_+0700.mp4") -> str:
    # Sama dengan MediaMTX di Windows: absolut, garis miring maju.
    return (get_settings().resolved_recordings_dir / shift_id / name).as_posix()


def hook(client: TestClient, name: str, **params):
    return client.post(f"/internal/mediamtx/hooks/{name}", params=params)


def events(type_: str | None = None) -> list[SessionEvent]:
    with Session(get_engine()) as db:
        q = select(SessionEvent).order_by(SessionEvent.id)
        if type_:
            q = q.where(SessionEvent.type == type_)
        return list(db.scalars(q))


def segments() -> list[RecordingSegment]:
    with Session(get_engine()) as db:
        return list(db.scalars(select(RecordingSegment).order_by(RecordingSegment.id)))


# ---- Klien Control API ---------------------------------------------------------


def test_client_lists_paths_across_pages():
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        assert request.url.path == "/v3/paths/list"
        return httpx.Response(200, json={"pageCount": 2, "items": [{"name": f"meja{page + 1}"}]})

    paths = asyncio.run(mock_mediamtx(handler).list_paths())
    assert set(paths) == {"meja1", "meja2"}


def test_client_patch_sends_json_and_reports_errors():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"], seen["path"], seen["body"] = request.method, request.url.path, json.loads(request.content)
        return httpx.Response(400, json={"status": "error", "error": "'recordPath' must contain %path"})

    with pytest.raises(MediaMTXError, match="must contain %path"):
        asyncio.run(mock_mediamtx(handler).patch_path_config("meja1", {"record": True, "recordPath": "x"}))
    assert seen == {"method": "PATCH", "path": "/v3/config/paths/patch/meja1", "body": {"record": True, "recordPath": "x"}}


def test_client_get_path_404_means_unknown():
    client = mock_mediamtx(lambda r: httpx.Response(404, json={"error": "path not found"}))
    assert asyncio.run(client.get_path("meja9")) is None


def test_client_unreachable_raises_clear_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(MediaMTXError, match="tidak bisa dihubungi"):
        asyncio.run(mock_mediamtx(handler).list_paths())


def test_summarize_path():
    s = summarize_path(PATH_ITEM)
    assert s["available"] is True and s["readers"] == 1
    assert s["tracks"] == [{"codec": "H264", "width": 848, "height": 480}]
    assert summarize_path(None) == {"known": False, "available": False}


# ---- Status meja & token live view ------------------------------------------------


def test_stations_status_includes_stream(admin_client):
    admin_client.app.state.mediamtx = mock_mediamtx(
        lambda r: httpx.Response(200, json={"pageCount": 1, "items": [PATH_ITEM]})
    )
    body = admin_client.get("/api/admin/stations").json()
    assert [s["name"] for s in body] == ["meja1", "meja2"]
    assert body[0]["stream"]["available"] is True and body[0]["stream_error"] is None
    assert body[1]["stream"] == {"known": False, "available": False, "fps": None, "fps_measured_at": None}
    assert body[0]["current"] is None


def test_stations_status_when_mediamtx_down(admin_client):
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    admin_client.app.state.mediamtx = mock_mediamtx(down)
    body = admin_client.get("/api/admin/stations").json()
    assert [s["label"] for s in body] == ["Meja 1", "Meja 2"]  # data meja tetap ada
    assert all(s["stream"] is None and "tidak bisa dihubungi" in s["stream_error"] for s in body)


def test_live_token_requires_login(client, admin):
    assert client.post("/api/admin/live-token").status_code == 401
    assert login(client).status_code == 200
    body = client.post("/api/admin/live-token").json()
    assert body["token"] and body["expires_at"]


# ---- Auth HTTP MediaMTX -----------------------------------------------------------


def auth(client: TestClient, **payload):
    return client.post("/internal/mediamtx/auth", json=payload)


def test_publish_only_from_localhost(local_client):
    assert auth(local_client, action="publish", path="meja1", ip="127.0.0.1", protocol="rtsp").status_code == 204
    assert auth(local_client, action="publish", path="meja1", ip="100.71.37.94", protocol="rtsp").status_code == 401
    assert auth(local_client, action="publish", path="meja9", ip="127.0.0.1", protocol="rtsp").status_code == 401


def test_remote_camera_path_only_when_enabled_and_local(local_client, monkeypatch):
    pub = dict(action="publish", path="jauh1", protocol="rtsp")
    assert auth(local_client, **pub, ip="127.0.0.1").status_code == 401, "mati secara bawaan"
    monkeypatch.setenv("ATC_REMOTE_CAMERA", "true")
    get_settings.cache_clear()
    assert auth(local_client, **pub, ip="127.0.0.1").status_code == 204
    assert auth(local_client, **pub, ip="100.71.37.94").status_code == 401
    assert auth(local_client, action="read", path="jauh1", ip="127.0.0.1", protocol="rtsp").status_code == 204
    assert auth(local_client, **pub | {"path": "jauh2"}, ip="127.0.0.1").status_code == 401


def test_webrtc_read_requires_valid_live_token(admin_client, admin):
    token = admin_client.post("/api/admin/live-token").json()["token"]
    local = TestClient(admin_client.app, client=LOCAL)
    ok = dict(action="read", path="meja1", ip="100.71.37.94", protocol="webrtc")
    assert auth(local, **ok, token=token).status_code == 204
    assert auth(local, **ok).status_code == 401
    assert auth(local, **ok, token="palsu").status_code == 401
    assert auth(local, **ok | {"path": "meja9"}, token=token).status_code == 401


def test_live_token_revoked_by_password_change(admin_client, monkeypatch):
    from tests.conftest import run_cli

    token = admin_client.post("/api/admin/live-token").json()["token"]
    assert run_cli(monkeypatch, ["set-admin-password", "--password-stdin"], "sandi-baru-456\n") == 0
    local = TestClient(admin_client.app, client=LOCAL)
    r = auth(local, action="read", path="meja1", ip="10.0.0.2", protocol="webrtc", token=token)
    assert r.status_code == 401


def test_login_cookie_is_not_a_live_token(admin_client):
    cookie = admin_client.cookies.get("atc_admin")
    local = TestClient(admin_client.app, client=LOCAL)
    r = auth(local, action="read", path="meja1", ip="10.0.0.2", protocol="webrtc", token=cookie)
    assert r.status_code == 401


def test_rtsp_read_only_local_and_other_actions_denied(local_client):
    assert auth(local_client, action="read", path="meja1", ip="127.0.0.1", protocol="rtsp").status_code == 204
    assert auth(local_client, action="read", path="meja1", ip="10.0.0.2", protocol="rtsp").status_code == 401
    assert auth(local_client, action="read", path="meja1", ip="127.0.0.1", protocol="hls").status_code == 401
    for action in ("playback", "api", "metrics", "pprof"):
        assert auth(local_client, action=action, path="meja1", ip="127.0.0.1").status_code == 401


# ---- Endpoint internal hanya lokal -----------------------------------------------------


def test_internal_rejects_non_loopback_and_proxied(app_db):
    remote = TestClient(create_app(), client=("100.71.37.94", 4000))
    assert hook(remote, "available", path="meja1").status_code == 403
    assert auth(remote, action="publish", path="meja1", ip="127.0.0.1").status_code == 403
    local = TestClient(create_app(), client=LOCAL)
    r = local.post("/internal/mediamtx/hooks/available", params={"path": "meja1"}, headers={"X-Forwarded-For": "10.0.0.5"})
    assert r.status_code == 403
    assert events() == []


# ---- Hook stream ----------------------------------------------------------------------


def test_stream_hooks_record_events(local_client, shift_id):
    assert hook(local_client, "available", path="meja1").status_code == 204
    set_status(shift_id, ShiftStatus.RECORDING)
    assert hook(local_client, "unavailable", path="meja2").status_code == 204
    avail, unavail = events("stream_available")[0], events("stream_unavailable")[0]
    assert avail.shift_id is None and avail.source == "mediamtx"
    assert unavail.shift_id == shift_id  # jeda saat merekam terikat ke shift
    with Session(get_engine()) as db:
        assert db.get(SessionEvent, unavail.id).station.name == "meja2"


def test_hook_unknown_station_rejected(local_client):
    assert hook(local_client, "available", path="meja9").status_code == 422
    assert hook(local_client, "segment-create", path="meja9", segment="x.mp4").status_code == 422


# ---- Hook segmen ----------------------------------------------------------------------


def test_segment_create_and_complete(local_client, shift_id):
    set_status(shift_id, ShiftStatus.RECORDING)
    seg = segment_path(shift_id)
    Path(seg).parent.mkdir(parents=True, exist_ok=True)
    Path(seg).write_bytes(b"\0" * 1234)

    assert hook(local_client, "segment-create", path="meja1", segment=seg).status_code == 204
    [row] = segments()
    assert row.shift_id == shift_id and row.status == "writing"
    assert row.file_path == f"{shift_id}/meja1_2026-11-19_14-16-38-651332_+0700.mp4"
    assert row.file_start_at == datetime(2026, 11, 19, 7, 16, 38, 651332, tzinfo=timezone.utc)

    r = hook(local_client, "segment-complete", path="meja1", segment=seg, duration="5.299999999")
    assert r.status_code == 204
    [row] = segments()
    assert row.status == "complete" and row.size_bytes == 1234
    assert row.duration_s == pytest.approx(5.3)
    assert row.completed_at is not None
    assert [e.type for e in events() if e.type.startswith("segment")] == ["segment_created", "segment_completed"]


def test_segment_hooks_idempotent(local_client, shift_id):
    set_status(shift_id, ShiftStatus.RECORDING)
    seg = segment_path(shift_id)
    for _ in range(3):
        assert hook(local_client, "segment-create", path="meja1", segment=seg).status_code == 204
    for _ in range(2):
        assert hook(local_client, "segment-complete", path="meja1", segment=seg, duration="900").status_code == 204
    assert len(segments()) == 1
    assert len(events("segment_created")) == 1 and len(events("segment_completed")) == 1


def test_complete_without_create_still_records_segment(local_client, shift_id):
    set_status(shift_id, ShiftStatus.RECORDING)
    seg = segment_path(shift_id)
    r = hook(local_client, "segment-complete", path="meja1", segment=seg, duration="12.5")
    assert r.status_code == 204
    [row] = segments()
    assert row.status == "complete" and row.duration_s == 12.5
    assert row.size_bytes is None  # file tidak ada di disk -> diberi peringatan, bukan dibuang
    assert [e.type for e in events() if e.type.startswith("segment")] == ["segment_created_late", "segment_completed"]
    assert "file tidak ditemukan" in events("segment_completed")[0].payload["warnings"][0]


def test_relative_segment_path_resolved_from_repo_root(local_client, shift_id, monkeypatch):
    from app.config import REPO_ROOT

    monkeypatch.setenv("ATC_RECORDINGS_DIR", str(REPO_ROOT / "var" / "recordings"))
    get_settings.cache_clear()
    set_status(shift_id, ShiftStatus.RECORDING)
    seg = f"./var/recordings/{shift_id}/meja2_2026-11-19_14-16-38-651332_+0700.mp4"
    assert hook(local_client, "segment-create", path="meja2", segment=seg).status_code == 204
    assert segments()[0].file_path == f"{shift_id}/meja2_2026-11-19_14-16-38-651332_+0700.mp4"


@pytest.mark.parametrize(
    "build",
    [
        lambda root, sid: f"{root}/_unassigned/meja1_2026-11-19_14-16-38-651332_+0700.mp4",  # recordPath default
        lambda root, sid: f"{root}/SH-ZZZZZZZZ/meja1_2026-11-19_14-16-38-651332_+0700.mp4",  # shift tak dikenal
        lambda root, sid: f"{root}/../luar/{sid}/meja1_2026-11-19_14-16-38-651332_+0700.mp4",  # di luar folder
        lambda root, sid: f"{root}/meja1_2026-11-19_14-16-38-651332_+0700.mp4",  # tanpa folder shift
    ],
)
def test_unmapped_segment_logged_not_dropped(local_client, shift_id, build):
    root = get_settings().resolved_recordings_dir.as_posix()
    seg = build(root, shift_id)
    assert hook(local_client, "segment-create", path="meja1", segment=seg).status_code == 204
    assert hook(local_client, "segment-complete", path="meja1", segment=seg, duration="1").status_code == 204
    assert segments() == []
    unmapped = events("segment_unmapped")
    assert [e.payload["stage"] for e in unmapped] == ["create", "complete"]
    assert all(e.payload["segment_path"] == seg for e in unmapped)


def test_segment_warnings_for_unexpected_state(local_client, shift_id):
    # Shift belum merekam & nama file meja lain: tetap dicatat, dengan peringatan.
    seg = segment_path(shift_id, "meja2_2026-11-19_14-16-38-651332_+0700.mp4")
    assert hook(local_client, "segment-create", path="meja1", segment=seg).status_code == 204
    warnings = events("segment_created")[0].payload["warnings"]
    assert any("tidak cocok" in w for w in warnings) and any("prepared" in w for w in warnings)
    assert len(segments()) == 1


# ---- Parser ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [("5.299999999", 5.299999999), ("900", 900.0), ("15m0.5s", 900.5), ("1h0m0s", 3600.0), ("250ms", 0.25), ("", None), ("abc", None), (None, None)],
)
def test_parse_duration(raw, expected):
    assert parse_go_duration(raw) == (pytest.approx(expected) if expected is not None else None)


def test_file_start_requires_timezone_in_name(app_db):
    root = get_settings().resolved_recordings_dir.as_posix()
    without_tz = resolve_segment(get_settings(), "meja1", f"{root}/SH-00000000/meja1_2026-11-19_14-16-38-651332.mp4")
    assert without_tz.file_start_at is None  # jam lokal tanpa zona tidak ditebak
    assert without_tz.shift_id == "SH-00000000"


def test_caddy_on_demand_ask(local_client, app_db):
    """Izin sertifikat Caddy: IP/hostname wajar diizinkan, hanya dari loopback langsung."""
    for domain in ("192.168.1.2", "100.94.202.60", "fd7a:115c:a1e0::ef4c:ca3d", "nuc-riset", "nuc-riset.local"):
        assert local_client.get("/internal/caddy/ask", params={"domain": domain}).status_code == 200, domain
    for domain in ("bad host", "a..b", "-x", "x" * 300):
        assert local_client.get("/internal/caddy/ask", params={"domain": domain}).status_code in (403, 422), domain
    proxied = local_client.get("/internal/caddy/ask", params={"domain": "x"}, headers={"X-Forwarded-For": "10.0.0.5"})
    assert proxied.status_code == 403
    remote = TestClient(create_app(), client=("100.71.37.94", 4000))
    assert remote.get("/internal/caddy/ask", params={"domain": "x"}).status_code == 403
