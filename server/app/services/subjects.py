"""Subjek anonim (`SUB-XXXXXX`), dibuat dari dashboard admin."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import EventSource, ShiftAssignment, Subject, new_subject_id
from app.models_labeling import EyeCalibration, PerclosWindow
from app.models_pvt import PvtResult
from app.services.events import record_event

_MAX_ID_ATTEMPTS = 5


class SubjectError(Exception):
    status = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SubjectNotFound(SubjectError):
    status = 404


class SubjectInvalid(SubjectError):
    status = 422


class SubjectConflict(SubjectError):
    status = 409


def list_subjects(db: Session) -> list[Subject]:
    return list(db.scalars(select(Subject).order_by(Subject.created_at.desc(), Subject.subject_id)))


def update_subject(db: Session, subject_id: str, note: str | None) -> Subject:
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise SubjectNotFound(f"Partisipan {subject_id} tidak ditemukan")
    try:
        subject.note = note
    except ValueError as exc:
        raise SubjectInvalid(str(exc)) from exc
    record_event(
        db,
        type="subject_updated",
        source=EventSource.ADMIN,
        payload={"subject_id": subject.subject_id, "note": subject.note},
    )
    db.commit()
    return subject


def delete_subject(db: Session, subject_id: str) -> None:
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise SubjectNotFound(f"Partisipan {subject_id} tidak ditemukan")
    references = (
        select(ShiftAssignment.id).where(ShiftAssignment.subject_id == subject_id).limit(1),
        select(EyeCalibration.calibration_id).where(EyeCalibration.subject_id == subject_id).limit(1),
        select(PerclosWindow.id).where(PerclosWindow.participant_id == subject_id).limit(1),
        select(PvtResult.pvt_result_id).where(PvtResult.subject_id == subject_id).limit(1),
    )
    if any(db.scalar(query) is not None for query in references):
        raise SubjectConflict(
            "Partisipan sudah dipakai pada data shift, PVT, atau pelabelan dan tidak dapat dihapus."
        )
    record_event(
        db,
        type="subject_deleted",
        source=EventSource.ADMIN,
        payload={"subject_id": subject.subject_id, "note": subject.note},
    )
    db.delete(subject)
    db.commit()


def create_subject(db: Session, note: str | None = None) -> Subject:
    """Buat subjek dengan ID acak. Tabrakan ID (sangat jarang) dicoba ulang."""
    for _ in range(_MAX_ID_ATTEMPTS):
        subject = Subject(subject_id=new_subject_id(), note=note)
        db.add(subject)
        record_event(
            db,
            type="subject_created",
            source=EventSource.ADMIN,
            payload={"subject_id": subject.subject_id, "note": subject.note},
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        return subject
    raise RuntimeError("Gagal membuat subject_id unik")
