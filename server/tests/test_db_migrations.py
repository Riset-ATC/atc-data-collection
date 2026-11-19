"""Skema dibuat dari migrasi kosong dan cocok dengan models.py (kriteria review C3, C5)."""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.db import make_engine
from app.models import Base
from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "admin_account",
    "subjects",
    "stations",
    "shifts",
    "shift_assignments",
    "session_events",
    "recording_segments",
}
V1_TABLES = {"admin_account", "participants", "stations", "sessions", "session_events", "recording_segments"}


def test_upgrade_from_empty_creates_schema_at_head(migrated_engine, db_path):
    tables = set(inspect(migrated_engine).get_table_names())
    assert EXPECTED_TABLES <= tables
    head = ScriptDirectory.from_config(alembic_config(db_path)).get_current_head()
    with migrated_engine.connect() as conn:
        assert MigrationContext.configure(conn).get_current_revision() == head


def test_single_migration_head(db_path):
    """Pengaman merge antar-branch (arsitektur §18.2).

    Bila dua branch sama-sama menambah migrasi dari revisi yang sama, hasil merge
    punya dua head dan `alembic upgrade head` gagal. Perbaiki dengan me-rebase
    migrasi branch yang di-merge belakangan (set `down_revision` ke head `main`).
    """
    heads = ScriptDirectory.from_config(alembic_config(db_path)).get_heads()
    assert len(heads) == 1, f"Migrasi Alembic punya lebih dari satu head: {heads}"


def test_models_match_migrations(migrated_engine):
    """Tidak boleh ada perubahan models.py yang belum dibuatkan migrasinya."""
    with migrated_engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_downgrade_to_base_and_upgrade_again(migrated_engine, db_path):
    cfg = alembic_config(db_path)
    command.downgrade(cfg, "base")
    assert set(inspect(migrated_engine).get_table_names()) <= {"alembic_version"}
    command.upgrade(cfg, "head")
    assert EXPECTED_TABLES <= set(inspect(migrated_engine).get_table_names())


def test_connection_pragmas(migrated_engine):
    with migrated_engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 5000
        assert conn.execute(text("PRAGMA synchronous")).scalar() == 2  # FULL


def test_recording_lock_constraints_exist(migrated_engine):
    with migrated_engine.connect() as conn:
        ddl = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='shifts'")).scalar()
    assert "uq_shifts_recording_lock" in ddl
    assert "ck_shifts_recording_lock" in ddl


# ---- Migrasi 0002 (model shift) ----------------------------------------------


def _at_0001(db_path):
    cfg = alembic_config(db_path)
    command.upgrade(cfg, "0001")
    return cfg


def test_upgrade_0001_to_0002_replaces_session_tables(db_path):
    cfg = _at_0001(db_path)
    engine = make_engine(db_path)
    try:
        assert V1_TABLES <= set(inspect(engine).get_table_names())
        command.upgrade(cfg, "0002")
        tables = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES <= tables
        assert not {"participants", "sessions"} & tables
        # Kolom jadwal PVT desain lama ikut hilang.
        shift_cols = {c["name"] for c in inspect(engine).get_columns("shifts")}
        assert not {"planned_start", "planned_end", "pvt_duration_min", "pvt_buffer_min"} & shift_cols
    finally:
        engine.dispose()


def test_upgrade_keeps_admin_account_and_stations(db_path):
    cfg = _at_0001(db_path)
    engine = make_engine(db_path)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO admin_account (id, username, password_hash, created_at, updated_at)"
                              " VALUES (1, 'admin', 'h', '2026-01-01', '2026-01-01')"))
            conn.execute(text("INSERT INTO stations (name, label, created_at) VALUES ('meja1', 'Meja 1', '2026-01-01')"))
        command.upgrade(cfg, "0002")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT username FROM admin_account")).scalar() == "admin"
            assert conn.execute(text("SELECT name FROM stations")).scalar() == "meja1"
    finally:
        engine.dispose()


def test_upgrade_refuses_when_old_session_data_exists(db_path):
    cfg = _at_0001(db_path)
    engine = make_engine(db_path)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO participants (code, created_at) VALUES ('P01', '2026-01-01')"))
        with pytest.raises(RuntimeError, match="participants"):
            command.upgrade(cfg, "0002")
        # Tidak ada yang berubah: data lama tetap ada, revisi tetap 0001.
        with engine.connect() as conn:
            assert conn.execute(text("SELECT code FROM participants")).scalar() == "P01"
            assert MigrationContext.configure(conn).get_current_revision() == "0001"
    finally:
        engine.dispose()


def test_downgrade_0002_refuses_when_shift_data_exists(migrated_engine, db_path):
    with migrated_engine.begin() as conn:
        conn.execute(text("INSERT INTO subjects (subject_id, created_at) VALUES ('SUB-ABC123', '2026-01-01')"))
    with pytest.raises(RuntimeError, match="subjects"):
        command.downgrade(alembic_config(db_path), "0001")
    with migrated_engine.connect() as conn:
        assert MigrationContext.configure(conn).get_current_revision() == "0002"


def test_downgrade_0002_restores_0001_schema(migrated_engine, db_path):
    command.downgrade(alembic_config(db_path), "0001")
    tables = set(inspect(migrated_engine).get_table_names())
    assert V1_TABLES <= tables
    assert not {"subjects", "shifts", "shift_assignments"} & tables
    with migrated_engine.connect() as conn:
        sql = {
            row[0]: row[1]
            for row in conn.execute(
                text("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='sessions'")
            )
        }
    assert "WHERE status IN ('recording', 'stopping')" in sql["uq_sessions_station_recording"]
    assert "WHERE status IN ('prepared', 'recording', 'stopping')" in sql["uq_sessions_participant_active"]
