"""Aturan data C3: UTC, kode peserta, batas sesi aktif, integritas relasi."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, StatementError

from app.models import (
    AdminAccount,
    Participant,
    RecordingSegment,
    RecordingSession,
    SessionEvent,
    SessionStatus,
    Station,
    normalize_participant_code,
)
from app.services.stations import sync_stations


def _participant(db, code="P01"):
    p = Participant(code=code)
    db.add(p)
    db.commit()
    return p


def _station(db, name="meja1"):
    return sync_stations(db, [name])[0]


def _session(db, participant, station, status=SessionStatus.PREPARED):
    s = RecordingSession(
        participant=participant, station=station, status=status.value, target_duration_min=120
    )
    db.add(s)
    db.commit()
    return s


# ---- Kode peserta ----------------------------------------------------------


@pytest.mark.parametrize("raw, expected", [("P01", "P01"), (" p07 ", "P07"), ("P101", "P101")])
def test_participant_code_normalized(raw, expected):
    assert normalize_participant_code(raw) == expected


@pytest.mark.parametrize("raw", ["", "P1", "P1234", "X01", "P0A", "../P01", "P01/..", "Budi"])
def test_participant_code_rejected(raw):
    with pytest.raises(ValueError):
        normalize_participant_code(raw)


def test_participant_code_check_constraint_in_database(db):
    """Walau validator Python dilewati (SQL mentah), database tetap menolak."""
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO participants (code, created_at) VALUES ('../x', '2026-01-01')"))
    db.rollback()


def test_participant_code_unique(db):
    _participant(db, "P01")
    db.add(Participant(code="p01"))  # dinormalisasi menjadi P01 -> duplikat
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---- Waktu UTC -------------------------------------------------------------


def test_timestamps_roundtrip_as_utc_with_microseconds(db):
    p = _participant(db)
    s = _session(db, p, _station(db))
    wib = timezone(timedelta(hours=7))
    s.first_segment_at = datetime(2026, 11, 20, 15, 0, 0, 123456, tzinfo=wib)
    db.commit()
    db.expire_all()

    loaded = db.get(RecordingSession, s.id)
    assert loaded.first_segment_at == datetime(2026, 11, 20, 8, 0, 0, 123456, tzinfo=timezone.utc)
    assert loaded.first_segment_at.tzinfo is timezone.utc
    assert loaded.created_at.tzinfo is timezone.utc


def test_naive_datetime_rejected(db):
    p = _participant(db)
    s = _session(db, p, _station(db))
    s.first_segment_at = datetime(2026, 11, 20, 8, 0, 0)  # naif
    with pytest.raises(StatementError):
        db.commit()
    db.rollback()


# ---- Batas sesi aktif ------------------------------------------------------


def test_station_allows_only_one_recording_session(db):
    station = _station(db)
    _session(db, _participant(db, "P01"), station, SessionStatus.RECORDING)
    with pytest.raises(IntegrityError):
        _session(db, _participant(db, "P02"), station, SessionStatus.STOPPING)
    db.rollback()


def test_station_may_have_prepared_session_while_recording(db):
    station = _station(db)
    _session(db, _participant(db, "P01"), station, SessionStatus.RECORDING)
    _session(db, _participant(db, "P02"), station, SessionStatus.PREPARED)


def test_participant_allows_only_one_active_session(db):
    meja1, meja2 = sync_stations(db, ["meja1", "meja2"])
    p = _participant(db)
    _session(db, p, meja1, SessionStatus.PREPARED)
    with pytest.raises(IntegrityError):
        _session(db, p, meja2, SessionStatus.PREPARED)
    db.rollback()


def test_finished_sessions_do_not_block_new_ones(db):
    station = _station(db)
    p = _participant(db)
    for status in (SessionStatus.FINALIZED, SessionStatus.CANCELLED, SessionStatus.ERROR, SessionStatus.FINALIZED):
        _session(db, p, station, status)
    _session(db, p, station, SessionStatus.RECORDING)
    assert len(db.scalars(select(RecordingSession)).all()) == 5


def test_status_transition_into_conflict_rejected(db):
    """Batas juga berlaku saat status diubah, bukan hanya saat insert."""
    station = _station(db)
    _session(db, _participant(db, "P01"), station, SessionStatus.RECORDING)
    other = _session(db, _participant(db, "P02"), station, SessionStatus.PREPARED)
    other.status = SessionStatus.RECORDING.value
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_invalid_status_rejected(db):
    s = _session(db, _participant(db), _station(db))
    s.status = "paused"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---- Integritas lain --------------------------------------------------------


def test_foreign_keys_enforced(db):
    db.add(RecordingSession(participant_id=999, station_id=999, target_duration_min=120))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_only_one_admin_account(db):
    db.add(AdminAccount(username="peneliti", password_hash="x"))
    db.commit()
    db.add(AdminAccount(id=2, username="lain", password_hash="y"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_segment_file_path_unique(db):
    s = _session(db, _participant(db), _station(db), SessionStatus.RECORDING)
    path = f"P01/{s.id}/meja1_2026-11-20_08-00-00-123456.mp4"
    db.add(RecordingSegment(session_id=s.id, file_path=path))
    db.commit()
    db.add(RecordingSegment(session_id=s.id, file_path=path))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_event_payload_json_and_optional_session(db):
    station = _station(db)
    db.add(SessionEvent(type="stream_unavailable", source="mediamtx", station_id=station.id, payload={"path": "meja1"}))
    db.commit()
    ev = db.scalars(select(SessionEvent)).one()
    assert ev.session_id is None
    assert ev.payload == {"path": "meja1"}
    assert ev.server_ts.tzinfo is timezone.utc


def test_event_source_restricted(db):
    db.add(SessionEvent(type="x", source="hacker"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---- Meja --------------------------------------------------------------------


def test_sync_stations_idempotent_and_labeled(db):
    first = sync_stations(db, ["meja1", "meja2"])
    again = sync_stations(db, ["meja1", "meja2"])
    assert [s.id for s in first] == [s.id for s in again]
    assert [s.label for s in again] == ["Meja 1", "Meja 2"]
    assert len(db.scalars(select(Station)).all()) == 2


@pytest.mark.parametrize("name", ["Meja1", "meja 1", "../x", "", "1meja"])
def test_station_name_validated(name):
    with pytest.raises(ValueError):
        Station(name=name, label="x")
