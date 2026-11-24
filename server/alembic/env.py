"""Lingkungan Alembic.

Lokasi database diambil dari konfigurasi aplikasi (ATC_DB_PATH/ATC_DATA_DIR).
Pengujian dapat menimpanya lewat `config.attributes["db_path"]`.
Engine dibuat dengan PRAGMA yang sama dengan aplikasi (WAL, foreign_keys).
"""

from logging.config import fileConfig
from pathlib import Path

from alembic import context

from app.config import get_settings
from app.db import make_engine
from app.models import Base

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):  # noqa: ANN001
    """Tulis UTCDateTime sebagai sa.DateTime() di file migrasi.

    Migrasi tidak boleh bergantung pada kode aplikasi yang bisa berubah;
    di tingkat database kolomnya memang DATETIME biasa (konversi UTC dilakukan
    di Python oleh UTCDateTime).
    """
    from app.models import UTCDateTime

    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False


def _db_path() -> Path:
    override = config.attributes.get("db_path")
    return Path(override) if override else get_settings().resolved_db_path


def run_migrations_offline() -> None:
    from app.db import sqlite_url

    context.configure(
        url=sqlite_url(_db_path()),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(_db_path())
    try:
        with engine.connect() as connection:
            # Mode batch SQLite membuat ulang tabel (salin → DROP → RENAME). Dengan foreign_keys=ON,
            # DROP tabel induk yang barisnya masih dirujuk (mis. `shifts`) langsung gagal. PRAGMA ini
            # hanya berlaku di luar transaksi, jadi dimatikan sebelum migrasi mulai; keutuhan relasi
            # diperiksa ulang dengan `foreign_key_check` sesudahnya (resep Alembic untuk SQLite).
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                # SQLite tidak mendukung sebagian besar ALTER TABLE; mode batch
                # membuat ulang tabel secara aman saat migrasi mengubah kolom.
                render_as_batch=True,
                compare_type=True,
                render_item=render_item,
            )
            with context.begin_transaction():
                context.run_migrations()
                broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
                if broken:
                    # Batalkan seluruh migrasi: lebih baik gagal daripada menyimpan relasi rusak.
                    raise RuntimeError(f"Migrasi merusak relasi foreign key: {broken[:10]}")
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
