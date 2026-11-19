"""Skema dibuat dari migrasi kosong dan cocok dengan models.py (kriteria review C3)."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.models import Base
from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "admin_account",
    "participants",
    "stations",
    "sessions",
    "session_events",
    "recording_segments",
}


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


def test_partial_unique_indexes_exist(migrated_engine):
    with migrated_engine.connect() as conn:
        sql = {
            row[0]: row[1]
            for row in conn.execute(
                text("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='sessions'")
            )
        }
    assert "WHERE status IN ('recording', 'stopping')" in sql["uq_sessions_station_recording"]
    assert "WHERE status IN ('prepared', 'recording', 'stopping')" in sql["uq_sessions_participant_active"]
