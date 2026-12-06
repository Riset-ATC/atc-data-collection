"""Status kuesioner/PVT per shift dan ekspor .xlsx untuk dashboard admin."""

from __future__ import annotations

import re
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from xml.etree import ElementTree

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


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def read_xlsx(content: bytes) -> dict[str, list[list]]:
    """Baca kembali .xlsx: sel waktu jadi teks "YYYY-MM-DD HH:MM:SS.fff", sel tautan jadi (target, teks)."""
    zf = zipfile.ZipFile(BytesIO(content))
    names = [s.get("name") for s in ElementTree.fromstring(zf.read("xl/workbook.xml")).iter(f"{{{NS['m']}}}sheet")]
    out = {}
    for i, name in enumerate(names, start=1):
        rows = []
        for row in ElementTree.fromstring(zf.read(f"xl/worksheets/sheet{i}.xml")).iterfind("m:sheetData/m:row", NS):
            cells: dict[int, object] = {}
            for c in row.iterfind("m:c", NS):
                col = sum((ord(ch) - 64) * 26 ** k for k, ch in enumerate(reversed(re.match(r"[A-Z]+", c.get("r"))[0]))) - 1
                f, v, t = c.find("m:f", NS), c.find("m:v", NS), c.find("m:is/m:t", NS)
                if f is not None:
                    cells[col] = (re.match(r'HYPERLINK\("((?:[^"]|"")*)"', f.text)[1], v.text)
                elif t is not None:
                    cells[col] = t.text
                elif c.get("s") == "2":
                    at = datetime(1899, 12, 30) + timedelta(days=float(v.text))
                    cells[col] = at.isoformat(sep=" ", timespec="milliseconds")
                else:
                    number = float(v.text)
                    cells[col] = int(number) if number.is_integer() else number
            rows.append([cells.get(k) for k in range(max(cells) + 1)] if cells else [])
        out[name] = [r + [None] * (len(rows[0]) - len(r)) for r in rows]  # sel kosong di ujung baris
    return out


def export(shift_id: str) -> dict[str, list[list]]:
    with Session(get_engine(), expire_on_commit=False) as db:
        content, _ = reporting.export_xlsx(db, get_settings(), shift_id)
    return read_xlsx(content)


