"""Laporan uji lapangan (28/11): grafik + penilaian "aman untuk rekaman 8 jam?".

    python tools/uji_lapangan/report.py <folder hasil uji.sh stop> [jam_target=8]

Butuh matplotlib (dijalankan di laptop, bukan di server). Menghasilkan di folder yang sama:
laporan.md, grafik_fps.png, grafik_cpu.png, grafik_ram.png, grafik_disk.png, grafik_audio.png.
Spektrogram per file sudah dibuat server (folder spektrogram/).
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")  # konsol Windows (cp1252) tidak kenal ✓/✗
RUN = Path(sys.argv[1])
TARGET_H = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
NCPU = 16
MIN_FREE_GB = 20.0  # ATC_MIN_FREE_DISK_GB: start shift ditolak di bawah ini
PATHS = ["meja1", "meja1_atas", "meja2", "meja2_atas"]
LABEL = {"meja1": "Meja 1 · Wajah", "meja1_atas": "Meja 1 · Atas", "meja2": "Meja 2 · Wajah", "meja2_atas": "Meja 2 · Atas"}
# Palet kategorikal referensi (slot 1-4, urutan tetap; lulus validasi adjacent untuk garis).
COLOR = {"meja1": "#257de0", "meja1_atas": "#f47230", "meja2": "#00b894", "meja2_atas": "#f2a600"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": 0.8, "lines.linewidth": 2, "axes.titlelocation": "left",
                     "axes.titlesize": 11, "axes.titlecolor": INK})


def num(x: str | None) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def mean(v: list[float]) -> float:
    return sum(v) / len(v) if v else float("nan")


def pct(v: list[float], q: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))] if s else float("nan")


def smooth(v: list[float], w: int) -> list[float]:
    return [mean(v[max(0, i - w + 1): i + 1]) for i in range(len(v))]


def slope_per_hour(t: list[float], y: list[float]) -> float:
    """Kemiringan regresi linear (satuan y per jam); t dalam jam."""
    n = len(t)
    if n < 2:
        return 0.0
    mt, my = mean(t), mean(y)
    den = sum((a - mt) ** 2 for a in t)
    return sum((a - mt) * (b - my) for a, b in zip(t, y)) / den if den else 0.0


def path_of(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    return name.split("_20", 1)[0]  # meja1_atas_2026-11-28_segmen1.mp4 → meja1_atas


# ---- data --------------------------------------------------------------------------
mon = list(csv.DictReader(open(RUN / "monitor.csv", encoding="utf-8")))
for r in mon:
    r["t"] = datetime.fromisoformat(r["waktu"])
files = json.loads((RUN / "files.json").read_text(encoding="utf-8"))
manifest = json.loads((RUN / "manifest.json").read_text(encoding="utf-8")) if (RUN / "manifest.json").exists() else {}
shift = manifest.get("shift", {})
start_utc = datetime.fromisoformat(shift["first_segment_at"]) if shift.get("first_segment_at") else None
stop_utc = datetime.fromisoformat(shift["stop_requested_at"]) if shift.get("stop_requested_at") else None
local_tz = mon[0]["t"].astimezone().tzinfo if mon else timezone.utc
seg_start = {s["file_path"].split("/", 1)[1]: datetime.fromisoformat(s["file_start_at"])
             for s in manifest.get("segments", []) if s.get("file_start_at") and "/" in s["file_path"]}
t0 = start_utc or (min(seg_start.values()) if seg_start else mon[0]["t"].astimezone(timezone.utc))


def minutes(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.astimezone()  # waktu monitor = jam lokal server
    return (dt - t0).total_seconds() / 60


rec_rows = [r for r in mon if (start_utc is None or minutes(r["t"]) >= 0)
            and (stop_utc is None or r["t"].astimezone(timezone.utc) <= stop_utc)]
rec_hours = ((stop_utc - start_utc).total_seconds() / 3600) if start_utc and stop_utc else \
    (len(rec_rows) * 5 / 3600)
active = [p for p in PATHS if any(path_of(f["file"]) == p for f in files)]

# FPS per detik per kamera pada sumbu waktu shift.
fps_series: dict[str, list[tuple[float, int]]] = defaultdict(list)
for r in csv.DictReader(open(RUN / "fps_per_detik.csv", encoding="utf-8")):
    st = seg_start.get(r["file"])
    if st is None:
        continue
    fps_series[path_of(r["file"])].append((minutes(st) + int(r["detik"]) / 60, int(r["frame"])))
aud_series: dict[str, list[tuple[float, float | None]]] = defaultdict(list)
if (RUN / "audio_per_detik.csv").exists():
    for r in csv.DictReader(open(RUN / "audio_per_detik.csv", encoding="utf-8")):
        st = seg_start.get(r["file"])
        if st is not None:
            aud_series[path_of(r["file"])].append((minutes(st) + int(r["detik"]) / 60, num(r["rms_db"])))


def finish(fig, ax, name: str, title: str) -> None:
    ax.set_xlabel("menit sejak rekaman mulai")
    fig.suptitle(title, x=0.01, ha="left", color=INK, fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(RUN / name, dpi=130)
    plt.close(fig)


# ---- grafik FPS ----------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(11, 4.2))
ax.axhline(30, color=INK2, linewidth=1, linestyle=(0, (4, 3)))
for p in active:
    pts = sorted(fps_series[p])
    full = pts[:-1] if pts else pts  # detik terakhir tiap file biasanya terpotong
    ax.plot([x for x, _ in full], smooth([y for _, y in full], 10), color=COLOR[p], label=LABEL[p])
ax.set_ylim(0, 34)
ax.set_ylabel("frame per detik")
ax.set_title("FPS yang benar-benar terekam di file (rata-rata 10 detik; garis putus = target 30)")
ax.legend(frameon=False, loc="lower right", ncol=4, fontsize=8)
finish(fig, ax, "grafik_fps.png", "FPS per kamera")

# ---- grafik CPU ----------------------------------------------------------------------
fig, ax = plt.subplots(figsize=(11, 4.2))
x = [minutes(r["t"]) for r in mon]
ax.plot(x, smooth([num(r["cpu_total_pct"]) or 0 for r in mon], 6), color=INK, linewidth=2.4, label="CPU total server")
for p in active:
    ax.plot(x, smooth([(num(r[f"cam_{p}_cpu_pct"]) or 0) / NCPU for r in mon], 6), color=COLOR[p], label=LABEL[p])
ax.set_ylim(0, 100)
ax.set_ylabel("% kapasitas server (16 thread = 100%)")
ax.set_title("Beban CPU (rata-rata 30 detik)")
ax.legend(frameon=False, loc="upper right", ncol=3, fontsize=8)
finish(fig, ax, "grafik_cpu.png", "Beban CPU")

# ---- grafik RAM (satu ukuran: GB) ----------------------------------------------------
fig, ax = plt.subplots(figsize=(11, 4.2))
ax.plot(x, [(num(r["ram_used_mb"]) or 0) / 1024 for r in mon], color="#257de0", label="RAM terpakai")
ax.plot(x, [(num(r["ram_avail_mb"]) or 0) / 1024 for r in mon], color="#f47230", label="RAM tersedia")
ax.set_ylim(0, None)
ax.set_ylabel("GB")
ax.set_title("Memori server (naik terus = kebocoran memori)")
ax.legend(frameon=False, loc="center right", fontsize=8)
finish(fig, ax, "grafik_ram.png", "RAM")

# ---- grafik disk + proyeksi ----------------------------------------------------------
rx = [minutes(r["t"]) / 60 for r in rec_rows]
ry = [num(r["rec_dir_gb"]) or 0 for r in rec_rows]
rate_gb_h = slope_per_hour(rx, ry)
free_start = num(rec_rows[0]["disk_free_gb"]) if rec_rows else None
need_gb = rate_gb_h * TARGET_H
fig, ax = plt.subplots(figsize=(11, 4.2))
ax.plot([v * 60 for v in rx], ry, color="#257de0", label="isi folder rekaman (terukur)")
ax.plot([0, TARGET_H * 60], [0, need_gb], color="#257de0", linestyle=(0, (4, 3)), linewidth=1.5,
        label=f"proyeksi {TARGET_H:g} jam ({rate_gb_h:.1f} GB/jam)")
if free_start is not None:
    ax.axhline(free_start - MIN_FREE_GB, color="#ec4647", linewidth=1.2)
    ax.text(2, free_start - MIN_FREE_GB, f"  batas: sisa disk {free_start:.0f} GB − cadangan {MIN_FREE_GB:g} GB",
            color=INK2, fontsize=8, va="bottom")
ax.set_ylabel("GB")
ax.set_title("Penyimpanan rekaman shift ini dan proyeksinya")
ax.legend(frameon=False, loc="center left", fontsize=8)
finish(fig, ax, "grafik_disk.png", "Penyimpanan")

# ---- grafik audio --------------------------------------------------------------------
aud_paths = [p for p in active if aud_series.get(p)]
if aud_paths:
    fig, ax = plt.subplots(figsize=(11, 4.2))
    for p in aud_paths:
        pts = sorted(aud_series[p])
        ax.plot([a for a, _ in pts], smooth([b if b is not None else -90 for _, b in pts], 5), color=COLOR[p],
                label=LABEL[p], linewidth=1.5)
    ax.axhline(-50, color=INK2, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(0.5, -49, "−50 dBFS (di bawah ini ≈ sunyi)", color=INK2, fontsize=8)
    ax.set_ylim(-90, 0)
    ax.set_ylabel("level suara RMS (dBFS)")
    ax.set_title("Level suara mic kamera per detik (rata-rata 5 detik)")
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    finish(fig, ax, "grafik_audio.png", "Suara")

# ---- penilaian -----------------------------------------------------------------------
checks: list[tuple[str, bool, str]] = []
cpu = [num(r["cpu_total_pct"]) or 0 for r in rec_rows]
checks.append(("CPU", pct(cpu, 0.95) < 70,
               f"rata-rata {mean(cpu):.1f}%, p95 {pct(cpu, 0.95):.1f}%, maks {max(cpu, default=0):.1f}% (batas p95 < 70%)"))
temps = [num(r["temp_c"]) for r in rec_rows if num(r["temp_c"]) is not None]
if temps:
    checks.append(("Suhu CPU", max(temps) < 85, f"maks {max(temps):.1f} °C (batas < 85 °C)"))
th = [minutes(r["t"]) / 60 for r in rec_rows]
used = [(num(r["ram_used_mb"]) or 0) / 1024 for r in rec_rows]
ram_slope = slope_per_hour(th, used)
avail_end = (num(rec_rows[-1]["ram_avail_mb"]) or 0) / 1024 if rec_rows else 0
avail_proj = avail_end - max(ram_slope, 0) * max(TARGET_H - rec_hours, 0)
short = rec_hours < 0.25  # tren dari rekaman < 15 menit terlalu bising untuk diproyeksikan
checks.append(("RAM", short or avail_proj > 2, ("(rekaman terlalu singkat untuk proyeksi) " if short else "") + f"terpakai {used[0] if used else 0:.1f} → {used[-1] if used else 0:.1f} GB, tren "
               f"{ram_slope * 1024:+.0f} MB/jam; proyeksi tersedia di jam {TARGET_H:g}: {avail_proj:.1f} GB (batas > 2 GB)"))
mtx = [(num(r["mediamtx_rss_mb"]) or 0) for r in rec_rows]
if mtx:
    checks.append(("Memori MediaMTX", short or slope_per_hour(th, mtx) * TARGET_H < 1024,
                   f"{mtx[0]:.0f} → {mtx[-1]:.0f} MB, tren {slope_per_hour(th, mtx):+.0f} MB/jam"))
swap = [num(r["swap_used_mb"]) or 0 for r in rec_rows]
checks.append(("Swap", max(swap, default=0) < 256, f"maks {max(swap, default=0):.0f} MB terpakai"))
if free_start is not None:
    checks.append(("Penyimpanan", need_gb < free_start - MIN_FREE_GB,
                   f"{rate_gb_h:.1f} GB/jam → {TARGET_H:g} jam butuh {need_gb:.0f} GB; sisa disk saat mulai "
                   f"{free_start:.0f} GB (−{MIN_FREE_GB:g} GB cadangan). Cukup untuk ±"
                   f"{(free_start - MIN_FREE_GB) / rate_gb_h:.0f} jam rekaman" if rate_gb_h > 0 else "tidak terukur"))

cam_rows = []
for p in active:
    fl = [f for f in files if path_of(f["file"]) == p]
    frames = sum(f.get("frames", 0) for f in fl)
    dur = sum(f.get("duration_s", 0) for f in fl)
    fps = frames / dur if dur else 0
    ge29 = mean([f["seconds_ge_29"] for f in fl if f.get("seconds_ge_29") is not None])
    gaps = sum(f.get("gaps_over_100ms", 0) for f in fl)
    maxgap = max((f.get("max_gap_ms", 0) for f in fl), default=0)
    avail = [num(r[f"{p}_available"]) for r in rec_rows]
    up = 100 * sum(1 for a in avail if a) / len(avail) if avail else 0
    errs = [num(r[f"{p}_frames_err"]) for r in rec_rows if num(r[f"{p}_frames_err"]) is not None]
    err_delta = (errs[-1] - errs[0]) if len(errs) > 1 else 0
    cam_rows.append([LABEL[p], f"{len(fl)}", f"{dur / 60:.1f}", f"{fps:.2f}", f"{ge29:.1f}%", f"{gaps}",
                     f"{maxgap:.0f}", f"{up:.1f}%", f"{err_delta:.0f}"])
    checks.append((f"Kamera {LABEL[p]}", fps >= 29.5 and up >= 99.5,
                   f"FPS {fps:.2f}, {ge29:.1f}% detik ≥ 29 fps, stream tersedia {up:.1f}% waktu, "
                   f"{gaps} jeda > 100 ms (terpanjang {maxgap:.0f} ms)"))
for p in [p for p in ("meja1", "meja2") if p in active]:
    fl = [f for f in files if path_of(f["file"]) == p]
    au = [f["audio"] for f in fl if f.get("audio")]
    if not au:
        checks.append((f"Suara {LABEL[p]}", False, "tidak ada track audio di file"))
        continue
    loud = mean([a["seconds_above_-50db_pct"] for a in au if a.get("seconds_above_-50db_pct") is not None])
    peak = max((a["max_db"] for a in au if a.get("max_db") is not None), default=-99)
    checks.append((f"Suara {LABEL[p]}", len(au) == len(fl) and loud > 5,
                   f"audio ada di {len(au)}/{len(fl)} file, {loud:.0f}% detik di atas −50 dBFS, puncak {peak:.1f} dB"
                   + (" (≥ −1 dB: ada yang pecah)" if peak >= -1 else "")))

log_lines = (RUN / "log_mediamtx.txt").read_text(encoding="utf-8", errors="replace").splitlines() \
    if (RUN / "log_mediamtx.txt").exists() else []
# "belum dipilih" = kamera atas yang memang tidak dipasang: bukan masalah.
cam_msgs = [line for line in log_lines if "atc-camera:" in line and "belum dipilih" not in line]
kern = (RUN / "log_kernel.txt").read_text(encoding="utf-8", errors="replace").splitlines() \
    if (RUN / "log_kernel.txt").exists() else []
def during_recording(line: str) -> bool:
    """Hanya log selama rekaman (kamera dicabut setelah shift selesai bukan masalah)."""
    try:
        at = datetime.fromisoformat(line.split(" ", 1)[0])
    except ValueError:
        return True
    return (start_utc is None or at >= start_utc) and (stop_utc is None or at <= stop_utc + timedelta(seconds=30))


usb_err = [line for line in kern if during_recording(line) and "usb" in line.lower()
           and any(k in line.lower() for k in ("error", "reset", "disconnect", "bandwidth"))]
cam_msgs = [line for line in cam_msgs if during_recording(line)]
checks.append(("Log kamera & USB", not cam_msgs and not usb_err,
               f"{len(cam_msgs)} pesan atc-camera (mis. mic gagal/kamera tercabut), {len(usb_err)} pesan USB error/reset/putus"))

ok_all = all(ok for _, ok, _ in checks)
md = [f"# Laporan uji lapangan — {shift.get('label', RUN.name)}", "",
      f"- Shift `{shift.get('shift_id', '?')}`, rekaman {rec_hours * 60:.0f} menit "
      f"({(start_utc or t0).astimezone(local_tz):%Y-%m-%d %H:%M} – "
      f"{stop_utc.astimezone(local_tz):%H:%M} waktu server)" if stop_utc else f"- Folder {RUN.name}",
      f"- Mode kamera: " + ", ".join(line for line in (RUN / "mode_kamera.txt").read_text().splitlines()
                                     if line.startswith(("ATC_CAM_CAPTURE", "ATC_CAM_FRAMERATE", "ATC_CAM_BITRATE",
                                                         "ATC_CAM_AUDIO"))),
      f"- Penilaian untuk **{TARGET_H:g} jam**: " + ("**AMAN** — semua pemeriksaan lolos" if ok_all else
                                                    "**PERLU DICEK** — lihat baris bertanda ✗"), "",
      "| | Pemeriksaan | Hasil |", "|---|---|---|"]
md += [f"| {'✓' if ok else '✗'} | {name} | {detail} |" for name, ok, detail in checks]
md += ["", "## Kamera", "",
       "| Kamera | File | Menit | FPS rata-rata | Detik ≥ 29 fps | Jeda > 100 ms | Jeda terpanjang (ms) | Stream tersedia | Frame error |",
       "|---|---|---|---|---|---|---|---|---|"] + ["| " + " | ".join(r) + " |" for r in cam_rows]
md += ["", "## Grafik", "", "![FPS](grafik_fps.png)", "", "![CPU](grafik_cpu.png)", "", "![RAM](grafik_ram.png)", "",
       "![Penyimpanan](grafik_disk.png)", ""]
if aud_paths:
    md += ["![Suara](grafik_audio.png)", "", "## Spektrogram (bukti suara terekam)", ""]
    for f in files:
        if f.get("audio", {}).get("spectrogram"):
            md += [f"**{f['file']}** — rata-rata {f['audio']['mean_db']} dB, puncak {f['audio']['max_db']} dB", "",
                   f"![spektrogram](spektrogram/{f['audio']['spectrogram']})", ""]
if cam_msgs or usb_err:
    md += ["## Log yang perlu dilihat", "", "```", *cam_msgs[:30], *usb_err[:30], "```"]
(RUN / "laporan.md").write_text("\n".join(md) + "\n", encoding="utf-8")
print("\n".join(md[:len(checks) + 8]))
