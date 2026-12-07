"""Kuesioner KSS/SP-7.

A. Scheduler dan alur assessment di tablet.
B. Sesi kuesioner = sesi shift, tablet per meja.
C. Kontrak HTTP halaman tablet: path, format error, dan file statis.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import SessionEvent, Shift, ShiftAssignment, ShiftStatus, Station
from app.models_questionnaire import Assessment, QuestionnaireParticipant, QuestionnaireProtocol, Reminder
from app.services import questionnaire as q
from app.services.questionnaire import QError

MIN = timedelta(minutes=1)
SEC = timedelta(seconds=1)
T0 = datetime(2026, 11, 21, 1, 0, 0, tzinfo=timezone.utc)


# ---- Alat bantu ---------------------------------------------------------------


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def advance(self, delta: timedelta) -> datetime:
        self.now += delta
        return self.now


@pytest.fixture(autouse=True)
def kss_on(monkeypatch):
    """Tes ini memakai KSS + SP-7; perilaku tanpa KSS diuji dengan `kss_off`."""
    monkeypatch.setenv("ATC_QUESTIONNAIRE_KSS", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def kss_off(monkeypatch):
    monkeypatch.setenv("ATC_QUESTIONNAIRE_KSS", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def shift(admin_client) -> dict:
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    r = admin_client.post("/api/admin/shifts", json={"label": "Shift Uji", "assignments": {"meja1": a, "meja2": b}})
    assert r.status_code == 201, r.text
    return {"shift_id": r.json()["shift_id"], "A": a, "B": b}


def begin(shift_id: str, start: datetime, session_minutes: int = 60) -> None:
    """Shift merekam dan sesi 1 mulai pada `start`; `session_minutes` = auto-stop shift."""
    with Session(get_engine()) as db:
        s = db.get(Shift, shift_id)
        s.status = ShiftStatus.RECORDING.value
        s.first_segment_at = start
        s.auto_stop_at = start + session_minutes * MIN
        for a in s.assignments:
            if a.seq == 1:
                a.starts_at = start
        db.commit()


def end_session(shift_id: str, seq: int, at: datetime) -> None:
    with Session(get_engine()) as db:
        for a in db.scalars(select(ShiftAssignment).where(ShiftAssignment.shift_id == shift_id, ShiftAssignment.seq == seq)):
            a.ends_at = at
        db.commit()


def change_session(shift_id: str, at: datetime) -> None:
    """Peneliti menekan "Ganti sesi" pada `at` (logika lifecycle yang sama, tanpa MediaMTX)."""
    from app.services.lifecycle import Lifecycle, current_seq

    with Session(get_engine()) as db:
        seq = current_seq(list(db.get(Shift, shift_id).assignments))
    Lifecycle(lambda: None)._change_session(shift_id, seq, at)


def tick(now: datetime) -> None:
    with Session(get_engine(), expire_on_commit=False) as db:
        q.tick(db, now)


def run_for(clock: Clock, duration: timedelta, step: timedelta = 1 * SEC) -> None:
    end = clock.now + duration
    while clock.now < end:
        clock.advance(min(step, end - clock.now))
        tick(clock.now)


def assignment_id(shift_id: str, station: str, seq: int = 1) -> int:
    with Session(get_engine()) as db:
        return db.scalars(
            select(ShiftAssignment.id).join(Station).where(
                ShiftAssignment.shift_id == shift_id, ShiftAssignment.seq == seq, Station.name == station
            )
        ).one()


def call(fn, aid: int, *args):  # noqa: ANN001
    """Panggil fungsi service peserta dengan konteks penugasan `aid`."""
    with Session(get_engine(), expire_on_commit=False) as db:
        ctx = q.load_ctx(db, db.get(ShiftAssignment, aid))
        return fn(db, ctx, *args)


def status(aid: int, now: datetime) -> dict:
    return call(q.participant_status, aid, now)


def current(aid: int) -> Assessment | None:
    with Session(get_engine(), expire_on_commit=False) as db:
        return q._active_assessment(db, aid)


def rows(aid: int, kind: str = "PERIODIC") -> list[Assessment]:
    with Session(get_engine(), expire_on_commit=False) as db:
        return list(db.scalars(
            select(Assessment).where(Assessment.assignment_id == aid, Assessment.kind == kind).order_by(Assessment.slot_index)
        ))


def reminders(assessment_id: str, kind: str | None = None) -> list[Reminder]:
    with Session(get_engine(), expire_on_commit=False) as db:
        query = select(Reminder).where(Reminder.assessment_id == assessment_id)
        if kind:
            query = query.where(Reminder.kind == kind)
        return list(db.scalars(query.order_by(Reminder.reminder_no)))


def anchor(aid: int) -> datetime | None:
    with Session(get_engine()) as db:
        return db.get(QuestionnaireParticipant, aid).schedule_anchor_at


def complete_current(clock: Clock, aid: int, fill: timedelta = 10 * SEC, kss: int = 5, sp7: int = 3) -> None:
    a = current(aid)
    call(q.start_assessment, aid, a.assessment_id, {}, clock.now)
    clock.advance(fill)
    call(q.submit_assessment, aid, a.assessment_id, {"kss_score": kss, "sp7_score": sp7}, f"key-{a.assessment_id}", clock.now)


def event_types(**where) -> list[str]:  # noqa: ANN003
    with Session(get_engine()) as db:
        query = select(SessionEvent.type).order_by(SessionEvent.id)
        return list(db.scalars(query))


@pytest.fixture
def started(shift):
    """Sesi 1 berjalan sejak T0 dan scheduler sudah membuat baseline."""
    begin(shift["shift_id"], T0)
    clock = Clock(T0)
    tick(clock.now)
    return shift | {
        "clock": clock,
        "a1": assignment_id(shift["shift_id"], "meja1"),
        "b1": assignment_id(shift["shift_id"], "meja2"),
    }


# =====================================================================================
# A. Scheduler dan assessment
# =====================================================================================


def test_baseline_created_when_session_starts(started):
    base = current(started["a1"])
    assert base.kind == "BASELINE" and base.status == "DUE" and base.slot_index == 0
    assert base.scheduled_at == T0
    assert base.kss_score is None and base.sp7_score is None  # tidak ada skor bawaan


def test_3_two_participants_independent_anchors(started):
    clock, A, B = started["clock"], started["a1"], started["b1"]
    complete_current(clock, A, fill=30 * SEC)  # A submit di T0+30s
    clock.advance(4 * MIN)
    complete_current(clock, B, fill=30 * SEC)  # B submit di T0+5m
    assert anchor(A) == T0 + 30 * SEC
    assert anchor(B) == T0 + 5 * MIN

    run_for(clock, (15 * MIN + 30 * SEC) - 5 * MIN)  # sampai T0 + 15m30s
    assert current(A).kind == "PERIODIC" and current(A).scheduled_at == T0 + 15 * MIN + 30 * SEC
    assert current(B) is None, "B belum jatuh tempo"
    run_for(clock, 4 * MIN + 30 * SEC)  # sampai T0 + 20m
    assert current(B).scheduled_at == T0 + 20 * MIN


def test_4_no_periodic_before_baseline_and_nothing_before_start(shift):
    # Sesi belum mulai: scheduler tidak membuat apa pun.
    clock = Clock(T0 - 20 * MIN)
    run_for(clock, 20 * MIN, 10 * SEC)
    A = assignment_id(shift["shift_id"], "meja1")
    B = assignment_id(shift["shift_id"], "meja2")
    assert current(A) is None
    begin(shift["shift_id"], T0, session_minutes=120)
    tick(clock.now)
    complete_current(clock, A)
    run_for(clock, 61 * MIN, 10 * SEC)
    assert rows(B) == [], "B belum submit baseline → tidak ada slot periodik"
    assert current(B).kind == "BASELINE"
    assert status(B, clock.now)["next_due_at_utc"] is None
    assert len(rows(A)) >= 4, "A tetap berjalan"


def test_5_due_exact_and_late_submit_does_not_shift(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    anc = anchor(A)
    run_for(clock, anc + 15 * MIN - SEC - clock.now)
    assert current(A) is None, "1 detik sebelum due: belum tersedia"
    run_for(clock, SEC)
    slot1 = current(A)
    assert slot1.scheduled_at == anc + 15 * MIN and slot1.available_at == anc + 15 * MIN
    run_for(clock, 9 * MIN)  # submit terlambat 9+ menit
    complete_current(clock, A, fill=60 * SEC)
    run_for(clock, anc + 30 * MIN - clock.now)
    slot2 = current(A)
    assert slot2.slot_index == 2 and slot2.scheduled_at == anc + 30 * MIN


def test_6_reminders_every_2_minutes_until_start(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    due = anchor(A) + 15 * MIN
    run_for(clock, due - clock.now)
    a = current(A)
    run_for(clock, 2 * MIN - SEC)
    assert reminders(a.assessment_id) == [], "belum ada reminder sebelum due+2m"
    run_for(clock, SEC)
    run_for(clock, 4 * MIN)
    rs = reminders(a.assessment_id)
    assert [r.reminder_due_at for r in rs] == [due + 2 * MIN, due + 4 * MIN, due + 6 * MIN]
    assert [r.created_at for r in rs] == [due + 2 * MIN, due + 4 * MIN, due + 6 * MIN]
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    run_for(clock, 6 * MIN, 10 * SEC)
    assert len(reminders(a.assessment_id)) == 3, "tidak ada reminder setelah START"
    assert current(A).reminder_count == 3


def test_8a_unstarted_slot_superseded_by_next(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    run_for(clock, 15 * MIN)
    first = current(A)
    run_for(clock, 15 * MIN)
    all_rows = rows(A)
    assert all_rows[0].assessment_id == first.assessment_id
    assert (all_rows[0].status, all_rows[0].status_reason) == ("MISSED", "superseded_by_next_slot")
    assert all_rows[1].status == "DUE"
    old_max = max(r.reminder_no for r in reminders(first.assessment_id))
    run_for(clock, 5 * MIN)
    assert max(r.reminder_no for r in reminders(first.assessment_id)) == old_max, "reminder slot lama berhenti"


def test_8b_in_progress_kept_next_slot_missed_overlap(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    run_for(clock, 15 * MIN)
    first = current(A)
    call(q.start_assessment, A, first.assessment_id, {}, clock.now)
    run_for(clock, 16 * MIN)
    assert current(A).assessment_id == first.assessment_id, "form yang sedang dikerjakan tetap tampil"
    assert (rows(A)[1].status, rows(A)[1].status_reason) == ("MISSED", "overlap_with_in_progress")
    call(q.submit_assessment, A, first.assessment_id, {"kss_score": 6, "sp7_score": 4}, "overlap-key-1", clock.now)
    assert current(A) is None, "setelah submit tidak muncul form tertunggak"
    run_for(clock, anchor(A) + 45 * MIN - clock.now)
    assert current(A).slot_index == 3


def test_9_defer_stops_reminders_and_resume_without_burst(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    run_for(clock, 15 * MIN)
    a = current(A)
    due = a.scheduled_at
    run_for(clock, 2 * MIN)  # reminder #1
    call(q.defer_assessment, A, a.assessment_id, {"reason": "tugas_operasional"}, clock.now)
    run_for(clock, 7 * MIN)  # due+9m
    assert len(reminders(a.assessment_id, "LATE_START")) == 1, "tidak ada reminder selama DEFERRED"
    call(q.resume_assessment, A, a.assessment_id, clock.now)  # DEFERRED → DUE pada due+9m
    tick(clock.now)
    assert len(reminders(a.assessment_id, "LATE_START")) == 1, "resume tidak menembakkan reminder tertunggak"
    run_for(clock, MIN)  # due+10m → reminder no 5
    last = reminders(a.assessment_id, "LATE_START")[-1]
    assert last.reminder_no == 5 and last.reminder_due_at == due + 10 * MIN

    call(q.defer_assessment, A, a.assessment_id, {"reason": "lainnya", "note": "traffic padat"}, clock.now)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)  # DEFERRED → IN_PROGRESS
    assert current(A).status == "IN_PROGRESS"
    with Session(get_engine()) as db:
        evs = db.scalars(select(SessionEvent).where(SessionEvent.type.in_(["assessment_deferred", "assessment_resumed"]))
                         .order_by(SessionEvent.id)).all()
        assert [e.payload.get("reason") for e in evs if e.type == "assessment_deferred"] == ["tugas_operasional", "lainnya"]
        assert any(e.type == "assessment_resumed" for e in evs)


def test_9c_defer_reminder_once_after_5_minutes(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    run_for(clock, 15 * MIN)
    a = current(A)
    run_for(clock, MIN)
    call(q.defer_assessment, A, a.assessment_id, {"reason": "tugas_operasional"}, clock.now)
    deferred_at = clock.now
    run_for(clock, 5 * MIN - SEC)
    assert reminders(a.assessment_id, "DEFER") == []
    assert status(A, clock.now)["reminder"] is None
    run_for(clock, SEC)
    defers = reminders(a.assessment_id, "DEFER")
    assert len(defers) == 1 and defers[0].reminder_due_at == deferred_at + 5 * MIN
    assert current(A).status == "DEFERRED", "status tetap DEFERRED"
    assert status(A, clock.now)["reminder"]["kind"] == "DEFER"
    run_for(clock, 3 * MIN)
    assert len(reminders(a.assessment_id, "DEFER")) == 1, "hanya satu pengingat per penundaan"
    assert reminders(a.assessment_id, "LATE_START") == []
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    assert status(A, clock.now)["reminder"] is None, "tidak ada pengingat setelah start"
    clock.advance(MIN)
    res = call(q.submit_assessment, A, a.assessment_id, {"kss_score": 5, "sp7_score": 3}, "defer-flow-1", clock.now)
    assert res["assessment"]["status"] == "SUBMITTED"
    assert "defer_reminder_issued" in event_types()


def test_9d_and_9b_deferred_becomes_missed_when_next_slot_arrives(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    run_for(clock, 15 * MIN)
    a = current(A)
    run_for(clock, 11 * MIN)
    call(q.defer_assessment, A, a.assessment_id, {"reason": "tugas_operasional"}, clock.now)
    run_for(clock, 5 * MIN)
    row = next(r for r in rows(A) if r.assessment_id == a.assessment_id)
    assert (row.status, row.status_reason) == ("MISSED", "superseded_by_next_slot")
    assert reminders(a.assessment_id, "DEFER") == []


def test_session_end_due_missed_and_in_progress_grace(started):
    clock, A, B = started["clock"], started["a1"], started["b1"]
    complete_current(clock, A)
    complete_current(clock, B)
    run_for(clock, 15 * MIN)
    a, b = current(A), current(B)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)  # A sedang mengisi, B belum mulai
    end_session(started["shift_id"], 1, clock.now)  # sesi berakhir (mis. stop)
    tick(clock.now)
    assert next(r for r in rows(B) if r.assessment_id == b.assessment_id).status_reason == "session_closed"
    run_for(clock, 4 * MIN, 10 * SEC)
    res = call(q.submit_assessment, A, a.assessment_id, {"kss_score": 7, "sp7_score": 5}, "grace-key-01", clock.now)
    assert res["assessment"]["status"] == "SUBMITTED" and res["assessment"]["submitted_after_session_end"] is True
    run_for(clock, 60 * MIN, 10 * SEC)
    assert len(rows(A)) + len(rows(B)) == 2, "tidak ada slot baru setelah sesi ditutup"


def test_session_end_in_progress_after_grace_incomplete_and_submit_rejected(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    run_for(clock, 15 * MIN)
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    end_session(started["shift_id"], 1, clock.now)
    tick(clock.now)
    clock.advance(5 * MIN + SEC)  # tanpa tick: submit sendiri harus memeriksa grace
    with pytest.raises(QError) as err:
        call(q.submit_assessment, A, a.assessment_id, {"kss_score": 3, "sp7_score": 2}, "late-key-001", clock.now)
    assert err.value.code == "grace_expired"
    row = next(r for r in rows(A) if r.assessment_id == a.assessment_id)
    assert (row.status, row.status_reason) == ("INCOMPLETE", "not_submitted_within_grace")


def test_scheduler_idempotent(started):
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A)
    clock.advance(17 * MIN)
    for _ in range(5):
        tick(clock.now)
    assert len(rows(A)) == 1
    assert len(reminders(rows(A)[0].assessment_id)) == 1


def test_7_start_idempotent(started):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    first = call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    clock.advance(45 * SEC)
    second = call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    assert first["already_started"] is False and second["already_started"] is True
    assert second["assessment"]["started_at_utc"] == first["assessment"]["started_at_utc"]
    assert event_types().count("assessment_started") == 1


def test_7_server_time_not_client_time(started):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {"client_time": "2000-01-01T00:00:00.000Z"}, clock.now)
    clock.advance(30 * SEC)
    res = call(q.submit_assessment, A, a.assessment_id,
               {"kss_score": 4, "sp7_score": 2, "client_time": "2000-01-01T00:00:30.000Z"}, "srv-time-key", clock.now)
    assert res["assessment"]["submitted_at_utc"] == q.iso(clock.now)
    with Session(get_engine()) as db:
        assert db.get(Assessment, a.assessment_id).client_submitted_at == "2000-01-01T00:00:30.000Z"


@pytest.mark.parametrize("body", [
    {"kss_score": 0, "sp7_score": 3}, {"kss_score": 10, "sp7_score": 3}, {"kss_score": 5, "sp7_score": 0},
    {"kss_score": 5, "sp7_score": 8}, {"kss_score": 5.5, "sp7_score": 3}, {"kss_score": "5", "sp7_score": 3},
    {"kss_score": 5}, {"sp7_score": 3}, {}, {"kss_score": True, "sp7_score": 3},
])
def test_7_invalid_scores_rejected(started, body):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    with pytest.raises(QError) as err:
        call(q.submit_assessment, A, a.assessment_id, body, "bad-score-key", clock.now)
    assert err.value.code == "invalid_score"
    assert current(A).status == "IN_PROGRESS"


@pytest.mark.parametrize("kss, sp7", [(1, 1), (9, 7)])
def test_7_edge_scores_accepted(started, kss, sp7):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    res = call(q.submit_assessment, A, a.assessment_id, {"kss_score": kss, "sp7_score": sp7}, "edge-score-key", clock.now)
    assert res["assessment"]["status"] == "SUBMITTED"


def test_7_submit_requires_start_and_idempotency_key(started):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    with pytest.raises(QError) as err:
        call(q.submit_assessment, A, a.assessment_id, {"kss_score": 5, "sp7_score": 3}, "no-start-key", clock.now)
    assert err.value.code == "not_started"
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    with pytest.raises(QError) as err:
        call(q.submit_assessment, A, a.assessment_id, {"kss_score": 5, "sp7_score": 3}, None, clock.now)
    assert err.value.code == "idempotency_key_required"


def test_7_double_submit_and_replay(started):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    first = call(q.submit_assessment, A, a.assessment_id, {"kss_score": 5, "sp7_score": 3}, "retry-key-0001", clock.now)
    clock.advance(3 * SEC)
    retry = call(q.submit_assessment, A, a.assessment_id, {"kss_score": 5, "sp7_score": 3}, "retry-key-0001", clock.now)
    assert retry["replayed"] is True
    assert retry["assessment"]["submitted_at_utc"] == first["assessment"]["submitted_at_utc"]
    for body, key in [({"kss_score": 6, "sp7_score": 3}, "retry-key-0001"), ({"kss_score": 5, "sp7_score": 3}, "other-key-0002")]:
        with pytest.raises(QError) as err:
            call(q.submit_assessment, A, a.assessment_id, body, key, clock.now)
        assert err.value.code == "already_submitted"
    assert event_types().count("assessment_submitted") == 1


def test_10_restart_missed_slots_without_backlog(shift):
    begin(shift["shift_id"], T0, session_minutes=120)
    clock = Clock(T0)
    tick(clock.now)
    A = assignment_id(shift["shift_id"], "meja1")
    complete_current(clock, A)
    run_for(clock, 15 * MIN, 10 * SEC)
    slot1 = current(A)
    anc = anchor(A)
    clock.advance(47 * MIN)  # backend mati melewati slot 2 dan 3
    tick(clock.now)
    assert anchor(A) == anc, "anchor tetap"
    assert [(r.slot_index, r.status, r.status_reason) for r in rows(A)] == [
        (1, "MISSED", "superseded_by_next_slot"),
        (2, "MISSED", "not_offered_backend_offline"),
        (3, "MISSED", "not_offered_backend_offline"),
        (4, "DUE", None),
    ]
    assert current(A).assessment_id != slot1.assessment_id
    assert len(reminders(current(A).assessment_id)) <= 1, "reminder terlewat tidak ditembakkan beruntun"


def test_10_refresh_restores_in_progress(started):
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    after = status(A, clock.now)
    assert after["current"]["assessment_id"] == a.assessment_id and after["current"]["status"] == "IN_PROGRESS"


# =====================================================================================
# B. Sambungan ke sisi admin (sesi kuesioner = sesi shift; tablet per meja)
# =====================================================================================


def test_session_1_ends_at_minute_60_and_no_slot_at_or_after_end(started):
    """Slot yang jatuh tepat di auto-stop shift tidak ditawarkan."""
    clock, A = started["clock"], started["a1"]
    complete_current(clock, A, fill=0 * SEC)  # anchor = T0 (submit seketika)
    assert anchor(A) == T0
    run_for(clock, 59 * MIN, 30 * SEC)
    assert status(A, clock.now)["next_due_at_utc"] is None, "jadwal berikutnya (menit 60) = akhir sesi → tidak ada"
    end_session(started["shift_id"], 1, T0 + 60 * MIN)  # lifecycle: auto-stop
    run_for(clock, 2 * MIN, 10 * SEC)
    assert [r.slot_index for r in rows(A)] == [1, 2, 3], "tidak ada slot ke-4 (menit 60)"
    assert "questionnaire_session_closed" in event_types()


def test_session_2_new_occupant_gets_baseline(started):
    """Ganti sesi: sesi baru langsung mendapat baseline baru di tiap meja."""
    clock, A = started["clock"], started["a1"]
    sid = started["shift_id"]
    complete_current(clock, A)
    change = T0 + 57 * MIN + 20 * SEC  # detik 3440, seperti data rekaman asli
    clock.now = change
    change_session(sid, change)
    tick(clock.now)
    assert current(A) is None  # sesi 1 ditutup
    A2 = assignment_id(sid, "meja1", seq=2)
    base = current(A2)
    assert base.kind == "BASELINE" and base.scheduled_at == change and base.status == "DUE"
    with Session(get_engine()) as db:
        assert db.get(ShiftAssignment, A2).subject_id == started["B"]  # meja1 kini subjek B
    # Jadwal 15 menit sesi 2 dihitung dari baseline sesi 2.
    complete_current(clock, A2, fill=0 * SEC)
    assert anchor(A2) == clock.now


def test_baseline_session_1_has_no_late_reminders_and_defer_reminder_does_not_vibrate(started):
    """Sesi 1 didampingi peneliti: baseline tanpa pengingat terlambat; pengingat tunda tanpa getar."""
    clock, A = started["clock"], started["a1"]
    base = current(A)
    run_for(clock, 10 * MIN, step=10 * SEC)
    assert reminders(base.assessment_id) == []
    call(q.defer_assessment, A, base.assessment_id, {"reason": "tugas_operasional"}, clock.now)
    run_for(clock, 5 * MIN, step=10 * SEC)
    assert status(A, clock.now)["reminder"]["vibrate"] is False


def _session_2(started) -> tuple[Clock, int, Assessment]:
    clock = started["clock"]
    clock.now = T0 + 5 * MIN
    change_session(started["shift_id"], clock.now)
    tick(clock.now)
    a2 = assignment_id(started["shift_id"], "meja1", seq=2)
    return clock, a2, current(a2)


def test_baseline_session_2_reminders_every_2_minutes_and_stop_after_15(started):
    clock, A2, base = _session_2(started)
    change = base.scheduled_at
    assert status(A2, clock.now)["reminder"] is None, "tanpa banner saat baseline baru muncul"
    run_for(clock, 2 * MIN - SEC, step=10 * SEC)
    assert reminders(base.assessment_id) == []
    run_for(clock, SEC)
    st = status(A2, clock.now)
    assert st["reminder"]["kind"] == "LATE_START" and st["reminder"]["vibrate"] is True
    run_for(clock, 20 * MIN, step=10 * SEC)
    assert [r.reminder_due_at for r in reminders(base.assessment_id)] == [change + k * 2 * MIN for k in range(1, 8)]
    assert status(A2, clock.now)["reminder"] is None, "banner berhenti setelah 15 menit"
    assert current(A2).status == "DUE", "baseline tetap bisa diisi"
    complete_current(clock, A2, fill=0 * SEC)
    assert anchor(A2) == clock.now


def test_baseline_session_2_defer_reminder_vibrates_only_within_15_minutes(started):
    clock, A2, base = _session_2(started)
    run_for(clock, MIN, step=10 * SEC)
    call(q.defer_assessment, A2, base.assessment_id, {"reason": "tugas_operasional"}, clock.now)
    run_for(clock, 5 * MIN, step=10 * SEC)
    st = status(A2, clock.now)
    assert st["reminder"]["kind"] == "DEFER" and st["reminder"]["vibrate"] is True
    clock.now = base.scheduled_at + 11 * MIN  # tunda lagi: pengingatnya jatuh setelah menit ke-15
    call(q.resume_assessment, A2, base.assessment_id, clock.now)
    call(q.defer_assessment, A2, base.assessment_id, {"reason": "lainnya"}, clock.now)
    run_for(clock, 6 * MIN, step=10 * SEC)
    assert len(reminders(base.assessment_id, "DEFER")) == 1
    assert status(A2, clock.now)["reminder"] is None


def test_many_sessions_each_get_their_own_baseline(started):
    clock, sid = started["clock"], started["shift_id"]
    for k, minutes in enumerate((15, 30, 45), start=2):
        clock.now = T0 + minutes * MIN
        change_session(sid, clock.now)
        tick(clock.now)
        for station in ("meja1", "meja2"):
            base = current(assignment_id(sid, station, seq=k))
            assert base.kind == "BASELINE" and base.scheduled_at == clock.now
    with Session(get_engine()) as db:
        subjects = [db.get(ShiftAssignment, assignment_id(sid, "meja1", seq=k)).subject_id for k in (1, 2, 3, 4)]
    assert subjects == [started["A"], started["B"], started["A"], started["B"]]


def test_occupant_follows_assignments(started):
    sid = started["shift_id"]
    clock = started["clock"]
    with Session(get_engine()) as db:
        meja1 = db.scalars(select(Station).where(Station.name == "meja1")).one()
        assert q.occupant(db, meja1, clock.now).subject_id == started["A"]
    change_session(sid, T0 + 40 * MIN)
    with Session(get_engine()) as db:  # tanpa masa pergantian: tablet langsung melayani subjek baru
        assert q.occupant(db, meja1, T0 + 40 * MIN).subject_id == started["B"]


def test_in_progress_form_on_session_change_becomes_incomplete(started):
    """Form IN_PROGRESS saat Ganti sesi: tablet langsung pindah ke subjek baru; form lama INCOMPLETE setelah grace."""
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    change_session(started["shift_id"], T0 + 30 * MIN)
    with Session(get_engine()) as db:
        meja1 = db.scalars(select(Station).where(Station.name == "meja1")).one()
        assert q.occupant(db, meja1, T0 + 31 * MIN).subject_id == started["B"]
    tick(T0 + 34 * MIN)
    with Session(get_engine()) as db:
        assert db.get(Assessment, a.assessment_id).status == "IN_PROGRESS"  # masih dalam grace 5 menit
    tick(T0 + 36 * MIN)
    with Session(get_engine()) as db:
        assert db.get(Assessment, a.assessment_id).status == "INCOMPLETE"


def test_in_grace_occupant_after_stop(started):
    """Setelah shift dihentikan, form IN_PROGRESS sesi terakhir tetap bisa disimpan selama grace."""
    clock, A = started["clock"], started["a1"]
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    end_session(started["shift_id"], 1, T0 + 60 * MIN)
    with Session(get_engine()) as db:
        meja1 = db.scalars(select(Station).where(Station.name == "meja1")).one()
        assert q.occupant(db, meja1, T0 + 62 * MIN).id == A
        assert q.occupant(db, meja1, T0 + 66 * MIN) is None  # lewat grace 5 menit


def test_old_finished_shift_gets_no_retroactive_baseline(shift):
    with Session(get_engine()) as db:
        s = db.get(Shift, shift["shift_id"])
        s.status = ShiftStatus.FINALIZED.value
        for a in s.assignments:
            a.starts_at, a.ends_at = T0, T0 + 60 * MIN
        db.commit()
    tick(T0 + 2 * 60 * MIN)
    with Session(get_engine()) as db:
        assert db.scalar(select(func.count()).select_from(Assessment)) == 0


def test_shift_creation_stores_default_protocol(shift):
    with Session(get_engine()) as db:
        p = db.get(QuestionnaireProtocol, shift["shift_id"])
        assert (p.period_ms, p.reminder_interval_ms, p.close_grace_ms, p.defer_reminder_ms) == (900_000, 120_000, 300_000, 300_000)
        assert p.test_mode is False


def test_test_intervals_only_in_test_mode(admin_client, monkeypatch):
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    body = {"label": "Uji cepat", "assignments": {"meja1": a, "meja2": b},
            "questionnaire_intervals": {"period_seconds": 20, "reminder_interval_seconds": 5, "close_grace_seconds": 10}}
    r = admin_client.post("/api/admin/shifts", json=body)
    assert r.status_code == 422 and "MODE UJI" in r.json()["detail"]
    monkeypatch.setenv("ATC_TEST_MODE", "true")
    get_settings.cache_clear()
    r = admin_client.post("/api/admin/shifts", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["test_mode"] is True
    with Session(get_engine()) as db:
        p = db.get(QuestionnaireProtocol, r.json()["shift_id"])
        assert (p.period_ms, p.reminder_interval_ms, p.close_grace_ms, p.defer_reminder_ms) == (20_000, 5_000, 10_000, 10_000)
    bad = body | {"questionnaire_intervals": {"period_seconds": 10, "reminder_interval_seconds": 10, "close_grace_seconds": 1}}
    c = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    d = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    bad["assignments"] = {"meja1": c, "meja2": d}
    assert admin_client.post("/api/admin/shifts", json=bad).status_code == 422


# =====================================================================================
# C. Kontrak HTTP halaman tablet
# =====================================================================================


@pytest.fixture
def tablet(admin_client) -> TestClient:
    """Tautan tablet meja1, dibuat lewat API admin."""
    r = admin_client.post("/api/admin/stations/meja1/tablet-link")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["tablet_url_path"] == f"/p/#s={body['token']}"
    client = TestClient(admin_client.app)
    client.headers["Authorization"] = f"Bearer {body['token']}"
    return client


def test_tablet_requires_valid_token(client, admin):
    for headers in ({}, {"Authorization": "Bearer salah-token-yang-cukup-panjang"}):
        r = client.get("/api/participant/me/status", headers=headers)
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "unauthorized"


def test_tablet_link_admin_only_and_reissue_revokes_old(admin_client):
    anon = TestClient(admin_client.app)  # tanpa cookie login
    assert anon.post("/api/admin/stations/meja1/tablet-link").status_code == 401
    assert anon.get("/api/admin/tablets").status_code == 401
    old = admin_client.post("/api/admin/stations/meja1/tablet-link").json()["token"]
    new = admin_client.post("/api/admin/stations/meja1/tablet-link").json()["token"]
    t = TestClient(admin_client.app)
    assert t.get("/api/participant/me/status", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    assert t.get("/api/participant/me/status", headers={"Authorization": f"Bearer {new}"}).status_code == 200
    assert admin_client.post("/api/admin/stations/meja9/tablet-link").status_code == 404


def test_tablet_idle_shape(tablet, shift):
    body = tablet.get("/api/participant/me/status").json()
    assert body["idle"] is True
    assert body["station"] == {"slot_code": "meja1", "label": "Meja 1", "assigned_subject_id": shift["A"]}
    assert body["upcoming_session"]["shift_code"] == shift["shift_id"] and body["upcoming_session"]["shift_seq"] == 1
    assert body["server_time_utc"].endswith("Z")


def test_tablet_flow_over_http(tablet, admin_client, shift):
    from app.timeutil import utc_now

    now = utc_now()
    begin(shift["shift_id"], now - 10 * SEC)
    tick(now)
    st = tablet.get("/api/participant/me/status").json()
    assert "idle" not in st
    assert st["participant"]["subject_id"] == shift["A"] and st["participant"]["slot_code"] == "Meja 1"
    assert st["session"]["status"] == "ACTIVE" and st["session"]["label"] == "Shift Uji - Sesi 1"
    assert st["session"]["defer_reminder_ms"] == 300_000
    assessment_id = st["current"]["assessment_id"]
    assert st["current"]["kind"] == "BASELINE" and st["current"]["status"] == "DUE"

    r = tablet.post(f"/api/participant/assessments/{assessment_id}/submit", json={"kss_score": 5, "sp7_score": 3},
                    headers={"Idempotency-Key": "http-key-0001"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_started"
    assert tablet.post(f"/api/participant/assessments/{assessment_id}/start", json={"client_time": "2026-11-21T01:00:00.000Z"}).status_code == 200
    r = tablet.post(f"/api/participant/assessments/{assessment_id}/submit", json={"kss_score": 5, "sp7_score": 3})
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"
    r = tablet.post(f"/api/participant/assessments/{assessment_id}/submit", json={"kss_score": 5, "sp7_score": 3},
                    headers={"Idempotency-Key": "http-key-0001"})
    assert r.status_code == 200 and r.json()["assessment"]["status"] == "SUBMITTED"
    st = tablet.get("/api/participant/me/status").json()
    assert st["current"] is None and st["last_submitted_at_utc"] is not None
    assert st["participant"]["schedule_anchor_at_utc"] is not None and st["next_due_at_utc"] is not None


def test_tablet_cannot_touch_other_station_assessment(tablet, admin_client, shift):
    from app.timeutil import utc_now

    now = utc_now()
    begin(shift["shift_id"], now - 10 * SEC)
    tick(now)
    other = current(assignment_id(shift["shift_id"], "meja2"))
    r = tablet.post(f"/api/participant/assessments/{other.assessment_id}/start", json={})
    assert r.status_code == 404 and r.json()["error"]["code"] == "assessment_not_found"


def test_tablet_actions_without_active_session(tablet):
    r = tablet.post("/api/participant/assessments/A-0000000000/start", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_active_session"


def test_tablet_body_validation(tablet, shift):
    from app.timeutil import utc_now

    begin(shift["shift_id"], utc_now() - 10 * SEC)
    tick(utc_now())
    aid = tablet.get("/api/participant/me/status").json()["current"]["assessment_id"]
    r = tablet.post(f"/api/participant/assessments/{aid}/defer", content="bukan json",
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
    r = tablet.post(f"/api/participant/assessments/{aid}/defer", content="x" * (64 * 1024 + 1),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    r = tablet.post(f"/api/participant/assessments/{aid}/defer", json={"reason": "bebas"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_input"


def test_tablet_static_pages_served_with_security_headers(client):
    page = client.get("/p/")
    assert page.status_code == 200 and "<title>Kuesioner</title>" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    inst = client.get("/shared/instruments.js")
    assert inst.status_code == 200 and "window.INSTRUMENTS" in inst.text
    assert client.get("/shared/../../server/app/config.py").status_code == 404
    assert client.get("/p/../../.env").status_code == 404


def test_admin_tablets_list(admin_client, tablet, shift):
    tablet.get("/api/participant/me/status")  # heartbeat
    rows_ = {t["station"]: t for t in admin_client.get("/api/admin/tablets").json()}
    assert rows_["meja1"]["has_link"] is True and rows_["meja1"]["online"] is True
    assert rows_["meja2"]["has_link"] is False and rows_["meja2"]["online"] is False


# ---- Tanpa KSS: hanya SP-7 ----------------------------------------------------------------


def test_kss_archived_only_sp7_is_accepted(shift, kss_off):
    clock = Clock(T0)
    begin(shift["shift_id"], T0)
    A = assignment_id(shift["shift_id"], "meja1")
    tick(clock.now)
    a = current(A)
    call(q.start_assessment, A, a.assessment_id, {}, clock.now)
    with pytest.raises(QError) as err:
        call(q.submit_assessment, A, a.assessment_id, {"kss_score": 5, "sp7_score": 3}, "kss-off-key-1", clock.now)
    assert err.value.status == 400 and "KSS tidak dipakai" in err.value.message
    with pytest.raises(QError):
        call(q.submit_assessment, A, a.assessment_id, {}, "kss-off-key-2", clock.now)  # SP-7 tetap wajib
    res = call(q.submit_assessment, A, a.assessment_id, {"sp7_score": 4}, "kss-off-key-3", clock.now)
    assert res["assessment"]["status"] == "SUBMITTED"
    assert res["assessment"]["kss_score"] is None and res["assessment"]["sp7_score"] == 4
    # Retry identik (koneksi putus) tetap idempoten.
    again = call(q.submit_assessment, A, a.assessment_id, {"sp7_score": 4}, "kss-off-key-3", clock.now)
    assert again["replayed"] is True
