// Tampilan waktu: data selalu UTC dari server, ditampilkan di zona ATC_DISPLAY_TZ (arsitektur §16).

export function formatDateTime(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return '—'
  return new Intl.DateTimeFormat('id-ID', {
    timeZone,
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(iso))
}

export const SHIFT_STATUS_LABEL: Record<string, string> = {
  prepared: 'Siap',
  recording: 'Merekam',
  stopping: 'Menghentikan',
  finalized: 'Selesai',
  cancelled: 'Dibatalkan',
  error: 'Error',
}

// Sisa waktu "mm:ss" / "h:mm:ss" menuju target (jam server = jam lokal + offset).
export function formatCountdown(targetIso: string | null, nowMs: number): string {
  if (!targetIso) return '—'
  const diff = Math.max(0, Math.round((new Date(targetIso).getTime() - nowMs) / 1000))
  const h = Math.floor(diff / 3600)
  const m = Math.floor((diff % 3600) / 60)
  const s = diff % 60
  const mm = String(m).padStart(2, '0')
  const ss = String(s).padStart(2, '0')
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}

export function formatBytes(bytes: number | null): string {
  if (bytes == null) return '—'
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024).toFixed(0)} KB`
}

// Lama berjalan "h:mm:ss" sejak `fromIso` (jam server = jam lokal + offset).
export function formatElapsed(fromIso: string | null, nowMs: number): string {
  if (!fromIso) return '—'
  const total = Math.max(0, Math.floor((nowMs - new Date(fromIso).getTime()) / 1000))
  const h = Math.floor(total / 3600)
  const m = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
  const sec = String(total % 60).padStart(2, '0')
  return `${h}:${m}:${sec}`
}
