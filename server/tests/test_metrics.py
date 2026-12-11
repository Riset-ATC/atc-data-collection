"""FPS nyata, riwayat metrik, dan target kamera untuk dashboard."""

from __future__ import annotations

import asyncio
import time

from app.config import Settings, get_settings
from app.services.fps import FpsProbe, FpsReading, fps_from_timestamps, parse_pts_lines, plausible_fps
from app.services.metrics import MetricsHistory, cpu_percent, ram_percent, read_cpu_times
from tests.test_lifecycle import fake  # noqa: F401 - fixture dipakai lewat nama parameter


def test_parse_pts_and_fps():
    lines = ["0.000000\n", "N/A\n", "0.033333,\n", "rusak\n", "0.066667\n", "", "0.100000\n"]
    stamps = parse_pts_lines(lines)
    assert stamps == [0.0, 0.033333, 0.066667, 0.1]
    assert fps_from_timestamps([i / 30 for i in range(61)]) == 30.0
    assert fps_from_timestamps([i / 27 for i in range(55)]) == 27.0
    assert fps_from_timestamps([1.0, 1.0, 1.0]) is None  # rentang nol
    assert fps_from_timestamps([0.0, 0.1]) is None  # terlalu sedikit


def test_plausible_fps_drops_bursts():
    assert plausible_fps([i / 30 for i in range(61)], 2.0, 30) == 30.0
    assert plausible_fps([i / 12 for i in range(25)], 2.0, 30) == 12.0  # drop nyata tetap terlihat
    assert plausible_fps([i / 360 for i in range(721)], 2.0, 30) is None  # 360 fps: timestamp berdempetan
    assert plausible_fps([i / 30 for i in range(16)], 2.0, 30) is None  # rentang < separuh jendela


def test_camera_bitrate_parsing(monkeypatch):
    for raw, kbps in [("4000k", 4000), ("6M", 6000), ("2500000", 2500), ("x", None)]:
        monkeypatch.setenv("ATC_CAM_BITRATE", raw)
        assert Settings().cam_bitrate_kbps == kbps


def test_cpu_and_ram_from_proc_files(tmp_path):
    stat = tmp_path / "stat"
    stat.write_text("cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1 2 3 4\n")
    first = read_cpu_times(stat)
    assert first == (800, 1000)
    stat.write_text("cpu  200 0 200 750 150 0 0 0 0 0\n")
    second = read_cpu_times(stat)
    # 300 jiffies baru, 100 di antaranya idle/iowait → 66,7% sibuk
    assert cpu_percent(first, second) == 66.7
    assert cpu_percent(None, second) is None
    assert read_cpu_times(tmp_path / "tidak-ada") is None

    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 250 kB\n")
    assert ram_percent(meminfo) == 75.0
    assert ram_percent(tmp_path / "tidak-ada") is None


def test_metrics_ring_buffer_keeps_window(monkeypatch):
    monkeypatch.setenv("ATC_METRICS_INTERVAL_S", "10")
    monkeypatch.setenv("ATC_METRICS_WINDOW_S", "60")
    get_settings.cache_clear()
    settings = get_settings()
    probe = FpsProbe(settings)
    probe.readings["meja1"] = FpsReading(fps=27.0, measured_at=time.time())
    history = MetricsHistory(settings, probe)
    for _ in range(10):
        history.sample()
    snap = history.snapshot()
    assert len(snap["points"]) == 6  # 60 dtk / 10 dtk
    assert snap["points"][-1]["fps"]["meja1"] == 27.0
    assert snap["points"][-1]["fps"]["meja2"] is None


def test_fps_reading_goes_stale():
    probe = FpsProbe(get_settings())
    probe.readings["meja1"] = FpsReading(fps=30.0, measured_at=time.time() - 3600)
    assert probe.current("meja1") is None
    probe.readings["meja1"] = FpsReading(fps=30.0, measured_at=time.time())
    assert probe.current("meja1").fps == 30.0


def test_measure_without_ffprobe_returns_none(monkeypatch):
    monkeypatch.setenv("ATC_FFPROBE_BIN", "ffprobe-yang-tidak-ada-xyz")
    get_settings.cache_clear()
    assert asyncio.run(FpsProbe(get_settings()).measure("meja1")) is None


def test_metrics_endpoint_requires_login(client, admin):
    assert client.get("/api/admin/metrics").status_code == 401


def test_metrics_endpoint_and_ui_config(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_CAM_BITRATE", "4000k")
    monkeypatch.setenv("ATC_CAM_FRAMERATE", "30")
    get_settings.cache_clear()
    admin_client.app.state.metrics.sample()
    body = admin_client.get("/api/admin/metrics").json()
    assert body["interval_s"] == 10 and body["window_s"] == 3600
    assert "meja1" in body["paths"]
    assert set(body["points"][0]) == {"t", "cpu", "ram", "fps"}

    cfg = admin_client.get("/api/ui-config").json()
    assert cfg["camera_target"] == {"bitrate_kbps": 4000, "fps": 30}
    assert cfg["fps_probe"] is False  # dimatikan di conftest


def test_system_reports_schema_and_mode(admin_client):
    body = admin_client.get("/api/admin/system").json()
    assert body["database"]["status"] == "ok"
    assert body["database"]["current"] == body["database"]["head"]
    assert body["test_mode"] in (True, False)
    assert body["disk"]["total_gb"] > 0


def test_stations_include_fps(admin_client, fake):
    admin_client.app.state.fps.readings["meja1"] = FpsReading(fps=27.0, measured_at=time.time())
    body = {s["name"]: s for s in admin_client.get("/api/admin/stations").json()}
    assert body["meja1"]["stream"]["fps"] == 27.0
    assert body["meja1"]["stream"]["fps_measured_at"].endswith("+00:00")
    assert body["meja2"]["stream"]["fps"] is None
