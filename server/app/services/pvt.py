"""PVT-B (K2) — port `src/services/pvtWeb.js` branch `test-questionnaire` (DEC-27..30) ke FastAPI.

PVT adalah sistem tersendiri di server yang sama: halaman `/pvt/`, rute `/api/pvt/*`, token
perangkat sendiri (dari kode akses 6 karakter). PVT TIDAK ikut start shift dan tidak
memengaruhi rekaman; ia hanya MEMBACA shift dan subjek.

Dipindah apa adanya (lihat docs/arsitektur_kuesioner.md §6):
- protokol PVT-B (Basner, Mollicone & Dinges 2011), klasifikasi ulang trial dan ringkasan di server;
- kode akses: perangkat bebas, banyak perangkat bersamaan; ganti kode mencabut semua perangkat;
- PRE hanya selama shift belum dimulai (dengan toleransi bila tes sudah berjalan saat shift dimulai),
  POST hanya setelah shift diakhiri; satu COMPLETED per shift + subjek + fase; idempoten per `pvt_run_id`.

Yang disesuaikan (sisi admin, keputusan 21/11):
- status shift video → status PVT: prepared = PLANNED; recording/stopping = ACTIVE;
  finalized/error = CLOSED (error = shift sudah berjalan tetapi finalisasi rekaman bermasalah, jadi
  POST tetap boleh); cancelled TIDAK ditampilkan (shift tidak pernah berjalan).
- ATC terdaftar = subjek pada penugasan shift itu (bukan "isi tablet saat ini"), karena tablet
  terikat meja dan beberapa shift `prepared` boleh ada sekaligus.
- waktu mulai shift = `start_requested_at` (saat status meninggalkan prepared); tidak ada jadwal.
- impor file `pvt-result.v1` (DEC-21) tidak dipindah.
"""

from __future__ import annotations

import hmac
import json
import math
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EventSource, Shift, ShiftAssignment, ShiftStatus, Station, Subject
from app.models_pvt import PvtAccessCode, PvtDeviceToken, PvtResult, PvtTrial
from app.services.events import record_event
from app.services.questionnaire import ISO_UTC, ONLINE_WINDOW, QError, iso, new_id, sha256

RUN_ID = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
OUTCOMES = ("VALID", "LAPSE", "FALSE_START", "TIMEOUT")
MAX_TRIALS = 1000
DURATION_TOLERANCE_S = 5
MAX_CLOSED_SHIFTS = 20

# Tanpa huruf yang mudah tertukar (I, L, O, U); masukan dinormalkan (O→0, I/L→1).
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 6

# Status shift video → tiga status yang dikenal halaman PVT. `cancelled` sengaja tidak ada.
PVT_STATUS = {
    ShiftStatus.PREPARED.value: "PLANNED",
    ShiftStatus.RECORDING.value: "ACTIVE",
    ShiftStatus.STOPPING.value: "ACTIVE",
    ShiftStatus.FINALIZED.value: "CLOSED",
    ShiftStatus.ERROR.value: "CLOSED",
}
SHIFT_STATUS_TEXT = {"PLANNED": "belum dimulai", "ACTIVE": "sedang berjalan", "CLOSED": "sudah selesai"}


# ---------------------------------------------------------------------------
# Protokol PVT-B (DEC-29)
# ---------------------------------------------------------------------------


def protocol(settings: Settings) -> dict:
    """Basner, Mollicone & Dinges (2011): 3 menit; ISI acak 1–4 dtk TERMASUK 1 dtk umpan balik RT;
    valid bila RT ≥ 100 ms; lapse bila RT ≥ 355 ms; tidak merespons 30 dtk = lapse dengan RT 30 dtk.
    Durasi lain hanya di MODE UJI (protokol diberi label -TEST)."""
    test_duration = settings.pvt_test_duration_s if settings.test_mode else None
    return {
        "name": "pvt-b-web-TEST" if test_duration else "pvt-b-web",
        "version": "2.0.0",
        "reference": "Basner M, Mollicone D, Dinges DF (2011) Acta Astronautica 69:949-959 (PVT-B)",
        "duration_s": test_duration or 180,
        "isi_ms": {"min": 1000, "max": 4000, "distribution": "uniform", "includes_feedback": True},
        "feedback_ms": 1000,
        "lapse_threshold_ms": 355,
        "false_start_threshold_ms": 100,
        "timeout_ms": 30000,
        "timeout_counts_as_lapse": True,
        "simulation_duration_s": test_duration or 30,
        "test_mode": bool(test_duration),
    }


