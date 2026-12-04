import type { Assessment, AssessmentStatus, ParticipantPanel } from './api'

// Label Indonesia untuk status kuesioner. Kode aslinya (DUE, SUBMITTED, …) tetap dipakai di ekspor.
export const ASSESSMENT_STATUS_LABEL: Record<AssessmentStatus | 'NOT_AVAILABLE', string> = {
  DUE: 'menunggu diisi',
  DEFERRED: 'ditunda',
  IN_PROGRESS: 'sedang diisi',
  SUBMITTED: 'tersimpan',
  MISSED: 'terlewat',
  INCOMPLETE: 'tidak selesai',
  NOT_AVAILABLE: 'belum ada',
}

export const SCHEDULE_STATE_LABEL: Record<ParticipantPanel['schedule_state'], string> = {
  WAITING_SESSION: 'menunggu sesi dimulai',
  WAITING_BASELINE: 'menunggu baseline',
  SCHEDULED: 'terjadwal tiap periode',
  CLOSED: 'sesi selesai',
}

export function statusLabel(status: string): string {
  return ASSESSMENT_STATUS_LABEL[status as AssessmentStatus] ?? status
}

export function assessmentName(a: Pick<Assessment, 'kind' | 'slot_index'>): string {
  return a.kind === 'BASELINE' ? 'Baseline' : `Berkala #${a.slot_index}`
}

export function countsText(counts: ParticipantPanel['counts']): string {
  const parts = Object.entries(counts).map(([k, v]) => `${statusLabel(k)} ${v}`)
  return parts.length ? parts.join(' · ') : '—'
}

/** Nada status form/PVT untuk Pill/StatusText (warna + bentuk + kata). */
export function statusTone(status: string): 'ok' | 'warn' | 'neutral' {
  if (status === 'SUBMITTED' || status === 'DITERIMA') return 'ok'
  if (status === 'MISSED' || status === 'INCOMPLETE' || status === 'ABORTED' || status === 'INTERRUPTED' || status === 'FAILED') return 'warn'
  return 'neutral'
}

/** Kelas warna teks untuk status form (Tailwind). */
export function statusClass(status: string): string {
  const t = statusTone(status)
  return t === 'ok' ? 'text-ok' : t === 'warn' ? 'text-warn' : ''
}

export const PVT_STATE_LABEL: Record<string, string> = {
  DITERIMA: 'diterima',
  'BELUM ADA DATA': 'belum ada',
  ABORTED: 'dibatalkan',
  INTERRUPTED: 'terputus',
  FAILED: 'gagal',
}
