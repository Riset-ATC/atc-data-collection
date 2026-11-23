"""CLI administrasi. Jalankan dari folder `server/`:

    python -m app.cli set-admin-password                 # interaktif (sandi diketik 2x, tidak tampil)
    python -m app.cli set-admin-password --username tim  # sekaligus mengganti username
    echo "<sandi>" | python -m app.cli set-admin-password --password-stdin

Mengganti sandi membuat semua sesi login admin sebelumnya tidak berlaku.

    python -m app.cli recording-status   # exit 3 bila ada shift merekam/menghentikan (dipakai deploy/update.sh)
    python -m app.cli organize-recordings  # rapikan rekaman shift finalized lama ke <tanggal>_<label>/SesiN/MejaN/
    python -m app.cli reset-data           # tampilkan isi yang akan dihapus (tanpa menghapus)
    python -m app.cli reset-data --yes     # KOSONGKAN data uji coba (dipakai deploy/reset-data.sh)
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import MetaData, text
from sqlalchemy.orm import Session

from app.db import get_engine, schema_status
from app.models import RECORDING_STATUSES
from app.services.admin_account import get_admin_account, set_admin_password

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_NOT_READY = 2
EXIT_RECORDING = 3


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Sandi baru: ")
    second = getpass.getpass("Ulangi sandi: ")
    if first != second:
        raise ValueError("Kedua sandi tidak sama")
    return first


def cmd_set_admin_password(args: argparse.Namespace) -> int:
    status = schema_status()
    if status["status"] != "ok":
        print(
            f"Database belum siap ({status['status']}). Jalankan dulu: alembic upgrade head",
            file=sys.stderr,
        )
        return EXIT_NOT_READY
    try:
        password = _read_password(args.password_stdin)
        with Session(get_engine()) as db:
            existed = get_admin_account(db) is not None
            username = set_admin_password(db, password, username=args.username).username
    except ValueError as exc:
        print(f"Gagal: {exc}", file=sys.stderr)
        return EXIT_INVALID
    action = "diperbarui" if existed else "dibuat"
    print(f"Akun admin '{username}' {action}. Sesi login sebelumnya tidak berlaku lagi.")
    return EXIT_OK


def cmd_recording_status(args: argparse.Namespace) -> int:
    """Pengaman update/restart: jangan sentuh layanan saat shift merekam (C9)."""
    status = schema_status()
    if status["status"] == "error":
        print(f"Database tidak bisa dibuka: {status.get('detail')}", file=sys.stderr)
        return EXIT_NOT_READY
    if status.get("current") is None:
        print("Database belum dimigrasikan: tidak ada shift.")
        return EXIT_OK
    active = _active_recording_shifts()
    if active:
        for shift_id, label, shift_status in active:
            print(f"SEDANG MEREKAM: {shift_id} ({label}) status={shift_status}")
        return EXIT_RECORDING
    print("Tidak ada shift yang sedang merekam.")
    return EXIT_OK


def _active_recording_shifts() -> list:
    # SQL mentah (bukan model ORM): dijalankan SEBELUM migrasi, saat skema bisa masih versi lama.
    statuses = ", ".join(f"'{s.value}'" for s in RECORDING_STATUSES)
    with get_engine().connect() as conn:
        return list(conn.execute(text(f"SELECT shift_id, label, status FROM shifts WHERE status IN ({statuses})")))


# Yang TIDAK dikosongkan reset-data: akun login admin, daftar meja (dibuat ulang otomatis pun bisa), versi skema.
RESET_KEEP_TABLES = frozenset({"admin_account", "stations", "alembic_version"})


def cmd_reset_data(args: argparse.Namespace) -> int:
    """Kosongkan semua data uji coba di database (23/11): shift, subjek, rekaman (baris), kuesioner, PVT, tautan tablet.

    Tabel dibaca langsung dari database (bukan dari model), jadi tabel baru dari migrasi berikutnya ikut
    terhapus tanpa perlu mengubah kode ini. File video TIDAK disentuh di sini; itu urusan deploy/reset-data.sh.
    """
    status = schema_status()
    if status["status"] != "ok":
        print(f"Database belum siap ({status['status']}). Jalankan dulu: alembic upgrade head", file=sys.stderr)
        return EXIT_NOT_READY
    active = _active_recording_shifts()
    if active:
        for shift_id, label, shift_status in active:
            print(f"DIBATALKAN: shift {shift_id} ({label}) masih {shift_status}. Hentikan dari dashboard dulu.",
                  file=sys.stderr)
        return EXIT_RECORDING
    engine = get_engine()
    meta = MetaData()
    meta.reflect(bind=engine)
    # Anak dulu, induk belakangan (urutan kebalikan dari dependensi foreign key).
    tables = [t for t in reversed(meta.sorted_tables) if t.name not in RESET_KEEP_TABLES]
    with engine.connect() as conn:
        counts = {t.name: conn.execute(text(f'SELECT COUNT(*) FROM "{t.name}"')).scalar_one() for t in tables}
    for name in sorted(counts):
        print(f"  {name:<28} {counts[name]:>7} baris")
    print(f"Dipertahankan: {', '.join(sorted(RESET_KEEP_TABLES))}")
    if not args.yes:
        print("Belum ada yang dihapus. Tambahkan --yes untuk mengosongkan.")
        return EXIT_OK
    with engine.begin() as conn:
        for t in tables:
            conn.execute(t.delete())
    with engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT").execute(text("VACUUM"))
    print(f"Selesai: {sum(counts.values())} baris dari {len(tables)} tabel dihapus.")
    return EXIT_OK


def cmd_organize_recordings(args: argparse.Namespace) -> int:
    """Rapikan rekaman shift finalized (yang lama, atau yang perlu dibetulkan setelah aturan berubah). Idempoten."""
    from app.config import get_settings
    from app.models import Shift, ShiftStatus
    from app.services.lifecycle import _write_manifest, build_manifest
    from app.services.organize import organize_shift

    status = schema_status()
    if status["status"] != "ok":
        print(f"Database belum siap ({status['status']}). Jalankan dulu: alembic upgrade head", file=sys.stderr)
        return EXIT_NOT_READY
    settings = get_settings()
    failed = False
    with Session(get_engine(), expire_on_commit=False) as db:
        shifts = db.query(Shift).filter(Shift.status == ShiftStatus.FINALIZED.value).order_by(Shift.created_at).all()
        changed = 0
        for shift in shifts:
            result = organize_shift(db, settings, shift)
            if not result["moved"] and not result["problems"]:
                continue  # sudah sesuai aturan
            changed += 1
            _write_manifest(settings, shift.recording_dir or shift.shift_id, build_manifest(db, shift.shift_id))
            print(f"{shift.shift_id} ({shift.label}) -> {result['dir']}: {result['moved']} file dipindah")
            for problem in result["problems"]:
                failed = True
                print(f"  MASALAH: {problem}", file=sys.stderr)
    if not changed:
        print("Semua rekaman shift finalized sudah sesuai struktur.")
    return EXIT_INVALID if failed else EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="CLI ATC Video Collection")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("set-admin-password", help="Buat/ganti sandi akun admin bersama")
    p.add_argument("--username", help="Username baru (default: tetap / 'admin' untuk akun baru)")
    p.add_argument(
        "--password-stdin",
        action="store_true",
        help="Baca sandi dari satu baris stdin (untuk skrip); tanpa konfirmasi ulang",
    )
    p.set_defaults(func=cmd_set_admin_password)
    r = sub.add_parser("recording-status", help="Exit 3 bila ada shift yang sedang merekam/menghentikan")
    r.set_defaults(func=cmd_recording_status)
    o = sub.add_parser("organize-recordings", help="Rapikan rekaman shift finalized lama ke <tanggal>_<label>/SesiN/MejaN/")
    o.set_defaults(func=cmd_organize_recordings)
    z = sub.add_parser("reset-data", help="Kosongkan data uji coba (akun admin & daftar meja dipertahankan)")
    z.add_argument("--yes", action="store_true", help="Benar-benar menghapus; tanpa ini hanya menampilkan isinya")
    z.set_defaults(func=cmd_reset_data)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
