"""Skema dibuat dari migrasi kosong dan cocok dengan models.py (kriteria review C3, C5)."""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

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


# ---- 0005: sesi fleksibel (24/11) ----------------------------------------------------------


def _shift_sql(shift_id: str, status: str) -> str:
    lock = "1" if status in ("recording", "stopping") else "NULL"
    return (
        "INSERT INTO shifts (shift_id, label, status, recording_lock, session_duration_min, sessions_per_shift,"
        f" test_mode, created_at) VALUES ('{shift_id}', 'L', '{status}', {lock}, 60, 2, 0, '2026-11-20')"
    )


def _at_0004_with_shifts(db_path, shifts: dict[str, str]):
    """DB pada revisi 0004 dengan shift model lama (sesi 1 + sesi 2 kebalikannya)."""
    cfg = alembic_config(db_path)
    command.upgrade(cfg, "0004")
    engine = make_engine(db_path)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO stations (id, name, label, created_at) VALUES (1, 'meja1', 'Meja 1', '2026-11-20'),"
                          " (2, 'meja2', 'Meja 2', '2026-11-20')"))
        conn.execute(text("INSERT INTO subjects (subject_id, created_at) VALUES ('SUB-AAAAAA', '2026-11-20'),"
                          " ('SUB-BBBBBB', '2026-11-20')"))
        for shift_id, status in shifts.items():
            conn.execute(text(_shift_sql(shift_id, status)))
            started = "'2026-11-20 01:00:00'" if status != "prepared" else "NULL"
            conn.execute(text(
                "INSERT INTO shift_assignments (shift_id, seq, station_id, subject_id, starts_at) VALUES"
                f" ('{shift_id}', 1, 1, 'SUB-AAAAAA', {started}), ('{shift_id}', 1, 2, 'SUB-BBBBBB', {started}),"
                f" ('{shift_id}', 2, 1, 'SUB-BBBBBB', {started}), ('{shift_id}', 2, 2, 'SUB-AAAAAA', {started})"
            ))
    return cfg, engine


def test_upgrade_0005_drops_planned_session_2_only_for_prepared_shifts(db_path):
    cfg, engine = _at_0004_with_shifts(db_path, {"SH-PPPPPPPP": "prepared", "SH-FFFFFFFF": "finalized"})
    try:
        # Baris anak yang merujuk `shifts`: tabel induk dibuat ulang tanpa merusak relasinya.
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO session_events (shift_id, type, source, server_ts)"
                              " VALUES ('SH-FFFFFFFF', 'shift_finalized', 'system', '2026-11-20 03:00:00')"))
        command.upgrade(cfg, "0005")
        with engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_key_check")).all() == []
            assert conn.execute(text("SELECT shift_id FROM session_events")).scalar() == "SH-FFFFFFFF"
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1  # koneksi aplikasi tetap ON
        with engine.connect() as conn:
            seqs = dict(conn.execute(text(
                "SELECT shift_id, group_concat(seq) FROM (SELECT shift_id, seq FROM shift_assignments ORDER BY seq)"
                " GROUP BY shift_id")).all())
            sessions = dict(conn.execute(text("SELECT shift_id, sessions_per_shift FROM shifts")).all())
            max_dur = conn.execute(text("SELECT max_duration_min FROM shifts")).scalars().all()
        assert seqs == {"SH-PPPPPPPP": "1,1", "SH-FFFFFFFF": "1,1,2,2"}  # riwayat shift selesai utuh
        assert sessions == {"SH-PPPPPPPP": 1, "SH-FFFFFFFF": 2}
        assert max_dur == [None, None]
        # Sesi ke-3 kini boleh (dulu ditolak CHECK seq BETWEEN 1 AND 2).
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO shift_assignments (shift_id, seq, station_id, subject_id)"
                              " VALUES ('SH-FFFFFFFF', 3, 1, 'SUB-AAAAAA')"))
            conn.execute(text("UPDATE shifts SET sessions_per_shift = 3 WHERE shift_id = 'SH-FFFFFFFF'"))
    finally:
        engine.dispose()


def test_upgrade_0005_refuses_while_recording(db_path):
    cfg, engine = _at_0004_with_shifts(db_path, {"SH-RRRRRRRR": "recording"})
    try:
        with pytest.raises(RuntimeError, match="SH-RRRRRRRR"):
            command.upgrade(cfg, "0005")
        with engine.connect() as conn:
            assert MigrationContext.configure(conn).get_current_revision() == "0004"
    finally:
        engine.dispose()


def test_downgrade_0005_restores_session_2_and_refuses_more_than_two(db_path):
    cfg, engine = _at_0004_with_shifts(db_path, {"SH-PPPPPPPP": "prepared"})
    try:
        command.upgrade(cfg, "0005")
        command.downgrade(cfg, "0004")
        with engine.connect() as conn:
            plan = conn.execute(text("SELECT seq, station_id, subject_id FROM shift_assignments ORDER BY seq, station_id")).all()
        assert plan == [(1, 1, "SUB-AAAAAA"), (1, 2, "SUB-BBBBBB"), (2, 1, "SUB-BBBBBB"), (2, 2, "SUB-AAAAAA")]

        command.upgrade(cfg, "0005")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO shift_assignments (shift_id, seq, station_id, subject_id)"
                              " VALUES ('SH-PPPPPPPP', 3, 1, 'SUB-AAAAAA')"))
        with pytest.raises(RuntimeError, match="lebih dari 2 sesi"):
            command.downgrade(cfg, "0004")
    finally:
        engine.dispose()


# ---- 0006: kamera atas (28/11) -------------------------------------------------------------


def test_upgrade_0006_tags_old_segments_as_face_camera_and_downgrade_guards_top(db_path):
    cfg, engine = _at_0004_with_shifts(db_path, {"SH-FFFFFFFF": "finalized"})
    try:
        command.upgrade(cfg, "0005")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO recording_segments (shift_id, station_id, file_path, status, created_at)"
                              " VALUES ('SH-FFFFFFFF', 1, 'SH-FFFFFFFF/meja1_x.mp4', 'complete', '2026-11-20')"))
        command.upgrade(cfg, "0006")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT camera FROM recording_segments")).scalar() == "wajah"
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO recording_segments (shift_id, station_id, camera, file_path, status, created_at)"
                              " VALUES ('SH-FFFFFFFF', 1, 'atas', 'SH-FFFFFFFF/meja1_atas_x.mp4', 'complete', '2026-11-20')"))
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(text("UPDATE recording_segments SET camera = 'samping'"))
        with pytest.raises(RuntimeError, match="kamera atas"):
            command.downgrade(cfg, "0005")
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM recording_segments WHERE camera = 'atas'"))
        command.downgrade(cfg, "0005")
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(recording_segments)"))]
        assert "camera" not in cols
    finally:
        engine.dispose()
