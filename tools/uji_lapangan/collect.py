"""Analisis file rekaman satu shift untuk uji lapangan (28/11). File rekaman TIDAK diubah.

    python3 collect.py <folder shift yang sudah dirapikan> <folder hasil>

Per file .mp4 (semua kamera):
- FPS nyata dari timestamp paket video: frame per detik (fps_per_detik.csv) dan ringkasan
  (jumlah frame, durasi, FPS rata-rata, jeda antar-frame terpanjang, jumlah jeda > 100 ms);
- bila ada track audio: level (volumedetect), level RMS per detik (audio_per_detik.csv), dan
  gambar spektrogram (spektrogram/<file>.png) sebagai bukti suara terekam.
Hasil ringkas di files.json. Hanya library standar + ffmpeg/ffprobe.
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

SRC, OUT = Path(sys.argv[1]), Path(sys.argv[2])
(OUT / "spektrogram").mkdir(parents=True, exist_ok=True)


def run(args: list[str]) -> str:
    return subprocess.run(args, capture_output=True, text=True).stdout


def streams(f: Path) -> list[str]:
    return run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(f)]).split()


def video_pts(f: Path) -> list[float]:
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
               "-of", "csv=p=0", str(f)])
    return sorted(float(x) for x in out.split() if x not in ("", "N/A"))


def audio_level(f: Path) -> dict:
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(f), "-vn", "-af", "volumedetect",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", err)
    peak = re.search(r"max_volume: (-?[\d.]+) dB", err)
    return {"mean_db": float(mean.group(1)) if mean else None, "max_db": float(peak.group(1)) if peak else None}


def audio_per_second(f: Path) -> list[float | None]:
    """RMS per detik (dBFS). Opus 48 kHz didekode lalu dirangkum tiap 48000 sampel."""
    tmp = OUT / "rms.tmp"
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(f), "-vn",
                    "-af", f"asetnsamples=n=48000,astats=metadata=1:reset=1,"
                           f"ametadata=print:key=lavfi.astats.Overall.RMS_level:file={tmp.as_posix()}",
                    "-f", "null", "-"], capture_output=True)
    vals: list[float | None] = []
    if tmp.exists():
        for line in tmp.read_text().splitlines():
            if "RMS_level=" in line:
                v = line.split("=", 1)[1]
                vals.append(None if v in ("-inf", "inf", "nan") else float(v))
        tmp.unlink()
    return vals


def spectrogram(f: Path, rel: str) -> str:
    name = rel.replace("/", "__").removesuffix(".mp4") + ".png"
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", str(f),
                    "-lavfi", "showspectrumpic=s=1400x500:legend=1:scale=log:fscale=lin:color=intensity",
                    "-frames:v", "1", str(OUT / "spektrogram" / name)], capture_output=True)
    return name


files = sorted(SRC.rglob("*.mp4"))
summary = []
with open(OUT / "fps_per_detik.csv", "w", newline="") as ffps, open(OUT / "audio_per_detik.csv", "w", newline="") as faud:
    wf, wa = csv.writer(ffps), csv.writer(faud)
    wf.writerow(["file", "detik", "frame"])
    wa.writerow(["file", "detik", "rms_db"])
    for i, f in enumerate(files, 1):
        rel = f.relative_to(SRC).as_posix()
        print(f"[{i}/{len(files)}] {rel}", flush=True)
        kinds = streams(f)
        pts = video_pts(f)
        item = {"file": rel, "size_bytes": f.stat().st_size, "streams": kinds, "frames": len(pts)}
        if len(pts) > 1:
            dur = pts[-1] - pts[0]
            gaps = [b - a for a, b in zip(pts, pts[1:])]
            per_sec = Counter(int(p - pts[0]) for p in pts)
            for s in range(int(dur) + 1):
                wf.writerow([rel, s, per_sec.get(s, 0)])
            full = [per_sec.get(s, 0) for s in range(int(dur))]  # detik terakhir biasanya terpotong
            item |= {
                "duration_s": round(dur, 3),
                "fps_avg": round((len(pts) - 1) / dur, 3) if dur else None,
                "fps_min_1s": min(full) if full else None,
                "seconds_ge_29": round(100 * sum(1 for x in full if x >= 29) / len(full), 2) if full else None,
                "max_gap_ms": round(1000 * max(gaps), 1),
                "gaps_over_100ms": sum(1 for g in gaps if g > 0.1),
            }
        if "audio" in kinds:
            item["audio"] = audio_level(f)
            rms = audio_per_second(f)
            for s, v in enumerate(rms):
                wa.writerow([rel, s, "" if v is None else round(v, 2)])
            real = [v for v in rms if v is not None]
            item["audio"] |= {
                "seconds": len(rms),
                "rms_median_db": sorted(real)[len(real) // 2] if real else None,
                "seconds_above_-50db_pct": round(100 * sum(1 for v in real if v > -50) / len(rms), 2) if rms else None,
                "spectrogram": spectrogram(f, rel),
            }
        summary.append(item)
(OUT / "files.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"selesai: {len(files)} file")