def test_xlsx_sheets_in_local_time(admin_client):
    from sqlalchemy import select

    from app.models import RecordingSegment, SegmentStatus, Shift, Station
    from test_questionnaire import change_session

    a = admin_client.post("/api/admin/subjects", json={"note": "Budi"}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={"note": "Citra"}).json()["subject_id"]
    sid = admin_client.post("/api/admin/shifts", json={"label": "Ringkas", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]
    record_pvt(pvt_body(a, sid, "PRE", T0), T0)
    record_pvt(pvt_body(b, sid, "PRE", T0, status="ABORTED", elapsed_ms=40_000), T0)
    begin(sid, T0)
    clock = Clock(T0)
    tick(clock.now)
    complete_current(clock, assignment_id(sid, "meja1"), kss=6, sp7=2)
    change_session(sid, T0 + 60 * MIN)
    with Session(get_engine()) as db:
        db.get(Shift, sid).recording_dir = "2026-11-21_Ringkas"
        st = {s.name: s.id for s in db.scalars(select(Station))}
        for k in range(5):
            for cam, name in (("atas", "meja1_atas"), ("wajah", "meja1")):
                db.add(RecordingSegment(
                    shift_id=sid, station_id=st["meja1"], camera=cam, status=SegmentStatus.COMPLETE.value,
                    file_path=f"2026-11-21_Ringkas/Sesi{1 if k < 4 else 2}/Meja1/{cam.capitalize()}/{name}_segmen{k + 1}.mp4",
                    file_start_at=T0 + k * 15 * MIN + timedelta(milliseconds=133), duration_s=900.5,
                ))
        db.commit()

    book = export(sid)
    assert list(book) == ["Video", "Sesi", "Kuesioner", "PVT", "PVT_Stimulus"]

    video = book["Video"]
    assert video[0] == ["Sesi", "Meja", "Kamera", "ID Subjek", "Nama", "Mulai", "Selesai", "Durasi (s)", "File"]
    assert video[1] == [1, "Meja 1", "Wajah", a, "Budi", "2026-11-21 08:00:00.133", "2026-11-21 08:15:00.633", 900.5,
                        ("Sesi1/Meja1/Wajah/meja1_segmen1.mp4", "meja1_segmen1.mp4")], "WIB + ms, tautan relatif folder shift"
    assert [r[2] for r in video[1:9]] == ["Wajah"] * 4 + ["Atas"] * 4, "per kamera, urut waktu"
    assert [r[0] for r in video[1:]] == [1] * 8 + [2] * 2, "segmen mulai menit 60 = Sesi 2"
    assert video[-1][3:5] == [b, "Citra"]

    sesi = book["Sesi"]
    assert sesi[0] == ["Sesi", "Meja", "ID Subjek", "Nama", "Mulai", "Selesai", "Durasi (s)"]
    assert sesi[1] == [1, "Meja 1", a, "Budi", "2026-11-21 08:00:00.000", "2026-11-21 09:00:00.000", 3600]
    assert [r[:4] for r in sesi[3:]] == [[2, "Meja 1", b, "Citra"], [2, "Meja 2", a, "Budi"]]
    assert sesi[3][5] is None, "sesi berjalan: Selesai kosong"

    kuesioner = book["Kuesioner"]
    assert kuesioner[0] == ["Sesi", "Meja", "ID Subjek", "Nama", "Jenis", "Jadwal", "Tersimpan", "SP-7", "KSS", "Status"]
    budi = next(r for r in kuesioner[1:] if r[3] == "Budi" and r[4] == "Baseline" and r[0] == 1)
    assert budi[5] == "2026-11-21 08:00:00.000" and budi[7:] == [2, 6, "Tersimpan"]

    pvt_rows = book["PVT"]
    assert pvt_rows[0] == ["ID Subjek", "Nama", "Fase", "Mulai", "Selesai", "Median RT (ms)", "Lapse",
                           "False Start", "Skor (%)", "Status"]
    assert pvt_rows[1][:6] == [a, "Budi", "Awal", "2026-11-21 07:57:00.000", "2026-11-21 08:00:00.000", 450]
    assert pvt_rows[1][-1] == "Diterima" and pvt_rows[2][-1] == "Dibatalkan"

    stimulus = book["PVT_Stimulus"]
    assert stimulus[0] == ["ID Subjek", "Fase", "No", "Onset (ms)", "RT (ms)", "Hasil"]
    assert len(stimulus) == 1 + 6, "hanya tes yang diterima"
    assert stimulus[1] == [a, "Awal", 1, 3000, 250, "Valid"] and stimulus[2][-1] == "Lapse"
    assert stimulus[4] == [a, "Awal", 4, None, None, "False start"]


def test_xlsx_kss_column_follows_setting(admin_client, monkeypatch):
    """Kolom KSS hilang bila ATC_QUESTIONNAIRE_KSS=false, kecuali shift itu punya data KSS."""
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
    assert "KSS" not in export(fresh)["Kuesioner"][0]
    assert "KSS" in export(old)["Kuesioner"][0], "data KSS lama tetap tampil"
    assert admin_client.get("/api/ui-config").json()["questionnaire_kss"] is False


def test_xlsx_text_is_escaped_and_never_a_formula():
    from app.services.xlsx import Link, Sheet, write_xlsx

    book = read_xlsx(write_xlsx([Sheet("Uji", ["A", "B"], [["=SUM(A1)", Link('a "b".mp4', "x")], ["<&>\x01", None]])]))
    assert book["Uji"] == [["A", "B"], ["=SUM(A1)", ('a ""b"".mp4', "x")], ["<&>", None]]


def test_http_endpoints(admin_client, shift, client):
    sid = shift["shift_id"]
    r = admin_client.get(f"/api/admin/shifts/{sid}/questionnaire")
    assert r.status_code == 200 and len(r.json()["participants"]) == 2
    assert admin_client.get("/api/admin/shifts/SH-TIDAKADA/questionnaire").status_code == 404

    x = admin_client.get(f"/api/admin/shifts/{sid}/export.xlsx")
    assert x.status_code == 200 and x.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert f'filename="{sid}.xlsx"' in x.headers["content-disposition"], "belum diatur: nama file = shift_id"
    assert read_xlsx(x.content)["Sesi"][1][2] == shift["A"]
    assert admin_client.get("/api/admin/shifts/SH-TIDAKADA/export.xlsx").status_code == 404
    for old in ("export.json", "export/events.csv", "summary/ringkasan_sesi.csv"):
        assert admin_client.get(f"/api/admin/shifts/{sid}/{old}").status_code == 404, old

    anon = type(client)(client.app)
    for url in (f"/api/admin/shifts/{sid}/questionnaire", f"/api/admin/shifts/{sid}/export.xlsx"):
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
