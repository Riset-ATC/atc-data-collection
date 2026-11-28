"""Penataan folder rekaman setelah shift selesai (22/11): <tanggal>_<label>/SesiN/MejaN/mejaN_<tanggal>_segmenK.mp4."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import cli
from app.config import get_settings
from app.db import get_engine
from app.models import RecordingSegment, SegmentStatus, SessionEvent, Shift, ShiftAssignment, ShiftStatus, Station
from app.services import organize

WIB = timezone(timedelta(hours=7))
T0 = datetime(2026, 11, 22, 11, 0, 7, 736040, tzinfo=WIB)
MIN = timedelta(minutes=1)


def make_shift(admin_client, label: str = "SHIFT 1") -> str:
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    return admin_client.post("/api/admin/shifts", json={"label": label, "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]


def set_sessions(db: Session, shift: Shift, changes: list[datetime], *, legacy_gap: timedelta | None = None) -> None:
    """Penugasan seperti hasil Ganti sesi pada waktu `changes` (operator bertukar meja tiap kali).

    `legacy_gap`: tiru shift model lama: sesi 2 mulai `legacy_gap` setelah sesi 1 berakhir (masa
    pergantian) dan `swap_at` = akhir sesi 1.
    """
    first = sorted((a for a in shift.assignments if a.seq == 1), key=lambda a: a.station_id)
    for a in first:
        a.starts_at = T0
    prev, subjects = first, [a.subject_id for a in first]
    for seq, at in enumerate(changes, start=2):
        subjects = subjects[1:] + subjects[:1]
        start = at + (legacy_gap or timedelta(0))
        for a in prev:
            a.ends_at = at
        prev = [ShiftAssignment(shift_id=shift.shift_id, seq=seq, station_id=a.station_id, subject_id=s, starts_at=start)
                for a, s in zip(first, subjects, strict=True)]
        db.add_all(prev)
    shift.sessions_per_shift = len(changes) + 1
    if legacy_gap is not None and changes:
        shift.swap_at = changes[0]


def finalize_with_segments(shift_id: str, starts: dict[str, list[datetime]], *, swap: datetime | None = T0 + 60 * MIN,
                           changes: list[datetime] | None = None, legacy_gap: timedelta | None = None,
                           missing: set[str] = frozenset()) -> None:
    """Shift selesai dengan segmen fMP4 (berisi nama aslinya) di <recordings>/<shift_id>/.

    Sesi: `changes` (waktu Ganti sesi) atau, bila tidak diisi, satu Ganti sesi di `swap`.
    """
    root = get_settings().resolved_recordings_dir
    with Session(get_engine()) as db:
        shift = db.get(Shift, shift_id)
        shift.status = ShiftStatus.FINALIZED.value
        shift.first_segment_at, shift.recording_dir = T0, shift_id
        set_sessions(db, shift, changes if changes is not None else ([swap] if swap else []), legacy_gap=legacy_gap)
        stations = {s.name: s for s in db.scalars(select(Station))}
        for station, times in starts.items():
            for at in times:
                name = f"{station}_{at.strftime('%Y-%m-%d_%H-%M-%S-%f')}_+0700.mp4"
                rel = f"{shift_id}/{name}"
                if name not in missing:
                    (root / shift_id).mkdir(parents=True, exist_ok=True)
                    (root / rel).write_text(name)
                station_name, camera = get_settings().path_info(station)  # meja1 / meja1_atas (28/11)
                db.add(RecordingSegment(shift_id=shift_id, station_id=stations[station_name].id, camera=camera,
                                        file_path=rel, status=SegmentStatus.COMPLETE.value, file_start_at=at))
        db.commit()


def run(shift_id: str) -> dict:
    with Session(get_engine(), expire_on_commit=False) as db:
        return organize.organize_shift(db, get_settings(), db.get(Shift, shift_id))


def test_sessions_numbering_and_contents(admin_client):
    sid = make_shift(admin_client)
    swap = T0 + 60 * MIN
    starts = [T0 + k * 15 * MIN for k in range(4)] + [swap, swap + 15 * MIN]  # 4 segmen sesi 1, 2 sesi 2
    finalize_with_segments(sid, {"meja1": starts, "meja2": starts})
    result = run(sid)
    assert result == {"dir": "2026-11-22_SHIFT_1", "moved": 12, "problems": []}

    base = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1"
    assert sorted(p.name for p in (base / "Sesi1" / "Meja1" / "Wajah").iterdir()) == [f"meja1_2026-11-22_segmen{n}.mp4" for n in (1, 2, 3, 4)]
    assert sorted(p.name for p in (base / "Sesi2" / "Meja2" / "Wajah").iterdir()) == ["meja2_2026-11-22_segmen1.mp4", "meja2_2026-11-22_segmen2.mp4"]
    # Isi tiap file tetap sama dengan file asalnya (dipindah, bukan ditulis ulang), urut menurut waktu.
    assert (base / "Sesi2" / "Meja1" / "Wajah" / "meja1_2026-11-22_segmen1.mp4").read_text() == "meja1_2026-11-22_12-00-07-736040_+0700.mp4"
    assert not (get_settings().resolved_recordings_dir / sid).exists()
    with Session(get_engine()) as db:
        assert db.get(Shift, sid).recording_dir == "2026-11-22_SHIFT_1"
        paths = set(db.scalars(select(RecordingSegment.file_path).where(RecordingSegment.shift_id == sid)))
        assert all(p.startswith("2026-11-22_SHIFT_1/Sesi") for p in paths)
    assert run(sid)["moved"] == 0, "idempoten"


def test_same_label_same_day_gets_suffix_and_unsafe_chars_removed(admin_client):
    first, second = make_shift(admin_client, "Shift 1"), make_shift(admin_client, "Shift 1")
    third = make_shift(admin_client, "Shift 1  pagi")
    for sid in (first, second, third):
        finalize_with_segments(sid, {"meja1": [T0]})
    assert run(first)["dir"] == "2026-11-22_Shift_1"
    assert run(second)["dir"] == "2026-11-22_Shift_1_2"
    assert run(third)["dir"] == "2026-11-22_Shift_1_pagi"


def test_without_swap_everything_is_session_1(admin_client):
    sid = make_shift(admin_client)
    finalize_with_segments(sid, {"meja1": [T0, T0 + 15 * MIN]}, swap=None)  # dihentikan sebelum menit 60
    run(sid)
    base = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1"
    assert len(list((base / "Sesi1" / "Meja1" / "Wajah").iterdir())) == 2 and not (base / "Sesi2").exists()


def test_missing_file_is_reported_not_invented(admin_client):
    sid = make_shift(admin_client)
    lost = f"meja1_{(T0 + 15 * MIN).strftime('%Y-%m-%d_%H-%M-%S-%f')}_+0700.mp4"
    finalize_with_segments(sid, {"meja1": [T0, T0 + 15 * MIN]}, missing={lost})
    result = run(sid)
    assert result["moved"] == 1 and len(result["problems"]) == 1 and "tidak ada di disk" in result["problems"][0]
    with Session(get_engine()) as db:
        paths = set(db.scalars(select(RecordingSegment.file_path).where(RecordingSegment.shift_id == sid)))
        events = [e.payload for e in db.scalars(select(SessionEvent).where(SessionEvent.type == "recording_organized"))]
    assert paths == {f"{sid}/{lost}", "2026-11-22_SHIFT_1/Sesi1/Meja1/Wajah/meja1_2026-11-22_segmen1.mp4"}
    assert events[-1]["problems"] == result["problems"]


def test_cli_organizes_finalized_shifts_only(admin_client, capsys):
    done, running = make_shift(admin_client), make_shift(admin_client, "Masih rekam")
    finalize_with_segments(done, {"meja1": [T0]})
    with Session(get_engine()) as db:
        db.get(Shift, running).status = ShiftStatus.PREPARED.value
        db.commit()
    assert cli.main(["organize-recordings"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert done in out and "2026-11-22_SHIFT_1" in out and running not in out
    manifest = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1" / "manifest.json"
    assert manifest.is_file() and "Sesi1/Meja1" in manifest.read_text(encoding="utf-8")


@pytest.mark.parametrize("label,expected", [("SHIFT 1", "SHIFT_1"), ("a  b", "a_b"), ("***", ""), ("x-y_z", "x-y_z")])
def test_safe_label(label, expected):
    assert organize.safe_label(label) == expected


def test_many_sessions_and_segment_spanning_a_change(admin_client):
    """Sesi fleksibel 24/11: Ganti sesi di detik 3440 dan 6562 (data rekaman asli) → Sesi1..Sesi3.

    Segmen 15 menit tidak dipotong saat Ganti sesi: segmen masuk sesi tempat ia MULAI.
    """
    sid = make_shift(admin_client)
    changes = [T0 + timedelta(seconds=3440), T0 + timedelta(seconds=6562)]
    starts = [T0 + k * 15 * MIN for k in range(9)]  # 0,15,…,120 menit
    finalize_with_segments(sid, {"meja1": starts}, changes=changes)
    run(sid)
    base = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1"
    # Mulai 0/15/30/45 → sesi 1 (segmen 45 melintasi Ganti sesi di menit 57,3);
    # 60/75/90/105 → sesi 2 (ganti di 109,4); 120 → sesi 3.
    counts = {n: len(list((base / f"Sesi{n}" / "Meja1" / "Wajah").iterdir())) for n in (1, 2, 3)}
    assert counts == {1: 4, 2: 4, 3: 1}


def test_legacy_handover_period_belongs_to_session_2(admin_client):
    """Shift model lama: segmen yang mulai di masa pergantian (setelah sesi 1 berakhir) → Sesi2."""
    sid = make_shift(admin_client)
    swap = T0 + 60 * MIN
    finalize_with_segments(sid, {"meja1": [T0, swap, swap + 15 * MIN]}, swap=swap, legacy_gap=timedelta(seconds=75))
    run(sid)
    base = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1"
    assert len(list((base / "Sesi1" / "Meja1" / "Wajah").iterdir())) == 1
    assert len(list((base / "Sesi2" / "Meja1" / "Wajah").iterdir())) == 2


def test_boundary_segment_a_hair_before_swap_is_session_2(admin_client):
    """Uji lapangan 22/11: segmen meja2 mulai 0,16 ms sebelum batas sesi, isinya sesi 2."""
    sid = make_shift(admin_client)
    swap = T0 + 60 * MIN
    early = swap - timedelta(microseconds=157)
    finalize_with_segments(sid, {"meja2": [T0 + k * 15 * MIN for k in range(4)] + [early]}, swap=swap)
    run(sid)
    base = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1"
    assert len(list((base / "Sesi1" / "Meja2" / "Wajah").iterdir())) == 4
    assert [p.name for p in (base / "Sesi2" / "Meja2" / "Wajah").iterdir()] == ["meja2_2026-11-22_segmen1.mp4"]


def test_reorganize_fixes_already_organized_shift(admin_client):
    """Shift yang dirapikan dengan aturan lama (segmen batas salah masuk Sesi1) dibetulkan tanpa menyalin."""
    sid = make_shift(admin_client)
    swap = T0 + 60 * MIN
    early = swap - timedelta(microseconds=157)
    finalize_with_segments(sid, {"meja2": [T0 + k * 15 * MIN for k in range(4)] + [early]}, swap=swap)
    root = get_settings().resolved_recordings_dir
    # Tiru hasil aturan lama: kelima segmen di Sesi1/Meja2 sebagai segmen1..5.
    with Session(get_engine()) as db:
        shift = db.get(Shift, sid)
        segs = sorted(db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == sid)), key=lambda s: s.file_start_at)
        for n, seg in enumerate(segs, start=1):
            rel = f"2026-11-22_SHIFT_1/Sesi1/Meja2/Wajah/meja2_2026-11-22_segmen{n}.mp4"
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            os.rename(root / seg.file_path, root / rel)
            seg.file_path = rel
        shift.recording_dir = "2026-11-22_SHIFT_1"
        db.commit()
    result = run(sid)
    assert result == {"dir": "2026-11-22_SHIFT_1", "moved": 1, "problems": []}
    base = root / "2026-11-22_SHIFT_1"
    assert sorted(p.name for p in (base / "Sesi1" / "Meja2" / "Wajah").iterdir()) == [f"meja2_2026-11-22_segmen{n}.mp4" for n in (1, 2, 3, 4)]
    moved = base / "Sesi2" / "Meja2" / "Wajah" / "meja2_2026-11-22_segmen1.mp4"
    assert moved.read_text() == f"meja2_{early.strftime('%Y-%m-%d_%H-%M-%S-%f')}_+0700.mp4", "file yang sama, bukan salinan"
    assert run(sid)["moved"] == 0


def test_case_insensitive_folder_names(admin_client):
    first, second = make_shift(admin_client, "shift 1"), make_shift(admin_client, "SHIFT 1")
    for sid in (first, second):
        finalize_with_segments(sid, {"meja1": [T0]})
    assert run(first)["dir"] == "2026-11-22_shift_1"
    assert run(second)["dir"] == "2026-11-22_SHIFT_1_2", "beda huruf saja tetap dianggap sama (aman di Windows)"


def test_top_camera_goes_to_its_own_subfolder_and_cut_at_session_change(admin_client):
    """28/11: kamera atas di subfolder Atas; rekaman dipotong saat Ganti sesi (menit 50), jadi sesi 2
    mulai dari segmen1 di kedua kamera, tanpa segmen yang melintasi pergantian."""
    sid = make_shift(admin_client)
    change = T0 + 50 * MIN
    cut = change + timedelta(milliseconds=270)  # jeda potong terukur di server
    wajah = [T0, T0 + 15 * MIN, T0 + 30 * MIN, T0 + 45 * MIN, cut, cut + 15 * MIN]
    atas = [T0 + timedelta(seconds=1), T0 + 15 * MIN, T0 + 30 * MIN, T0 + 45 * MIN, cut]
    finalize_with_segments(sid, {"meja1": wajah, "meja1_atas": atas, "meja2": wajah}, changes=[change])
    assert run(sid)["problems"] == []
    base = get_settings().resolved_recordings_dir / "2026-11-22_SHIFT_1"
    names = lambda *p: sorted(x.name for x in base.joinpath(*p).iterdir())  # noqa: E731
    assert names("Sesi1", "Meja1") == ["Atas", "Wajah"]
    assert names("Sesi1", "Meja1", "Wajah") == [f"meja1_2026-11-22_segmen{n}.mp4" for n in (1, 2, 3, 4)]
    assert names("Sesi1", "Meja1", "Atas") == [f"meja1_atas_2026-11-22_segmen{n}.mp4" for n in (1, 2, 3, 4)]
    assert names("Sesi2", "Meja1", "Wajah") == ["meja1_2026-11-22_segmen1.mp4", "meja1_2026-11-22_segmen2.mp4"]
    assert names("Sesi2", "Meja1", "Atas") == ["meja1_atas_2026-11-22_segmen1.mp4"]
    assert names("Sesi2", "Meja2") == ["Wajah"]  # meja2 tanpa kamera atas: tidak ada folder kosong
