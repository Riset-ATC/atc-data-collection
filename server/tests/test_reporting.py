"""Status & ekspor kuesioner/PVT per shift untuk dashboard admin (K3).

Port `src/services/reporting.js` (sessionStatus, ekspor JSON/CSV) dan `pvtStatusFor` branch
`test-questionnaire`, dengan unit = shift (sesi 1..N, dua meja; sesi fleksibel 24/11).
"""

from __future__ import annotations

import json
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.services import pvt, reporting
from app.services import questionnaire as q
from test_pvt import body as pvt_body
from test_questionnaire import (  # noqa: F401  (fixture `shift` dipakai lewat nama)
    MIN,
    SEC,
    T0,
    Clock,
    assignment_id,
    begin,
    call,
    complete_current,
    current,
    kss_on,
    shift,
    tick,
)


def status(shift_id: str, now) -> dict:  # noqa: ANN001
    with Session(get_engine(), expire_on_commit=False) as db:
        return reporting.shift_questionnaire(db, shift_id, now)


def export_json(shift_id: str, now) -> dict:  # noqa: ANN001
    with Session(get_engine(), expire_on_commit=False) as db:
        return reporting.export_shift_json(db, shift_id, now)


def export_csv(shift_id: str, table: str) -> str:
    with Session(get_engine(), expire_on_commit=False) as db:
        return reporting.export_shift_csv(db, shift_id, table)


def record_pvt(b: dict, now) -> dict:  # noqa: ANN001
    with Session(get_engine(), expire_on_commit=False) as db:
        return pvt.record_result(db, get_settings(), b, now)


def by_seat(st: dict) -> dict:
    return {(p["seq"], p["station"]): p for p in st["participants"]}


def test_status_before_start_waits_for_session(shift):
    st = status(shift["shift_id"], T0)
    assert len(st["participants"]) == 2, "sesi 1 × 2 meja; sesi berikutnya dibuat saat Ganti sesi"
    assert {p["schedule_state"] for p in st["participants"]} == {"WAITING_SESSION"}
    assert {p["baseline_status"] for p in st["participants"]} == {"NOT_AVAILABLE"}
    seats = by_seat(st)
    assert seats[(1, "meja1")]["subject_id"] == shift["A"] and seats[(1, "meja2")]["subject_id"] == shift["B"]
    assert seats[(1, "meja1")]["session_id"] == f"{shift['shift_id']}-S1"
    assert st["protocol"]["period_ms"] == 15 * 60_000 and st["test_mode"] is False
    assert [x["subject_id"] for x in st["pvt"]] == [shift["A"], shift["B"]]
    assert st["pvt"][0]["PRE"] == {"state": "BELUM ADA DATA", "attempts": 0}
    with Session(get_engine()) as db:  # status hanya membaca: tidak membuat baris protokol/peserta
        from app.models_questionnaire import QuestionnaireParticipant

        assert db.query(QuestionnaireParticipant).count() == 0


def test_status_during_session_and_pvt(shift):
    sid = shift["shift_id"]
    pre = record_pvt(pvt_body(shift["A"], sid, "PRE", T0), T0)
    record_pvt(pvt_body(shift["B"], sid, "PRE", T0, status="ABORTED", elapsed_ms=40_000), T0)
    begin(sid, T0)
    clock = Clock(T0)
    tick(clock.now)
    a1 = assignment_id(sid, "meja1")
    complete_current(clock, a1, kss=7, sp7=4)
    # Meja1 menyentuh tablet (heartbeat); meja2 belum.
    call(q.participant_status, a1, clock.now)

    st = status(sid, clock.now)
    m1, m2 = by_seat(st)[(1, "meja1")], by_seat(st)[(1, "meja2")]
    assert (m1["baseline_status"], m1["schedule_state"], m1["online"]) == ("SUBMITTED", "SCHEDULED", True)
    assert m1["current"] is None and m1["next_due_at_utc"] == q.iso(clock.now + 15 * MIN)  # anchor = saat baseline disimpan
    assert m1["counts"] == {"SUBMITTED": 1}
    assert m1["recent"][0]["kss_score"] == 7
    assert (m2["baseline_status"], m2["schedule_state"], m2["online"]) == ("DUE", "WAITING_BASELINE", False)
    assert m2["current"]["kind"] == "BASELINE" and m2["next_due_at_utc"] is None
    assert set(by_seat(st)) == {(1, "meja1"), (1, "meja2")}

    pa, pb = st["pvt"]
    assert pa["PRE"]["state"] == "DITERIMA" and pa["PRE"]["attempts"] == 1
    assert pa["PRE"]["median_rt_ms"] == pre["result"]["median_rt_ms"] == 450
    assert pa["PRE"]["flags"] == ["outcome_recomputed"]
    assert (pb["PRE"]["state"], pb["PRE"]["attempts"]) == ("ABORTED", 1), "percobaan batal ditampilkan apa adanya"
    assert pa["POST"]["state"] == "BELUM ADA DATA"