# ---------------------------------------------------------------------------
# Kode akses & token perangkat (DEC-28)
# ---------------------------------------------------------------------------


def _new_access_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"[IL]", "1", re.sub(r"[\s-]", "", value.upper()).replace("O", "0"))


def _active_code(db: Session, now: datetime) -> PvtAccessCode | None:
    row = db.scalars(
        select(PvtAccessCode).where(PvtAccessCode.revoked_at.is_(None)).order_by(PvtAccessCode.created_at.desc())
    ).first()
    return row if row is not None and row.expires_at > now else None


def access_status(db: Session, now: datetime) -> dict:
    """Untuk dashboard admin: kode yang berlaku dan jumlah perangkat yang masuk dengannya."""
    code = _active_code(db, now)
    devices = []
    if code is not None:
        devices = list(db.scalars(
            select(PvtDeviceToken.last_seen_at).where(
                PvtDeviceToken.access_code_id == code.code_id, PvtDeviceToken.revoked_at.is_(None)
            )
        ))
    expired = code is None and db.scalars(
        select(PvtAccessCode.code_id).where(PvtAccessCode.revoked_at.is_(None))
    ).first() is not None
    return {
        "code": code.code if code else None,
        "created_at_utc": iso(code.created_at) if code else None,
        "expires_at_utc": iso(code.expires_at) if code else None,
        "expired": expired,
        "devices": len(devices),
        "devices_online": sum(1 for seen in devices if seen is not None and now - seen <= ONLINE_WINDOW),
    }


def rotate_access_code(db: Session, settings: Settings, now: datetime) -> dict:
    """Buat kode baru. Kode lama dan SEMUA perangkat yang masuk dengannya dicabut."""
    db.execute(update(PvtAccessCode).where(PvtAccessCode.revoked_at.is_(None)).values(revoked_at=now))
    revoked = db.execute(
        update(PvtDeviceToken).where(PvtDeviceToken.revoked_at.is_(None)).values(revoked_at=now)
    ).rowcount
    code_id = new_id("PC", 8)
    expires = now + timedelta(hours=settings.tablet_link_ttl_hours)
    db.add(PvtAccessCode(code_id=code_id, code=_new_access_code(), created_at=now, expires_at=expires))
    record_event(db, type="pvt_access_code_rotated", source=EventSource.ADMIN,
                 payload={"code_id": code_id, "expires_at_utc": iso(expires), "revoked_devices": revoked})
    db.commit()
    return access_status(db, now)


def open_device_session(db: Session, code_input: object, now: datetime) -> dict:
    """Perangkat memasukkan kode → token perangkat sendiri (berlaku sampai kode diganti/kedaluwarsa)."""
    code = _active_code(db, now)
    if code is None or not hmac.compare_digest(normalize_code(code_input), code.code):
        raise QError(401, "invalid_code",
                     "Kode PVT salah, sudah diganti, atau belum dibuat. Minta kode terbaru kepada peneliti.")
    token = secrets.token_urlsafe(24)
    db.add(PvtDeviceToken(token_hash=sha256(token), access_code_id=code.code_id, created_at=now,
                          expires_at=code.expires_at, last_seen_at=now))
    record_event(db, type="pvt_device_opened", source=EventSource.EXTERNAL, payload={"code_id": code.code_id})
    db.commit()
    return {"token": token, "expires_at_utc": iso(code.expires_at)}


def resolve_device_token(db: Session, token: object, now: datetime) -> bool:
    """True bila token perangkat PVT berlaku (sekaligus heartbeat perangkat)."""
    if not isinstance(token, str) or not 20 <= len(token) <= 100:
        return False
    row = db.get(PvtDeviceToken, sha256(token))
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return False
    code = db.get(PvtAccessCode, row.access_code_id)
    if code is None or code.revoked_at is not None or code.expires_at <= now:
        return False
    row.last_seen_at = now
    db.commit()
    return True


# ---------------------------------------------------------------------------
# Shift dan ATC terdaftar (DEC-30)
# ---------------------------------------------------------------------------


