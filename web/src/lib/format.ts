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
