"""CLI pelabelan mata. Jalankan dari folder `server/` dengan venv yang punya requirements-labeling.txt:

    python -m app.labeling run                                  # proses langsung (service atc-labeler)
    python -m app.labeling process-recordings --shift SH-XXXXXXXX   # label dari file video (susulan)
    python -m app.labeling recompute --shift SH-XXXXXXXX        # hitung ulang dari CSV per frame
    python -m app.labeling refine --shift SH-XXXXXXXX           # pasangkan ulang dengan SP-7
    python -m app.labeling export --shift SH-XXXXXXXX [--out DIR]
    python -m app.labeling benchmark --video file.mp4 [--seconds 60]
    python -m app.labeling show-config

`recompute`, `refine`, `export`, dan `show-config` tidak memerlukan MediaPipe.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, schema_status
from app.labeling import service
from app.labeling.config import LabelingConfig, load_config


def _ready() -> bool:
    status = schema_status()
    if status["status"] != "ok":
        print(f"Database belum siap ({status['status']}). Jalankan dulu: alembic upgrade head", file=sys.stderr)
        return False
    return True


def _config(args: argparse.Namespace) -> LabelingConfig:
    return load_config(Path(args.config) if args.config else get_settings().labeling_config_path)


def _sessions(db: Session, args: argparse.Namespace) -> list[service.SessionInfo]:
    sessions = service.sessions_of_shift(db, args.shift)
    if args.station:
        sessions = [s for s in sessions if s.station == args.station]
    if not sessions:
        raise service.LabelingError(f"Tidak ada sesi yang sudah berjalan untuk shift {args.shift}", 404)
    return sessions


def cmd_run(args: argparse.Namespace) -> int:
    from app.labeling.worker import run_service

    return run_service(get_settings())


def cmd_process_recordings(args: argparse.Namespace) -> int:
    from app.labeling.landmarker import FaceEyeExtractor
    from app.labeling.offline import process_session

    settings, cfg = get_settings(), _config(args)
    failed = False
    with Session(get_engine(), expire_on_commit=False) as db:
        for info in _sessions(db, args):
            if info.ends_at is None:
                print(f"{info.session_id} {info.station}: masih berjalan, dilewati")
                continue
            print(f"{info.session_id} {info.station} {info.subject_id}: memproses video...")
            summary = process_session(
                db, settings, info, cfg, lambda c: FaceEyeExtractor(settings.face_model_path, c),
                replace_calibration=args.replace_calibration,
            )
            problems = summary.pop("problems")
            print(f"  {json.dumps(summary)}")
            for problem in problems:
                failed = True
                print(f"  MASALAH: {problem}", file=sys.stderr)
    return 1 if failed else 0


def cmd_recompute(args: argparse.Namespace) -> int:
    settings, cfg = get_settings(), _config(args)
    with Session(get_engine(), expire_on_commit=False) as db:
        for info in _sessions(db, args):
            summary = service.recompute_session(
                db, settings, info, args.source, cfg, replace_calibration=args.replace_calibration
            )
            print(json.dumps(summary))
    return 0


def cmd_refine(args: argparse.Namespace) -> int:
    with Session(get_engine(), expire_on_commit=False) as db:
        print(f"{service.refine_shift(db, args.shift)} window berubah")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from app.labeling.offline import export_shift

    with Session(get_engine(), expire_on_commit=False) as db:
        print(export_shift(db, get_settings(), args.shift, Path(args.out) if args.out else None))
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    from app.labeling.offline import benchmark

    print(json.dumps(benchmark(Path(args.video), get_settings(), _config(args), args.seconds), indent=2))
    return 0


def cmd_show_config(args: argparse.Namespace) -> int:
    cfg = _config(args)
    print(json.dumps({"config_version": cfg.version, **cfg.to_dict()}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.labeling", description="Pelabelan mata (PERCLOS + SP-7)")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, func, help_text: str, *, db: bool = True, config: bool = False, shift: bool = False,  # noqa: ANN001
            station: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func, needs_db=db)
        if config:
            p.add_argument("--config", help="File JSON parameter (default: ATC_LABELING_CONFIG)")
        if shift:
            p.add_argument("--shift", required=True, help="ID shift, mis. SH-1A2B3C4D")
        if station:
            p.add_argument("--station", help="Batasi ke satu meja")
        return p

    add("run", cmd_run, "Pelabelan langsung selama rekaman", db=False)
    for name, func, help_text in (
        ("process-recordings", cmd_process_recordings, "Label dari file video yang sudah direkam"),
        ("recompute", cmd_recompute, "Hitung ulang window dari CSV per frame"),
    ):
        p = add(name, func, help_text, config=True, shift=True, station=True)
        p.add_argument("--replace-calibration", action="store_true",
                       help="Ganti juga window yang sudah dilabeli dengan kalibrasi lain")
        if name == "recompute":
            p.add_argument("--source", choices=("live", "offline"), default="live")
    add("refine", cmd_refine, "Pasangkan ulang window dengan SP-7", shift=True)
    p = add("export", cmd_export, "Ekspor CSV label, kalibrasi, konfigurasi, dan data per frame", shift=True)
    p.add_argument("--out", help="Folder tujuan (default: <folder rekaman shift>/Label)")
    p = add("benchmark", cmd_benchmark, "Ukur FPS dan latensi pada satu file video", db=False, config=True)
    p.add_argument("--video", required=True)
    p.add_argument("--seconds", type=float, default=60.0)
    add("show-config", cmd_show_config, "Tampilkan parameter yang berlaku", db=False, config=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)  # cek skema tidak perlu berisik
    args = build_parser().parse_args(argv)
    if args.needs_db and not _ready():
        return 2
    try:
        return args.func(args)
    except (service.LabelingError, ValueError, FileNotFoundError) as exc:
        print(f"Gagal: {getattr(exc, 'message', exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