def _ended_at(shift: Shift) -> datetime | None:
    return shift.finalized_at or shift.stop_requested_at


def shift_view(shift: Shift) -> dict:
    return {
        "shift_id": shift.shift_id,
        "label": shift.label,
        "status": PVT_STATUS[shift.status],
        "scheduled_start_at_utc": None,  # shift video tidak punya jadwal; dimulai dari dashboard
        "started_at_utc": iso(shift.start_requested_at),
        "ended_at_utc": iso(_ended_at(shift)),
        "test_mode": bool(shift.test_mode),
    }


def list_shifts(db: Session) -> list[dict]:
    """Halaman awal PVT: shift berjalan, lalu yang belum dimulai (terlama dibuat dulu), lalu yang selesai (terbaru)."""
    open_ = list(db.scalars(
        select(Shift).where(Shift.status.in_([s for s, v in PVT_STATUS.items() if v != "CLOSED"]))
    ))
    open_.sort(key=lambda s: (PVT_STATUS[s.status] == "PLANNED", s.created_at))
    closed = list(db.scalars(
        select(Shift)
        .where(Shift.status.in_([s for s, v in PVT_STATUS.items() if v == "CLOSED"]))
        .order_by(func.coalesce(Shift.finalized_at, Shift.stop_requested_at).desc())
        .limit(MAX_CLOSED_SHIFTS)
    ))
    return [shift_view(s) for s in open_ + closed]


def _require_shift(db: Session, shift_id: object) -> Shift:
    shift = db.get(Shift, shift_id) if isinstance(shift_id, str) else None
    if shift is None or shift.status not in PVT_STATUS:
        raise QError(404, "shift_not_found", "Shift tidak ditemukan")
    return shift


def _registered_subjects(db: Session, shift: Shift) -> list[dict]:
    """ATC terdaftar = subjek pada penugasan shift. `tablet_code` = meja sesi 1 selama shift belum dimulai."""
    rows = db.execute(
        select(ShiftAssignment.seq, Subject.subject_id, Subject.note, Station.name)
        .join(Subject, Subject.subject_id == ShiftAssignment.subject_id)
        .join(Station, Station.id == ShiftAssignment.station_id)
        .where(ShiftAssignment.shift_id == shift.shift_id)
        .order_by(ShiftAssignment.seq)
    ).all()
    done = set(db.execute(
        select(PvtResult.subject_id, PvtResult.phase).where(
            PvtResult.shift_id == shift.shift_id, PvtResult.status == "COMPLETED"
        )
    ).all())
    planned = PVT_STATUS[shift.status] == "PLANNED"
    out: dict[str, dict] = {}
    for _seq, subject_id, note, station in rows:
        if subject_id in out:
            continue
        out[subject_id] = {
            "subject_id": subject_id,
            "display_name": note or subject_id,
            "tablet_code": station if planned else None,
            "pre_done": (subject_id, "PRE") in done,
            "post_done": (subject_id, "POST") in done,
        }
    return sorted(out.values(), key=lambda s: s["display_name"].casefold())


def shift_subjects(db: Session, shift_id: str) -> dict:
    shift = _require_shift(db, shift_id)
    return {"shift": shift_view(shift), "subjects": _registered_subjects(db, shift)}


def _require_registered(db: Session, shift: Shift, subject_id: object) -> dict:
    for subject in _registered_subjects(db, shift):
        if subject["subject_id"] == subject_id:
            return subject
    raise QError(404, "subject_not_in_shift", "ATC ini tidak terdaftar pada shift tersebut")


def _phase_info(shift: Shift, subject: dict, phase: str) -> dict:
    """PRE hanya selama shift BELUM dimulai; POST hanya setelah shift DIAKHIRI; masing-masing sekali."""
    status = PVT_STATUS[shift.status]
    done = subject["pre_done"] if phase == "PRE" else subject["post_done"]
    is_open = status == "PLANNED" if phase == "PRE" else status == "CLOSED"
    reason = None
    if done:
        reason = f'Sudah dikerjakan untuk shift "{shift.label}".'
    elif not is_open:
        reason = (
            f"Shift {SHIFT_STATUS_TEXT[status]}. PVT sebelum shift hanya bisa dikerjakan sebelum shift dimulai."
            if phase == "PRE"
            else f"Shift {SHIFT_STATUS_TEXT[status]}. PVT sesudah shift bisa dikerjakan setelah shift diakhiri."
        )
    return {"available": is_open and not done, "done": done, "reason": reason}


