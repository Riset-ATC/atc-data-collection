import type { ShiftEvent } from './api'

// Label event untuk peneliti (Bahasa Indonesia). Tipe aslinya tetap ditampilkan di detail/manifest.
export const EVENT_LABEL: Record<string, string> = {
  subject_created: 'Subjek dibuat',
  shift_created: 'Shift dibuat',
  shift_cancelled: 'Shift dibatalkan',
  shift_start_requested: 'Mulai shift diminta',
  shift_start_failed: 'Mulai shift GAGAL',
  recording_started: 'Rekaman terbukti berjalan (jadwal dipasang)',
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
}

const ALERT_TYPES = new Set([
  'shift_start_failed',
  'finalize_failed',
  'stream_unavailable',
  'segment_unmapped',
  'recording_resumed',
])

export function eventLabel(e: ShiftEvent): string {
  const base = EVENT_LABEL[e.type] ?? e.type
  const p = e.payload ?? {}
  if (e.type === 'stop_requested') return `${base} (${p.reason === 'manual' ? 'manual' : 'otomatis'})`
  if (e.type === 'handover_completed' && typeof p.handover_duration_s === 'number') {
    const how = p.source === 'manual' ? 'diklik peneliti' : 'otomatis, batas waktu'
    return `${base} — pergantian ${Math.round(p.handover_duration_s)} dtk (${how})`
  }
  if (e.type === 'shift_start_failed' && typeof p.reason === 'string') return `${base}: ${p.reason}`
  return base
}

export function isAlert(e: ShiftEvent): boolean {
  return ALERT_TYPES.has(e.type)
}
