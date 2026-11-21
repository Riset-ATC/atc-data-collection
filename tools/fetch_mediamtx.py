"""Unduh binary MediaMTX versi yang dipin dan verifikasi SHA-256.

Pemakaian (dari akar repo):
    python tools/fetch_mediamtx.py            # deteksi OS/arsitektur otomatis
    python tools/fetch_mediamtx.py --force    # unduh ulang

Hasil: bin/mediamtx/<versi>/mediamtx(.exe)  (folder bin/ di-ignore git)

Hanya memakai library standar Python, jadi bisa dijalankan sebelum venv dibuat.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import platform
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "v1.21.3"  # arsitektur §6: versi yang dipakai proyek
BASE_URL = f"https://github.com/bluenviron/mediamtx/releases/download/{VERSION}"
REPO_ROOT = Path(__file__).resolve().parents[1]
DEST_DIR = REPO_ROOT / "bin" / "mediamtx" / VERSION


def asset_name() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    if arch is None:
        sys.exit(f"Arsitektur tidak didukung skrip ini: {machine}")
    if system == "windows":
        return f"mediamtx_{VERSION}_windows_{arch}.zip"
    if system in ("linux", "darwin"):
        return f"mediamtx_{VERSION}_{system}_{arch}.tar.gz"
    sys.exit(f"OS tidak didukung skrip ini: {system}")


def download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "atc-video-collection-fetch"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def expected_sha256(name: str) -> str:
    checksums = download(f"{BASE_URL}/checksums.sha256").decode()
    for line in checksums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower()
    sys.exit(f"Checksum untuk {name} tidak ditemukan di checksums.sha256")


def extract_binary(name: str, data: bytes, dest: Path) -> Path:
    binary = "mediamtx.exe" if name.endswith(".zip") else "mediamtx"
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / binary
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            with zf.open(binary) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            member = tf.getmember(binary)
            src = tf.extractfile(member)
            assert src is not None
            with src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
        target.chmod(0o755)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="unduh ulang walau sudah ada")
    args = parser.parse_args()

    name = asset_name()
    binary = DEST_DIR / ("mediamtx.exe" if name.endswith(".zip") else "mediamtx")
    if binary.exists() and not args.force:
        print(f"Sudah ada: {binary}")
        return

    print(f"Mengunduh {name} ...")
    data = download(f"{BASE_URL}/{name}")
    digest = hashlib.sha256(data).hexdigest()
    expected = expected_sha256(name)
    if digest != expected:
        sys.exit(f"SHA-256 TIDAK cocok!\n  diharapkan: {expected}\n  didapat:    {digest}")
    print(f"SHA-256 cocok: {digest}")

    target = extract_binary(name, data, DEST_DIR)
    print(f"Tersimpan: {target}")


if __name__ == "__main__":
    main()
