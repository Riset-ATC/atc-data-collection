"""Sinkronisasi daftar meja dari konfigurasi (`ATC_STATIONS`) ke database."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Station


def sync_stations(db: Session, names: list[str]) -> list[Station]:
    """Tambahkan meja yang belum ada; meja lama tidak dihapus.

    Meja tidak pernah dihapus otomatis karena sesi lama tetap merujuknya.
    Label default: "Meja <urutan>" sesuai urutan di konfigurasi.
    """
    existing = {s.name: s for s in db.scalars(select(Station))}
    for index, name in enumerate(names, start=1):
        if name not in existing:
            station = Station(name=name, label=f"Meja {index}")
            db.add(station)
            existing[name] = station
    db.commit()
    return [existing[n] for n in names]
