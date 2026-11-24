"""Aturan data model shift (C3 → C5): UTC, format ID, batas shift merekam, integritas relasi."""

import string
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, StatementError

from app.models import (
    _CROCKFORD_CLASS,
    CROCKFORD,
    SUBJECT_ID_RE,
    AdminAccount,
    RecordingSegment,
    SessionEvent,
    Shift,
    ShiftAssignment,
    ShiftStatus,
    Station,
    Subject,
    clean_short_text,
    new_shift_id,
    new_subject_id,
)
from app.services.stations import sync_stations


def _subject(db, note=None):
    s = Subject(subject_id=new_subject_id(), note=note)
    db.add(s)
    db.commit()
    return s


def _shift(db, status=ShiftStatus.PREPARED, label="Shift uji"):
    s = Shift(shift_id=new_shift_id(), label=label, status=status.value, session_duration_min=60)
    db.add(s)
    db.commit()
    return s


def _stations(db):
    return sync_stations(db, ["meja1", "meja2"])


# ---- Format ID & teks ------------------------------------------------------


def test_generated_ids_follow_questionnaire_format():
    for _ in range(200):
        assert SUBJECT_ID_RE.fullmatch(new_subject_id())
        sid = new_shift_id()
        assert sid.startswith("SH-") and len(sid) == 11
        assert not set(sid[3:]) & set("ILOU")  # Crockford base32


def test_id_alphabet_same_in_generator_validator_and_database(db):
    """Generator, regex Python, dan CHECK GLOB SQLite menerima huruf yang sama persis.

    Crockford base32 tanpa I, L, O, U (sama dengan branch kuesioner).
    """
    candidates = string.ascii_letters + string.digits
    regex_ok = {c for c in candidates if SUBJECT_ID_RE.fullmatch(f"SUB-{c * 6}")}
    glob_ok = {
        c
        for c in candidates
        if db.execute(text("SELECT :v GLOB :p"), {"v": c, "p": _CROCKFORD_CLASS}).scalar()
    }
    assert regex_ok == glob_ok == set(CROCKFORD)
    assert not set("ILOUilou") & regex_ok


@pytest.mark.parametrize("bad", ["SUB-OOOOOO", "SUB-UUUUUU", "SUB-12345", "SUB-1234567", "sub-ABCDEF", "SUB-ABCDEI", "../x", "P01"])
def test_subject_id_rejected_by_validator(bad):
    with pytest.raises(ValueError):
        Subject(subject_id=bad)


def test_subject_id_check_constraint_in_database(db):
    """Walau validator Python dilewati (SQL mentah), database tetap menolak."""
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO subjects (subject_id, created_at) VALUES ('../x', '2026-01-01')"))
    db.rollback()


def test_shift_id_check_constraint_in_database(db):
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                "INSERT INTO shifts (shift_id, label, status, session_duration_min, sessions_per_shift,"
                " test_mode, created_at) VALUES ('SH-1', 'x', 'prepared', 60, 2, 0, '2026-01-01')"
            )
        )
    db.rollback()


@pytest.mark.parametrize("value, expected", [("  Kelompok A ", "Kelompok A"), ("", None), (None, None), ("AB-1 (pagi)", "AB-1 (pagi)")])
def test_short_text_cleaned(value, expected):
    assert clean_short_text(value, field="x", max_len=80) == expected


@pytest.mark.parametrize("value", ["<script>", "a" * 81, "nama@email", "x\ny"])
def test_short_text_rejected(value):
    with pytest.raises(ValueError):
        clean_short_text(value, field="x", max_len=80)


def test_shift_label_required():
    with pytest.raises(ValueError):
        Shift(label="   ")


# ---- Waktu UTC -------------------------------------------------------------


def test_timestamps_roundtrip_as_utc_with_microseconds(db):
    s = _shift(db)
    wib = timezone(timedelta(hours=7))
    s.first_segment_at = datetime(2026, 11, 20, 15, 0, 0, 123456, tzinfo=wib)
    db.commit()
    db.expire_all()

    loaded = db.get(Shift, s.shift_id)
    assert loaded.first_segment_at == datetime(2026, 11, 20, 8, 0, 0, 123456, tzinfo=timezone.utc)
    assert loaded.first_segment_at.tzinfo is timezone.utc
    assert loaded.created_at.tzinfo is timezone.utc


def test_naive_datetime_rejected(db):
    s = _shift(db)
    s.first_segment_at = datetime(2026, 11, 20, 8, 0, 0)  # naif
    with pytest.raises(StatementError):
        db.commit()
    db.rollback()