def subject_overview(db: Session, settings: Settings, shift_id: str, subject_id: str) -> dict:
    shift = _require_shift(db, shift_id)
    subject = _require_registered(db, shift, subject_id)
    return {
        "shift": shift_view(shift),
        "subject": {"subject_id": subject["subject_id"], "display_name": subject["display_name"]},
        "PRE": _phase_info(shift, subject, "PRE"),
        "POST": _phase_info(shift, subject, "POST"),
        "protocol": protocol(settings),
    }


# ---------------------------------------------------------------------------
# Klasifikasi, ringkasan, validasi
# ---------------------------------------------------------------------------


def _js_round(value: float) -> float:
    """Math.round JavaScript (setengah dibulatkan ke atas), bukan pembulatan bankir Python."""
    return math.floor(value + 0.5)


def _r1(value: float | None) -> float | None:
    return None if value is None else _js_round(value * 10) / 10


def _r3(value: float | None) -> float | None:
    return None if value is None else _js_round(value * 1000) / 1000


def classify(trial: dict, proto: dict) -> str:
    """Klasifikasi resmi dihitung di server dari rt_ms dan protokol."""
    if trial.get("stimulus_onset_ms") is None:
        return "FALSE_START"  # menekan sebelum stimulus muncul
    rt = trial.get("rt_ms")
    if rt is None:
        return "TIMEOUT"
    if rt < proto["false_start_threshold_ms"]:
        return "FALSE_START"
    return "LAPSE" if rt >= proto["lapse_threshold_ms"] else "VALID"


