import type { ShiftEvent } from './api'

// Label event untuk peneliti (Bahasa Indonesia). Tipe aslinya tetap ditampilkan di detail/manifest.
const EVENT_LABEL: Record<string, string> = {
  subject_created: 'Subjek dibuat',
  recording_organized: 'Rekaman dirapikan ke folder sesi/meja',
  recording_cut: 'Rekaman dipotong (ganti sesi)',
  optional_camera_record_failed: 'Kamera atas belum bisa direkam',
  shift_created: 'Shift dibuat',
  shift_cancelled: 'Shift dibatalkan',
  shift_start_requested: 'Mulai shift diminta',
  shift_start_failed: 'Mulai shift GAGAL',
  recording_started: 'Rekaman terbukti berjalan (jadwal dipasang)',
  session_changed: 'Ganti sesi — operator bertukar meja',
  // Shift lama: pergantian otomatis
  handover_started: 'Sesi 1 selesai — masa pergantian operator',
  handover_completed: 'Sesi 2 dimulai',
  stop_requested: 'Penghentian diminta',
  shift_finalized: 'Shift selesai (manifest ditulis)',
  finalize_failed: 'Finalisasi GAGAL',
  recording_resumed: 'Rekaman dinyalakan ulang',
  reconciled: 'Rekonsiliasi setelah restart',
  stream_available: 'Kamera tersambung',
  stream_unavailable: 'Kamera TERPUTUS',
  segment_created: 'Segmen baru',
  segment_created_late: 'Segmen dicatat terlambat',
  segment_completed: 'Segmen selesai',
  segment_completed_from_disk: 'Segmen ditutup dari disk',
  segment_unmapped: 'Segmen tidak terpetakan',
  // Kuesioner
  tablet_link_issued: 'Tautan tablet dibuat',
  assessment_available: 'Kuesioner SP-7 tersedia',
  assessment_started: 'Kuesioner SP-7 mulai diisi',
  assessment_submitted: 'Kuesioner SP-7 tersimpan',
  assessment_deferred: 'Kuesioner SP-7 ditunda',
  assessment_resumed: 'Kuesioner SP-7 dilanjutkan',
  assessment_missed: 'Kuesioner SP-7 terlewat',
  assessment_incomplete: 'Kuesioner SP-7 tidak selesai',
  schedule_anchored: 'Jadwal kuesioner SP-7 dipasang (baseline tersimpan)',
  reminder_issued: 'Pengingat kuesioner SP-7',
  defer_reminder_issued: 'Pengingat form yang ditunda',
  reminder_displayed: 'Pengingat tampil di tablet',
  questionnaire_session_closed: 'Sesi kuesioner ditutup',
  // PVT
  pvt_access_code_rotated: 'Kode PVT dibuat/diganti',
  pvt_device_opened: 'Perangkat PVT masuk',
  pvt_result_recorded: 'Hasil PVT diterima',
  // Kamera
  camera_assigned: 'Kamera meja dipilih/diganti',
  gimbal_moved: 'Gimbal kamera digeser dari dashboard',
  gimbal_preset_saved: 'Posisi gimbal disimpan',
  gimbal_preset_cleared: 'Posisi gimbal tersimpan dihapus',
  gimbal_restored: 'Gimbal dikembalikan ke posisi tersimpan',
  gimbal_restore_failed: 'Gimbal gagal dikembalikan ke posisi tersimpan',
}

const ALERT_TYPES = new Set([
  'shift_start_failed',
  'finalize_failed',
  'stream_unavailable',
  'segment_unmapped',
  'recording_resumed',
  'gimbal_restore_failed',
])

export function eventLabel(e: ShiftEvent): string {
  const base = EVENT_LABEL[e.type] ?? e.type
  const p = e.payload ?? {}
  if (e.type === 'stop_requested') return `${base} (${p.reason === 'manual' ? 'manual' : 'otomatis'})`
  if (e.type === 'session_changed' && typeof p.to_seq === 'number') {
    const minutes = typeof p.session_duration_s === 'number' ? ` setelah ${Math.round(p.session_duration_s / 60)} menit` : ''
    return `${base}: sesi ${p.from_seq} → sesi ${p.to_seq}${minutes}`
  }
  if (e.type === 'handover_completed' && typeof p.handover_duration_s === 'number') {
    const how = p.source === 'manual' ? 'diklik peneliti' : 'otomatis, batas waktu'
    return `${base} — pergantian ${Math.round(p.handover_duration_s)} dtk (${how})`
  }
  if (e.type === 'shift_start_failed' && typeof p.reason === 'string') return `${base}: ${p.reason}`
  if (e.type.startsWith('assessment_') && typeof p.kind === 'string') {
    const name = p.kind === 'BASELINE' ? 'baseline' : `berkala #${p.slot_index ?? '?'}`
    return `${base} (${name}${typeof p.subject_id === 'string' ? `, ${p.subject_id}` : ''})`
  }
  if (e.type === 'pvt_result_recorded') return `${base} (${p.phase ?? '?'} ${p.status ?? ''}, ${p.subject_id ?? '?'})`
  return base
}

export function isAlert(e: ShiftEvent): boolean {
  return ALERT_TYPES.has(e.type)
}
