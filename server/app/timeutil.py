"""Utilitas waktu. Seluruh waktu di sistem ini adalah jam server dalam UTC (arsitektur §7)."""

from datetime import datetime, timezone


def utc_now() -> datetime:
    """Waktu server sekarang, UTC, timezone-aware, presisi mikrodetik."""
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    """Tolak datetime naif; konversi datetime ber-zona waktu ke UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime harus timezone-aware (naif tidak diizinkan)")
    return value.astimezone(timezone.utc)