def summarize(trials: list[dict], proto: dict) -> dict:
    """Ringkasan PVT-B: TIMEOUT dihitung lapse dengan RT = timeout; 1/RT dalam 1/detik;
    performance score = 100% × (1 − (lapses + false starts) / (stimulus valid + false starts))."""
    rts = sorted(
        proto["timeout_ms"] if t["outcome"] == "TIMEOUT" else t["rt_ms"]
        for t in trials
        if t["outcome"] in ("VALID", "LAPSE", "TIMEOUT")
    )

    def count(outcome: str) -> int:
        return sum(1 for t in trials if t["outcome"] == outcome)

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    n = len(rts)
    tenth = max(1, int(_js_round(n * 0.1)))
    median = None if n == 0 else (rts[(n - 1) // 2] if n % 2 else (rts[n // 2 - 1] + rts[n // 2]) / 2)
    false_starts = count("FALSE_START")
    timeouts = count("TIMEOUT")
    lapses = count("LAPSE") + timeouts
    denominator = n + false_starts
    return {
        "n_trials": len(trials),
        "n_valid": count("VALID"),
        "median_rt_ms": _r1(median),
        "mean_rt_ms": _r1(mean(rts)),
        "mean_inv_rt": _r3(mean([1000 / rt for rt in rts])) if n else None,
        "slowest10_inv_rt": _r3(mean([1000 / rt for rt in rts[-tenth:]])) if n else None,
        "fastest10_rt_ms": _r1(mean(rts[:tenth])) if n else None,
        "lapses": lapses,
        "false_starts": false_starts,
        "timeouts": timeouts,
        "performance_score": None if denominator == 0 else _r1(100 * (1 - (lapses + false_starts) / denominator)),
    }


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _num_or_null(value: object, lo: float, hi: float) -> bool:
    return value is None or (_is_number(value) and lo <= value <= hi)


def _is_iso_utc(value: object) -> bool:
    if not isinstance(value, str) or not ISO_UTC.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def validate(body: object) -> list[str]:
    if not isinstance(body, dict):
        return ["body harus objek JSON"]
    errors: list[str] = []

    def req(cond: bool, msg: str) -> None:
        if not cond:
            errors.append(msg)

    req(isinstance(body.get("pvt_run_id"), str) and RUN_ID.fullmatch(body["pvt_run_id"]) is not None,
        "pvt_run_id tidak valid")
    req(isinstance(body.get("subject_id"), str), "subject_id wajib")
    req(isinstance(body.get("shift_id"), str), "shift_id wajib")
    req(body.get("phase") in ("PRE", "POST"), "phase harus PRE atau POST")
    req(body.get("status") in ("COMPLETED", "ABORTED"), "status harus COMPLETED atau ABORTED")
    req(_is_iso_utc(body.get("test_started_at_utc")), "test_started_at_utc harus ISO 8601 UTC")
    req(_is_iso_utc(body.get("test_ended_at_utc")), "test_ended_at_utc harus ISO 8601 UTC")
    req(_num_or_null(body.get("elapsed_ms"), 0, 3600 * 1000) and body.get("elapsed_ms") is not None,
        "elapsed_ms wajib (0..3600000)")
    req("device" not in body or (
        isinstance(body["device"], dict)
        and len(json.dumps(body["device"], ensure_ascii=False, separators=(",", ":"))) <= 2000
    ), "device harus objek kecil")
    trials = body.get("trials")
    if not isinstance(trials, list) or len(trials) > MAX_TRIALS:
        errors.append(f"trials harus array maks. {MAX_TRIALS}")
        return errors
    for i, t in enumerate(trials):
        ok = (
            isinstance(t, dict)
            and isinstance(t.get("index"), int) and not isinstance(t.get("index"), bool) and t["index"] == i + 1
            and _num_or_null(t.get("stimulus_onset_ms"), 0, 3600 * 1000)
            and _num_or_null(t.get("response_ms"), 0, 3600 * 1000)
            and _num_or_null(t.get("rt_ms"), -1000, 60000)
            and ("outcome" not in t or t["outcome"] in OUTCOMES)
        )
        if not ok:
            errors.append(
                f"trials[{i}] tidak valid (index harus berurutan mulai 1; angka dalam ms; outcome {'/'.join(OUTCOMES)})"
            )
    return errors[:20]


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------
# Simpan hasil
# ---------------------------------------------------------------------------


def public_result(r: PvtResult) -> dict:
    return {
        "pvt_result_id": r.pvt_result_id, "pvt_run_id": r.pvt_run_id, "shift_id": r.shift_id,
        "subject_id": r.subject_id, "phase": r.phase, "status": r.status, "duration_s": r.duration_s,
        "n_trials": r.n_trials, "median_rt_ms": r.median_rt_ms, "mean_rt_ms": r.mean_rt_ms, "lapses": r.lapses,
        "false_starts": r.false_starts, "timeouts": r.timeouts, "mean_inv_rt": r.mean_inv_rt,
        "slowest10_inv_rt": r.slowest10_inv_rt, "fastest10_rt_ms": r.fastest10_rt_ms,
        "performance_score": r.performance_score, "protocol_name": r.protocol_name,
        "protocol_version": r.protocol_version, "flags": list(r.flags), "received_at_utc": iso(r.received_at),
    }


def _existing_run(db: Session, run_id: str, payload_hash: str) -> dict | None:
    existing = db.scalars(select(PvtResult).where(PvtResult.pvt_run_id == run_id)).first()
    if existing is None:
        return None
    if existing.payload_sha256 == payload_hash:
        return {"outcome": "duplicate", "result": public_result(existing)}  # kirim ulang identik (retry jaringan)
    raise QError(409, "pvt_run_id_conflict", "pvt_run_id sudah dipakai dengan isi berbeda")


def record_result(db: Session, settings: Settings, body: object, now: datetime) -> dict:
    errors = validate(body)
    if errors:
        raise QError(400, "invalid_input", "Data hasil PVT tidak valid", errors)
    assert isinstance(body, dict)
    proto = protocol(settings)
    payload_hash = sha256(_canonical(body))
    dup = _existing_run(db, body["pvt_run_id"], payload_hash)
    if dup is not None:
        return dup
    target = _require_shift(db, body["shift_id"])
    _require_registered(db, target, body["subject_id"])
    status = PVT_STATUS[target.status]
    # PRE hanya sebelum shift dimulai. Tes yang dimulai sebelum shift lalu disimpan sesaat setelah
    # shift dimulai tetap diterima (dengan flag) agar data tidak hilang. POST hanya setelah shift diakhiri.
    grace = timedelta(seconds=proto["duration_s"] + proto["timeout_ms"] / 1000 + 120)
    pre_late = (
        body["phase"] == "PRE" and status == "ACTIVE"
        and target.start_requested_at is not None and now - target.start_requested_at <= grace
    )
    if body["phase"] == "PRE" and status != "PLANNED" and not pre_late:
        raise QError(409, "pvt_phase_closed", "PVT sebelum shift hanya bisa dikerjakan sebelum shift dimulai.")
    if body["phase"] == "POST" and status != "CLOSED":
        raise QError(409, "pvt_phase_not_open", "PVT sesudah shift bisa dikerjakan setelah shift diakhiri.")
    if body["status"] == "COMPLETED" and db.scalars(
        select(PvtResult.pvt_run_id).where(
            PvtResult.shift_id == target.shift_id, PvtResult.subject_id == body["subject_id"],
            PvtResult.phase == body["phase"], PvtResult.status == "COMPLETED",
        )
    ).first() is not None:
        raise QError(409, "completed_exists", f"PVT {body['phase']} untuk shift ini sudah tersimpan.")

    trials = [{**t, "client_outcome": t.get("outcome"), "outcome": classify(t, proto)} for t in body["trials"]]
    summary = summarize(trials, proto)
    duration_s = body["elapsed_ms"] / 1000
    flags: list[str] = []
    if pre_late:
        flags.append("pre_after_shift_start")
    # Tes berhenti pada durasi; stimulus terakhir boleh menunggu respons sampai timeout (30 dtk).
    if body["status"] == "COMPLETED" and (
        duration_s < proto["duration_s"] - DURATION_TOLERANCE_S
        or duration_s > proto["duration_s"] + proto["timeout_ms"] / 1000 + DURATION_TOLERANCE_S
    ):
        flags.append("duration_mismatch")
    if any(t["client_outcome"] is not None and t["client_outcome"] != t["outcome"] for t in trials):
        flags.append("outcome_recomputed")

    result = PvtResult(
        pvt_result_id=new_id("PV", 10),
        pvt_run_id=body["pvt_run_id"],
        source_system=f"{proto['name']}@{proto['version']}",
        shift_id=target.shift_id,
        subject_id=body["subject_id"],
        phase=body["phase"],
        status=body["status"],
        test_started_at=body["test_started_at_utc"],
        test_ended_at=body["test_ended_at_utc"],
        duration_s=_js_round(duration_s * 10) / 10,
        protocol_name=proto["name"],
        protocol_version=proto["version"],
        validation_status="UNVALIDATED",
        n_trials=summary["n_trials"],
        median_rt_ms=summary["median_rt_ms"],
        mean_rt_ms=summary["mean_rt_ms"],
        lapses=summary["lapses"],
        false_starts=summary["false_starts"],
        mean_inv_rt=summary["mean_inv_rt"],
        slowest10_inv_rt=summary["slowest10_inv_rt"],
        fastest10_rt_ms=summary["fastest10_rt_ms"],
        timeouts=summary["timeouts"],
        performance_score=summary["performance_score"],
        flags=flags,
        payload_sha256=payload_hash,
        payload={**body, "protocol": proto, "summary": summary, "server_received_at_utc": iso(now)},
        received_at=now,
        received_via="pvt_web",
    )
    db.add(result)
    db.add_all(
        PvtTrial(pvt_result_id=result.pvt_result_id, trial_index=t["index"], stimulus_onset_ms=t.get("stimulus_onset_ms"),
                 response_ms=t.get("response_ms"), rt_ms=t.get("rt_ms"), outcome=t["outcome"])
        for t in trials
    )
    record_event(db, type="pvt_result_recorded", source=EventSource.EXTERNAL, shift_id=target.shift_id, payload={
        "pvt_result_id": result.pvt_result_id, "subject_id": body["subject_id"], "phase": body["phase"],
        "status": body["status"], "pvt_run_id": body["pvt_run_id"], "flags": flags, "summary": summary,
    })
    try:
        db.commit()
    except IntegrityError:
        # Dua perangkat mengirim bersamaan: periksa ulang dengan data yang sudah tersimpan.
        db.rollback()
        dup = _existing_run(db, body["pvt_run_id"], payload_hash)
        if dup is not None:
            return dup
        raise QError(409, "completed_exists", f"PVT {body['phase']} untuk shift ini sudah tersimpan.") from None
    return {"outcome": "created", "result": public_result(result)}
