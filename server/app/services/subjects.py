"""Subjek anonim (`SUB-XXXXXX`). Dibuat dari dashboard admin (arsitektur §16)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import EventSource, Subject, new_subject_id
from app.services.events import record_event

_MAX_ID_ATTEMPTS = 5


def list_subjects(db: Session) -> list[Subject]:
    return list(db.scalars(select(Subject).order_by(Subject.created_at.desc(), Subject.subject_id)))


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
