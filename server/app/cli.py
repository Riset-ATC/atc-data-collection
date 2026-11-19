"""CLI administrasi. Jalankan dari folder `server/`:

    python -m app.cli set-admin-password                 # interaktif (sandi diketik 2x, tidak tampil)
    python -m app.cli set-admin-password --username tim  # sekaligus mengganti username
    echo "<sandi>" | python -m app.cli set-admin-password --password-stdin

Mengganti sandi membuat semua sesi login admin sebelumnya tidak berlaku.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy.orm import Session

from app.db import get_engine, schema_status
from app.services.admin_account import get_admin_account, set_admin_password

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_NOT_READY = 2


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
