"""`python -m app.cli recording-status`: pengaman deploy/update.sh (C9).

Exit 0 bila aman di-update/restart; exit 3 bila ada shift merekam atau sedang dihentikan.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app import cli
from app.db import get_engine
from app.models import Shift, ShiftStatus


def test_recording_status_guard(admin_client, capsys):
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    sid = admin_client.post("/api/admin/shifts", json={"label": "Guard", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]

    assert cli.main(["recording-status"]) == cli.EXIT_OK, "shift prepared tidak menghalangi update"
    for status in (ShiftStatus.RECORDING, ShiftStatus.STOPPING):
        with Session(get_engine()) as db:
            db.get(Shift, sid).status = status.value
            db.commit()
        capsys.readouterr()
        assert cli.main(["recording-status"]) == cli.EXIT_RECORDING
        assert f"SEDANG MEREKAM: {sid}" in capsys.readouterr().out
    with Session(get_engine()) as db:
        db.get(Shift, sid).status = ShiftStatus.FINALIZED.value
        db.commit()
    assert cli.main(["recording-status"]) == cli.EXIT_OK


def test_recording_status_fresh_database():
    # Database belum pernah dimigrasikan (instalasi baru): aman, tidak ada shift.
    assert cli.main(["recording-status"]) == cli.EXIT_OK
