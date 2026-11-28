"""Pencatat beban server selama uji lapangan (28/11). Hanya MEMBACA; tidak mengubah sistem.

Tiap INTERVAL detik satu baris CSV:
- CPU total server, suhu CPU (k10temp), frekuensi rata-rata;
- CPU per kelompok proses: FFmpeg tiap kamera (meja1, meja1_atas, ...), MediaMTX, API, Caddy;
- RAM terpakai/tersedia, swap terpakai, RSS MediaMTX/API/FFmpeg;
- disk: sisa ruang dan ukuran folder rekaman;
- per kamera dari Control API MediaMTX: tersedia?, track, byte masuk, frame error.

Dipakai lewat `uji.sh start` (berjalan di latar) dan berhenti saat file STOP muncul (`uji.sh stop`).
Hanya library standar Python, jadi bisa dijalankan dengan python3 sistem.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

OUT = Path(sys.argv[1])
INTERVAL = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
RECORDINGS = Path(os.environ.get("ATC_RECORDINGS_DIR", "/var/lib/atc/recordings"))
PATHS = ["meja1", "meja1_atas", "meja2", "meja2_atas"]
STOP = OUT.parent / "STOP"
HZ = os.sysconf("SC_CLK_TCK")
NCPU = os.cpu_count() or 1
PAGE_KB = os.sysconf("SC_PAGE_SIZE") // 1024


def find_temp() -> Path | None:
    for d in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if (d / "name").read_text().strip() == "k10temp":
                return d / "temp1_input"
        except OSError:
            pass
    return None


TEMP = find_temp()


def group_of(cmd: str) -> str | None:
    """Kelompok proses dari cmdline. FFmpeg kamera dikenali dari URL RTSP tujuan (…/meja1_atas)."""
    if "ffmpeg" in cmd.split(" ")[0] and "rtsp://" in cmd:
        target = cmd.rsplit("rtsp://", 1)[1].split()[0].rsplit("/", 1)[-1]
        return f"cam_{target}" if target in PATHS else None
    if "ffmpeg" in cmd.split(" ")[0]:
        return "ffmpeg_lain"
    if cmd.split(" ")[0].endswith("mediamtx"):
        return "mediamtx"
    if "uvicorn" in cmd:
        return "api"
    if cmd.startswith("/usr/bin/caddy"):
        return "caddy"
    return None


GROUPS = [f"cam_{p}" for p in PATHS] + ["ffmpeg_lain", "mediamtx", "api", "caddy"]


def cpu_total() -> tuple[int, int]:
    v = list(map(int, open("/proc/stat").readline().split()[1:]))
    return sum(v), v[3] + v[4]


def procs() -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    ticks = {g: 0 for g in GROUPS}
    count = {g: 0 for g in GROUPS}
    rss = {g: 0 for g in GROUPS}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace").strip()
            st = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        except OSError:
            continue
        g = group_of(cmd)
        if g is None:
            continue
        ticks[g] += int(st[11]) + int(st[12])
        count[g] += 1
        rss[g] += int(st[21]) * PAGE_KB
    return ticks, count, rss


def meminfo() -> dict[str, int]:
    out = {}
    for line in open("/proc/meminfo"):
        k, v = line.split(":", 1)
        out[k] = int(v.split()[0])
    return out


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def mediamtx() -> dict[str, dict]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:9997/v3/paths/list?itemsPerPage=100", timeout=3) as r:
            items = json.load(r).get("items", [])
    except Exception:  # noqa: BLE001
        return {}
    return {i["name"]: i for i in items}


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    header = ["waktu", "cpu_total_pct", "temp_c", "mhz_avg",
              *[f"{g}_cpu_pct" for g in GROUPS],
              "ram_used_mb", "ram_avail_mb", "swap_used_mb",
              *[f"{g}_rss_mb" for g in ("mediamtx", "api")], "ffmpeg_rss_mb",
              "disk_free_gb", "rec_dir_gb",
              *[f"{p}_{k}" for p in PATHS for k in ("available", "tracks", "bytes_in", "frames_err")]]
    new = not OUT.exists()
    with OUT.open("a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(header)
        prev_tot, prev_idle = cpu_total()
        prev_ticks, _, _ = procs()
        while not STOP.exists():
            time.sleep(INTERVAL)
            tot, idle = cpu_total()
            ticks, count, rss = procs()
            dt = tot - prev_tot
            wall = dt / HZ / NCPU if dt else 1
            busy = 100 * (dt - (idle - prev_idle)) / dt if dt else 0.0
            mhz = [float(x.split(":")[1]) for x in open("/proc/cpuinfo") if x.startswith("cpu MHz")]
            temp = int(TEMP.read_text()) / 1000 if TEMP else ""
            m = meminfo()
            paths = mediamtx()
            row = [datetime.now().isoformat(timespec="seconds"), f"{busy:.1f}", temp, f"{sum(mhz) / max(len(mhz), 1):.0f}"]
            for g in GROUPS:  # % satu core (100 = satu thread penuh)
                d = ticks[g] - prev_ticks.get(g, 0)
                row.append(f"{100 * d / HZ / wall:.1f}" if count[g] and d >= 0 else "")
            row += [
                (m["MemTotal"] - m["MemAvailable"]) // 1024, m["MemAvailable"] // 1024,
                (m["SwapTotal"] - m["SwapFree"]) // 1024,
                rss["mediamtx"] // 1024, rss["api"] // 1024,
                sum(v for g, v in rss.items() if g.startswith("cam_") or g == "ffmpeg_lain") // 1024,
                f"{shutil.disk_usage(RECORDINGS).free / 1e9:.2f}", f"{dir_size(RECORDINGS) / 1e9:.3f}",
            ]
            for p in PATHS:
                info = paths.get(p) or {}
                row += [int(bool(info.get("available"))), "+".join(info.get("tracks") or []),
                        info.get("bytesReceived", ""), info.get("inboundFramesInError", "")]
            w.writerow(row)
            fh.flush()
            prev_tot, prev_idle, prev_ticks = tot, idle, ticks


if __name__ == "__main__":
    main()