def test_export_json_and_csv(shift):
    sid = shift["shift_id"]
    record_pvt(pvt_body(shift["A"], sid, "PRE", T0), T0)
    begin(sid, T0)
    clock = Clock(T0)
    tick(clock.now)
    a1 = assignment_id(sid, "meja1")
    complete_current(clock, a1, kss=6, sp7=2)

    out = export_json(sid, clock.now)
    assert out["export_format"] == "atc-shift-questionnaire-export.v1"
    assert out["shift"]["shift_id"] == sid and out["shift"]["protocol"]["period_ms"] == 15 * 60_000
    assert set(out) >= {"participants", "assessments", "reminders", "pvt_results", "pvt_trials", "events"}
    assert len(out["participants"]) == 2
    base = next(a for a in out["assessments"] if a["session_participant_id"] == f"SP-{a1}")
    assert (base["kind"], base["status"], base["kss_score"], base["sp7_score"]) == ("BASELINE", "SUBMITTED", 6, 2)
    assert base["fill_duration_ms"] == 10_000 and base["start_delay_ms"] == 0
    assert base["session_id"] == f"{sid}-S1" and base["slot_code"] == "meja1"
    assert out["pvt_results"][0]["flags"] == ["outcome_recomputed"] and "flags_json" not in out["pvt_results"][0]
    assert len(out["pvt_trials"]) == 6
    types = [e["type"] for e in out["events"]]
    assert "pvt_result_recorded" in types and "assessment_submitted" in types
    submitted = next(e for e in out["events"] if e["type"] == "assessment_submitted")
    assert isinstance(submitted["payload"], dict) and "payload_json" not in submitted
    json.dumps(out)  # bisa diserialisasi

    csv = export_csv(sid, "assessments")
    header, *rows = csv.rstrip("\r\n").split("\r\n")
    assert header.split(",")[:3] == ["session_id", "shift_id", "shift_seq"]
    assert len(rows) == len(out["assessments"])
    assert export_csv(sid, "pvt_trials").count("\r\n") == 1 + 6
    assert '"[""outcome_recomputed""]"' in export_csv(sid, "pvt_results"), "flags_json dikutip"
    assert export_csv(sid, "reminders") == "" or export_csv(sid, "reminders").startswith("session_id,")


def test_csv_cell_rules():
    cell = reporting._csv_cell
    assert cell(None) == "" and cell(True) == "1" and cell(450.0) == "450" and cell(2.258) == "2.258"
    assert cell("=SUM(A1)") == "'=SUM(A1)" and cell("@x") == "'@x" and cell("-cmd") == "'-cmd"
    assert cell("-5") == "-5" and cell(-5) == "-5"
    assert cell('a,"b"') == '"a,""b"""'


def test_http_endpoints(admin_client, shift, client):
    sid = shift["shift_id"]
    r = admin_client.get(f"/api/admin/shifts/{sid}/questionnaire")
    assert r.status_code == 200 and len(r.json()["participants"]) == 2
    assert r.json()["csv_tables"] == ["participants", "assessments", "reminders", "pvt_results", "pvt_trials", "events"]
    assert admin_client.get("/api/admin/shifts/SH-TIDAKADA/questionnaire").status_code == 404

    j = admin_client.get(f"/api/admin/shifts/{sid}/export.json")
    assert j.status_code == 200 and f'filename="{sid}_kuesioner.json"' in j.headers["content-disposition"]
    assert j.json()["shift"]["shift_id"] == sid
    c = admin_client.get(f"/api/admin/shifts/{sid}/export/participants.csv")
    assert c.status_code == 200 and c.headers["content-type"].startswith("text/csv")
    assert c.content.startswith("﻿".encode()) and f'filename="{sid}_participants.csv"' in c.headers["content-disposition"]
    assert c.text.lstrip("﻿").startswith("session_participant_id,session_id,shift_id")
    assert admin_client.get(f"/api/admin/shifts/{sid}/export/rahasia.csv").status_code == 404

    anon = type(client)(client.app)
    for url in (f"/api/admin/shifts/{sid}/questionnaire", f"/api/admin/shifts/{sid}/export.json",
                f"/api/admin/shifts/{sid}/export/events.csv"):
        assert anon.get(url).status_code == 401, url