# ---- Batas shift merekam ---------------------------------------------------


def test_recording_lock_follows_status(db):
    s = _shift(db)
    assert s.recording_lock is None
    s.status = ShiftStatus.RECORDING.value
    assert s.recording_lock == 1
    s.status = ShiftStatus.FINALIZED.value
    assert s.recording_lock is None


def test_only_one_shift_recording_or_stopping(db):
    _shift(db, ShiftStatus.RECORDING)
    with pytest.raises(IntegrityError):
        _shift(db, ShiftStatus.STOPPING)
    db.rollback()


def test_prepared_shifts_allowed_while_recording(db):
    _shift(db, ShiftStatus.RECORDING)
    _shift(db, ShiftStatus.PREPARED)
    _shift(db, ShiftStatus.PREPARED)
    for status in (ShiftStatus.FINALIZED, ShiftStatus.CANCELLED, ShiftStatus.ERROR):
        _shift(db, status)
    assert len(db.scalars(select(Shift)).all()) == 6


def test_status_transition_into_conflict_rejected(db):
    """Batas juga berlaku saat status diubah, bukan hanya saat insert."""
    _shift(db, ShiftStatus.RECORDING)
    other = _shift(db)
    other.status = ShiftStatus.RECORDING.value
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_recording_lock_cannot_be_bypassed_with_raw_sql(db):
    s = _shift(db)
    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE shifts SET status = 'recording' WHERE shift_id = :id"), {"id": s.shift_id})
    db.rollback()


def test_invalid_status_rejected(db):
    s = _shift(db)
    s.status = "paused"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_sessions_per_shift_unlimited_but_positive(db):
    s = _shift(db)
    s.sessions_per_shift = 7  # sesi fleksibel (24/11): jumlah sesi tidak dibatasi
    db.commit()
    s.sessions_per_shift = 0
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_max_duration_must_be_positive(db):
    s = _shift(db)
    s.max_duration_min = 0
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---- Penugasan meja --------------------------------------------------------


def test_assignment_station_unique_per_session(db):
    meja1, _ = _stations(db)
    shift, a, b = _shift(db), _subject(db), _subject(db)
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=1, station_id=meja1.id, subject_id=a.subject_id))
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=1, station_id=meja1.id, subject_id=b.subject_id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_assignment_subject_unique_per_session(db):
    meja1, meja2 = _stations(db)
    shift, a = _shift(db), _subject(db)
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=1, station_id=meja1.id, subject_id=a.subject_id))
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=1, station_id=meja2.id, subject_id=a.subject_id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_same_subject_allowed_in_other_session_of_shift(db):
    meja1, meja2 = _stations(db)
    shift, a = _shift(db), _subject(db)
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=1, station_id=meja1.id, subject_id=a.subject_id))
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=2, station_id=meja2.id, subject_id=a.subject_id))
    db.commit()


def test_assignment_seq_positive_and_unlimited(db):
    meja1, _ = _stations(db)
    shift, a = _shift(db), _subject(db)
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=5, station_id=meja1.id, subject_id=a.subject_id))
    db.commit()
    db.add(ShiftAssignment(shift_id=shift.shift_id, seq=0, station_id=meja1.id, subject_id=a.subject_id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---- Integritas lain --------------------------------------------------------


def test_foreign_keys_enforced(db):
    db.add(ShiftAssignment(shift_id="SH-00000000", seq=1, station_id=999, subject_id="SUB-000000"))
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


def test_segment_requires_station_and_unique_path(db):
    meja1, _ = _stations(db)
    s = _shift(db, ShiftStatus.RECORDING)
    path = f"{s.shift_id}/meja1_2026-11-20_08-00-00-123456.mp4"
    db.add(RecordingSegment(shift_id=s.shift_id, station_id=meja1.id, file_path=path))
    db.commit()
    db.add(RecordingSegment(shift_id=s.shift_id, station_id=meja1.id, file_path=path))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(RecordingSegment(shift_id=s.shift_id, file_path="lain.mp4"))  # tanpa meja
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_event_payload_json_and_optional_shift(db):
    meja1, _ = _stations(db)
    db.add(SessionEvent(type="stream_unavailable", source="mediamtx", station_id=meja1.id, payload={"path": "meja1"}))
    db.commit()
    ev = db.scalars(select(SessionEvent)).one()
    assert ev.shift_id is None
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
