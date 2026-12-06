"""Penulisan event log. Waktu = jam server (`server_ts`)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import EventSource, SessionEvent


def record_event(
    db: Session,
    *,
    type: str,
    source: EventSource,
    shift_id: str | None = None,
    station_id: int | None = None,
    payload: dict | None = None,
) -> SessionEvent:
    """Tambahkan event ke sesi DB. Commit dilakukan pemanggil, bersama aksi yang dicatat."""
    event = SessionEvent(
        type=type,
        source=source.value,
        shift_id=shift_id,
        station_id=station_id,
        payload=payload,
    )
    db.add(event)
    return event
