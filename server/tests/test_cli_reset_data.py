"""`python -m app.cli reset-data`: mengosongkan data uji coba sebelum pengambilan data sungguhan (23/11)."""

from __future__ import annotations

from sqlalchemy import MetaData, func, select, text
from sqlalchemy.orm import Session

from app import cli
from app.db import get_engine
from app.models import AdminAccount, Shift, ShiftStatus, Station


def make_shift(admin_client) -> str:
    a = admin_client.post("/api/admin/subjects", json={"note": "Budi"}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    return admin_client.post("/api/admin/shifts", json={"label": "Uji", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]


def row_counts() -> dict[str, int]:
    meta = MetaData()
    meta.reflect(bind=get_engine())
    with get_engine().connect() as conn:
        return {t: conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar_one() for t in meta.tables}


def test_dry_run_deletes_nothing(admin_client, capsys):
    make_shift(admin_client)
    before = row_counts()
    assert cli.main(["reset-data"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "subjects" in out and "shifts" in out and "Belum ada yang dihapus" in out
    assert "admin_account" not in out.split("Dipertahankan:")[0], "akun admin tidak masuk daftar hapus"
    assert row_counts() == before


def test_yes_empties_everything_but_admin_and_stations(admin_client, capsys):
    make_shift(admin_client)
    admin_client.post("/api/admin/pvt-access/code")
    assert cli.main(["reset-data", "--yes"]) == cli.EXIT_OK
    counts = row_counts()
    kept = {"admin_account", "stations", "alembic_version"}
    assert {t: n for t, n in counts.items() if t not in kept and n} == {}, "semua tabel data uji kosong"
    with Session(get_engine()) as db:
        assert db.scalar(select(func.count()).select_from(AdminAccount)) == 1
        assert {s.name for s in db.scalars(select(Station))} == {"meja1", "meja2"}
    # Admin tetap bisa login dan langsung membuat shift baru.
    assert admin_client.get("/api/admin/shifts").status_code == 200
    make_shift(admin_client)
    assert "Selesai:" in capsys.readouterr().out


def test_refuses_while_recording(admin_client, capsys):
    sid = make_shift(admin_client)
    with Session(get_engine()) as db:
        db.get(Shift, sid).status = ShiftStatus.STOPPING.value
        db.commit()
    before = row_counts()
    assert cli.main(["reset-data", "--yes"]) == cli.EXIT_RECORDING
    assert "DIBATALKAN" in capsys.readouterr().err
    assert row_counts() == before