def test_tablet_rows_include_occupant_questionnaire(admin_client, shift):
    rows = {r["station"]: r for r in admin_client.get("/api/admin/tablets").json()}
    assert rows["meja1"]["occupant"] is None and rows["meja1"]["questionnaire"] is None
    from app.timeutil import utc_now

    now = utc_now()
    begin(shift["shift_id"], now - MIN)
    tick(now)
    rows = {r["station"]: r for r in admin_client.get("/api/admin/tablets").json()}
    qn = rows["meja1"]["questionnaire"]
    assert qn["subject_id"] == shift["A"] and qn["baseline_status"] == "DUE" and qn["current"]["kind"] == "BASELINE"


# ---- Ringkasan mudah dibaca (22/11) ---------------------------------------------------


def summary(shift_id: str, table: str) -> list[list[str]]:
    import csv
    import io

    with Session(get_engine(), expire_on_commit=False) as db:
        text = reporting.export_summary_csv(db, get_settings(), shift_id, table)
    assert text.splitlines()[0].count(";") >= 3 and "," not in text.splitlines()[0], "ringkasan pakai titik koma (23/11)"
    return list(csv.reader(io.StringIO(text), delimiter=";"))


def test_summary_tables_in_wib_with_names(admin_client):
    from sqlalchemy import select

    from app.models import RecordingSegment, SegmentStatus, Station
    from test_questionnaire import change_session

    a = admin_client.post("/api/admin/subjects", json={"note": "Budi"}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={"note": "Citra"}).json()["subject_id"]
    sid = admin_client.post("/api/admin/shifts", json={"label": "Ringkas", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]
    record_pvt(pvt_body(a, sid, "PRE", T0), T0)
    begin(sid, T0)
    clock = Clock(T0)
    tick(clock.now)
    complete_current(clock, assignment_id(sid, "meja1"), kss=6, sp7=2)
    swap = T0 + 60 * MIN
    change_session(sid, swap)  # Ganti sesi tepat di menit 60 (tanpa masa pergantian)
    with Session(get_engine()) as db:
        st = {s.name: s.id for s in db.scalars(select(Station))}
        for k in range(5):
            db.add(RecordingSegment(shift_id=sid, station_id=st["meja1"], file_path=f"{sid}/m1_{k}.mp4",
                                    status=SegmentStatus.COMPLETE.value, file_start_at=T0 + k * 15 * MIN,
                                    duration_s=900.0, size_bytes=170_000_000))
        db.commit()

    sesi = summary(sid, "ringkasan_sesi")
    assert sesi[0] == ["Sesi", "Meja", "Nama subjek", "ID subjek", "Mulai (WIB)", "Selesai (WIB)", "Durasi (menit)"]
    assert sesi[1][:4] == ["Sesi 1", "Meja 1", "Budi", a] and sesi[1][4] == "2026-11-21 08:00:00", "T0 01:00 UTC = 08:00 WIB"
    assert sesi[1][6] == "60"
    assert all(r[0] != "Pergantian operator" for r in sesi), "Ganti sesi tanpa jeda: tidak ada baris pergantian"
    assert [r[:3] for r in sesi if r[0] == "Sesi 2"] == [["Sesi 2", "Meja 1", "Citra"], ["Sesi 2", "Meja 2", "Budi"]]
    assert next(r for r in sesi if r[0] == "Sesi 2")[4] == "2026-11-21 09:00:00"

    kss = summary(sid, "ringkasan_kss_sp7")
    budi = next(r for r in kss[1:] if r[2] == "Budi" and r[4] == "Baseline")
    assert budi[8:11] == ["6", "2", "tersimpan"] and budi[5] == "2026-11-21 08:00:00"

    pvt_rows = summary(sid, "ringkasan_pvt")
    assert pvt_rows[1][:4] == ["Budi", a, "sebelum shift", "diterima"] and pvt_rows[1][6] == "450"

    seg = summary(sid, "ringkasan_segmen")
    assert [r[0] for r in seg[1:]] == ["Sesi 1"] * 4 + ["Sesi 2"], "segmen mulai menit 60 = Sesi 2"
    assert seg[0][1:3] == ["Meja", "Kamera"] and seg[1][2] == "Wajah"
    assert seg[5][3] == "Citra" and seg[1][8] == "15" and seg[1][9] == "170"
    assert seg[0][-2:] == ["Ganti sesi di detik", "Keterangan ganti sesi"]
    assert all(r[-2:] == ["", ""] for r in seg[1:]), "Ganti sesi tepat di batas file: tidak ada penanda"

    r = admin_client.get(f"/api/admin/shifts/{sid}/summary/ringkasan_sesi.csv")
    assert r.status_code == 200 and r.content.startswith("﻿".encode())
    assert f'filename="{sid}_ringkasan_sesi.csv"' in r.headers["content-disposition"]
    assert admin_client.get(f"/api/admin/shifts/{sid}/summary/lain.csv").status_code == 404
    q = admin_client.get(f"/api/admin/shifts/{sid}/questionnaire").json()
    assert q["summary_tables"] == ["ringkasan_sesi", "ringkasan_kss_sp7", "ringkasan_pvt", "ringkasan_segmen"]


def test_summary_csv_quotes_semicolons_but_not_commas():
    rows = [{"Nama subjek": "Budi; pagi", "Catatan": "a,b"}]
    assert reporting.to_csv(rows, ";") == 'Nama subjek;Catatan\r\n"Budi; pagi";a,b\r\n'
    assert reporting.to_csv(rows) == 'Nama subjek,Catatan\r\nBudi; pagi,"a,b"\r\n', "ekspor mentah tetap koma"


def test_segment_summary_marks_session_change_inside_file(admin_client):
    """Ganti sesi manual (24/11) jatuh di tengah file 15 menit: file ditandai detik pergantiannya (25/11)."""
    from sqlalchemy import select

    from app.models import RecordingSegment, SegmentStatus, Station
    from test_questionnaire import change_session

    a = admin_client.post("/api/admin/subjects", json={"note": "Budi"}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={"note": "Citra"}).json()["subject_id"]
    sid = admin_client.post("/api/admin/shifts", json={"label": "Fleksibel", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]
    begin(sid, T0)
    first = T0 + 57 * MIN + 20 * SEC      # di dalam file ke-4 (45:00-60:00), detik 740
    second = T0 + 101 * MIN + 30 * SEC    # di dalam file ke-7 (90:00-105:00), detik 690
    change_session(sid, first)
    change_session(sid, second)
    with Session(get_engine()) as db:
        st = {s.name: s.id for s in db.scalars(select(Station))}
        for k in range(8):
            db.add(RecordingSegment(shift_id=sid, station_id=st["meja1"], file_path=f"{sid}/m1_{k}.mp4",
                                    status=SegmentStatus.COMPLETE.value, file_start_at=T0 + k * 15 * MIN,
                                    duration_s=None if k == 7 else 900.0, size_bytes=1))
        db.commit()

    seg = summary(sid, "ringkasan_segmen")
    marks = [(r[0], r[-2]) for r in seg[1:]]
    assert marks == [("Sesi 1", ""), ("Sesi 1", ""), ("Sesi 1", ""), ("Sesi 1", "740"),
                     ("Sesi 2", ""), ("Sesi 2", ""), ("Sesi 2", "690"), ("Sesi 3", "")]
    assert seg[4][-1] == "Sesi 2 mulai di 12:20 file (2026-11-21 08:57:20 WIB)"
    assert seg[7][-1].startswith("Sesi 3 mulai di 11:30 file")


def test_questionnaire_summary_follows_kss_setting(admin_client, monkeypatch):
    """KSS diarsipkan (30/11): kolom KSS hilang bila ATC_QUESTIONNAIRE_KSS=false, kecuali shift itu punya data KSS."""
    def new_shift(label: str) -> str:
        a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
        b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
        return admin_client.post("/api/admin/shifts", json={"label": label, "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]

    old = new_shift("Lama dengan KSS")  # direkam saat KSS masih dipakai (fixture kss_on)
    begin(old, T0)
    clock = Clock(T0)
    tick(clock.now)
    complete_current(clock, assignment_id(old, "meja1"), kss=6, sp7=4)

    from app.models import Shift, ShiftStatus

    with Session(get_engine()) as db:  # shift lama selesai sebelum shift baru merekam
        db.get(Shift, old).status = ShiftStatus.FINALIZED.value
        db.commit()
    monkeypatch.setenv("ATC_QUESTIONNAIRE_KSS", "false")
    get_settings.cache_clear()
    fresh = new_shift("Baru tanpa KSS")
    t1 = T0 + 120 * MIN
    begin(fresh, t1)
    clock = Clock(t1)
    tick(clock.now)
    a = current(assignment_id(fresh, "meja1"))
    call(q.start_assessment, assignment_id(fresh, "meja1"), a.assessment_id, {}, clock.now)
    call(q.submit_assessment, assignment_id(fresh, "meja1"), a.assessment_id, {"sp7_score": 2}, "sp7-only-key", clock.now)
    with Session(get_engine()) as db:
        assert reporting.summary_table_names(db, get_settings(), reporting.get_shift(db, fresh))[1] == "ringkasan_sp7"
        assert reporting.summary_table_names(db, get_settings(), reporting.get_shift(db, old))[1] == "ringkasan_kss_sp7"
    assert "KSS (1-9)" not in summary(fresh, "ringkasan_sp7")[0]
    assert "KSS (1-9)" in summary(old, "ringkasan_kss_sp7")[0], "data KSS lama tetap tampil"
    assert admin_client.get("/api/ui-config").json()["questionnaire_kss"] is False
