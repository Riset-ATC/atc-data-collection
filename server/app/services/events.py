"""Penulisan event log (arsitektur §7). Waktu = jam server (`server_ts`)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import EventSource, SessionEvent
from app.timeutil import ensure_utc


def record_event(
    db: Session,
    *,
    type: str,
    source: EventSource,
    shift_id: str | None = None,
    station_id: int | None = None,
    payload: dict | None = None,
    client_ts: datetime | None = None,
) -> SessionEvent:
    """Tambahkan event ke sesi DB. Commit dilakukan pemanggil, bersama aksi yang dicatat."""
    event = SessionEvent(
        type=type,
        source=source.value,
        shift_id=shift_id,
        station_id=station_id,
        payload=payload,
        client_ts=ensure_utc(client_ts) if client_ts is not None else None,
    )
    db.add(event)
    return event
