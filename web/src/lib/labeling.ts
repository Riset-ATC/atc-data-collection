// Teks dan preferensi tampilan pelabelan mata, dipakai halaman Rekaman dan Pelabelan Mata
import { useState } from 'react'
import type { LabelWindow } from './api'

const STATUS_TEXT: Record<string, string> = {
  OK: 'Data cukup',
  INSUFFICIENT_DATA: 'Data tidak cukup',
  CALIBRATION_REQUIRED: 'Perlu kalibrasi',
  FATIGUE_CANDIDATE: 'Kandidat fatigue',
  NON_FATIGUE_CANDIDATE: 'Kandidat tidak fatigue',
  FATIGUE: 'Fatigue',
  NON_FATIGUE: 'Tidak fatigue',
  UNCERTAIN: 'Tidak pasti',
  PENDING_SP7: 'Menunggu SP-7',
  INVALID_SP7: 'SP-7 tidak sah',
}
const UNKNOWN_REASON: Record<string, string> = {
  no_face: 'wajah tidak terdeteksi',
  head_pose: 'kepala berpaling',
  eyes_disagree: 'dua mata berbeda',
  gap: 'frame tidak diproses',
  eye_out_of_frame: 'mata di luar gambar',
  face_too_small: 'wajah terlalu kecil',
  invalid_landmark: 'landmark tidak sah',
  no_calibration: 'belum dikalibrasi',
  calibration: 'perekaman kalibrasi',
}

export const labelText = (status: string) => STATUS_TEXT[status] ?? status

export const percent = (value: number | null | undefined, digits = 0) =>
  value == null ? '—' : `${(value * 100).toFixed(digits)}%`

/** Penyebab terbesar data tidak teramati, atau null bila window valid. */
export function mainUnknownReason(w: LabelWindow): string | null {
  if (w.window_quality_status === 'OK') return null
  const top = Object.entries(w.unknown_detail).sort((a, b) => b[1] - a[1])[0]
  return top && top[1] >= 1 ? `terbanyak: ${UNKNOWN_REASON[top[0]] ?? top[0]} (${top[1].toFixed(0)} dtk)` : null
}

const REVEAL_KEY = 'atc.labels.reveal'

/** Hasil tersembunyi secara bawaan; pilihan peneliti hanya berlaku selama tab ini terbuka. */
export function useRevealLabels(): [boolean, (reveal: boolean) => void] {
  const [reveal, setReveal] = useState(() => sessionStorage.getItem(REVEAL_KEY) === 'true')
  return [
    reveal,
    (value) => {
      sessionStorage.setItem(REVEAL_KEY, String(value))
      setReveal(value)
    },
  ]
}
