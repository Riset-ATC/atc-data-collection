"""Bentuk respons API untuk subjek, shift, dan event (C5)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models import RecordingSegment, SessionEvent, Shift, Subject


class SubjectOut(BaseModel):
    subject_id: str
    note: str | None
    created_at: datetime

    @classmethod
    def of(cls, subject: Subject) -> SubjectOut:
        return cls(subject_id=subject.subject_id, note=subject.note, created_at=subject.created_at)


class AssignmentOut(BaseModel):
    seq: int
    station: str
    station_label: str
    subject_id: str
    subject_note: str | None
    starts_at: datetime | None
    ends_at: datetime | None


class ShiftOut(BaseModel):
    shift_id: str
    label: str
    note: str | None
    status: str
    test_mode: bool
    session_duration_min: int
    # Jumlah sesi yang sudah dibuat (1 saat dibuat, +1 tiap Ganti sesi).
    sessions_per_shift: int
    max_duration_min: int | None
    created_at: datetime
    start_requested_at: datetime | None
    first_segment_at: datetime | None
    swap_at: datetime | None
    auto_stop_at: datetime | None
    stop_requested_at: datetime | None
    finalized_at: datetime | None
    stop_reason: str | None
    error_message: str | None
    recording_dir: str | None
    # Nomor sesi yang sedang berjalan; None bila belum mulai/sudah berhenti.
    current_seq: int | None
    # Waktu mulai sesi yang sedang berjalan (untuk durasi sesi di Monitor).
    current_session_started_at: datetime | None
    assignments: list[AssignmentOut]

    @classmethod
    def of(cls, shift: Shift) -> ShiftOut:
        from app.services.lifecycle import current_seq  # hindari impor melingkar

        seq = current_seq(shift.assignments)
        return cls(
            shift_id=shift.shift_id,
            label=shift.label,
            note=shift.note,
            status=shift.status,
            test_mode=shift.test_mode,
            session_duration_min=shift.session_duration_min,
            sessions_per_shift=shift.sessions_per_shift,
            max_duration_min=shift.max_duration_min,
            created_at=shift.created_at,
            start_requested_at=shift.start_requested_at,
            first_segment_at=shift.first_segment_at,
            swap_at=shift.swap_at,
            auto_stop_at=shift.auto_stop_at,
            stop_requested_at=shift.stop_requested_at,
            finalized_at=shift.finalized_at,
            stop_reason=shift.stop_reason,
            error_message=shift.error_message,
            recording_dir=shift.recording_dir,
            current_seq=seq,
            current_session_started_at=min(
                (a.starts_at for a in shift.assignments if a.seq == seq and a.starts_at), default=None
            ),
            assignments=[
                AssignmentOut(
                    seq=a.seq,
                    station=a.station.name,
                    station_label=a.station.label,
                    subject_id=a.subject_id,
                    subject_note=a.subject.note,
                    starts_at=a.starts_at,
                    ends_at=a.ends_at,
                )
                for a in shift.assignments
            ],
        )


class EventOut(BaseModel):
    id: int
    shift_id: str | None
    station: str | None
    type: str
    source: str
    server_ts: datetime
    client_ts: datetime | None
    payload: dict | None

    @classmethod
    def of(cls, event: SessionEvent) -> EventOut:
        return cls(
            id=event.id,
            shift_id=event.shift_id,
            station=event.station.name if event.station else None,
            type=event.type,
            source=event.source,
            server_ts=event.server_ts,
            client_ts=event.client_ts,
            payload=event.payload,
        )


class SegmentOut(BaseModel):
    station: str
    file_path: str
    status: str
    file_start_at: datetime | None
    created_at: datetime
    completed_at: datetime | None
    duration_s: float | None
    size_bytes: int | None

    @classmethod
    def of(cls, segment: RecordingSegment) -> SegmentOut:
        return cls(
            station=segment.station.name,
            file_path=segment.file_path,
            status=segment.status,
            file_start_at=segment.file_start_at,
            created_at=segment.created_at,
            completed_at=segment.completed_at,
            duration_s=segment.duration_s,
            size_bytes=segment.size_bytes,
        )
