"""Koneksi database SQLite (arsitektur §8, §17.1).

Keputusan:
- SQLAlchemy 2 **sinkron**. Dengan SQLite + 1 worker Uvicorn, endpoint `def`
  dijalankan FastAPI di threadpool sehingga event loop tidak terblokir;
  kode lebih sederhana dibanding aiosqlite.
- Setiap koneksi: `journal_mode=WAL` (pembaca tidak memblokir penulis, hook
  MediaMTX dan request API bisa berjalan bersamaan), `foreign_keys=ON`
  (SQLite mematikannya secara default), `busy_timeout` agar tulis bersamaan
  menunggu alih-alih langsung gagal, dan `synchronous=FULL` (durabilitas data
  riset lebih penting daripada kecepatan tulis metadata yang kecil).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000


def sqlite_url(db_path: Path) -> str:
    return f"sqlite:///{db_path.as_posix()}"


def _apply_pragmas(dbapi_conn, _record) -> None:  # noqa: ANN001 - signature dari SQLAlchemy
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    cur.execute("PRAGMA synchronous=FULL")
    cur.close()


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(sqlite_url(db_path))
    event.listen(engine, "connect", _apply_pragmas)
    return engine


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is None:
        _engine = make_engine(get_settings().resolved_db_path)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def get_db() -> Iterator[Session]:
    """Dependency FastAPI: satu sesi DB per request."""
    get_engine()
    assert _SessionLocal is not None
    with _SessionLocal() as db:
        yield db


ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def schema_status(engine: Engine | None = None) -> dict:
    """Bandingkan revisi skema database dengan head migrasi.

    Hasil `status`: "ok" | "needs_migration" | "error". Database tidak pernah
    dimigrasikan otomatis oleh aplikasi; jalankan `alembic upgrade head`.
    """
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.script import ScriptDirectory

    try:
        head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
        with (engine or get_engine()).connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    except Exception as exc:  # noqa: BLE001 - dilaporkan ke health, bukan disembunyikan
        # Detail lengkap hanya ke log server; respons publik cukup jenis error.
        logger.exception("Gagal memeriksa skema database")
        return {"status": "error", "detail": type(exc).__name__}
    return {
        "status": "ok" if current == head else "needs_migration",
        "current": current,
        "head": head,
    }


def reset_engine() -> None:
    """Untuk pengujian: buang engine global agar konfigurasi baru terbaca."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None
