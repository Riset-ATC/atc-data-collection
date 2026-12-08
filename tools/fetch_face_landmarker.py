#!/usr/bin/env python3
"""Unduh model MediaPipe Face Landmarker ke bin/models/ dengan verifikasi SHA-256.

    python tools/fetch_face_landmarker.py

Hanya library standar.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
TARGET = Path(__file__).resolve().parents[1] / "bin" / "models" / "face_landmarker.task"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    if TARGET.is_file() and digest(TARGET.read_bytes()) == SHA256:
        print(f"Sudah ada: {TARGET}")
        return 0
    print(f"Mengunduh {URL}")
    with urllib.request.urlopen(URL, timeout=120) as response:  # noqa: S310 - URL tetap, https
        data = response.read()
    if digest(data) != SHA256:
        print(f"SHA-256 tidak cocok: {digest(data)} (diharapkan {SHA256}). Tidak disimpan.", file=sys.stderr)
        return 1
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    tmp = TARGET.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(TARGET)
    print(f"Tersimpan: {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
