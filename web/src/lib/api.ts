// Klien API minimal. Semua request lewat path relatif (/api/...) sehingga
// bekerja sama di dev (proxy Vite) maupun produksi (Caddy, satu origin).

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message)
  }
}

// FastAPI mengirim error sebagai {detail: string} atau {detail: [{msg, loc}, ...]} (validasi).
function errorMessage(status: number, statusText: string, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((d: { msg?: string; loc?: unknown[] }) => {
        const field = Array.isArray(d.loc) ? d.loc.filter((x) => x !== 'body').join('.') : ''
        return field ? `${field}: ${d.msg}` : (d.msg ?? '')
      })
      .join('; ')
  }
  return `${status} ${statusText}`
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let parsed: unknown = null
    try {
      parsed = await res.json()
    } catch {
      // respons bukan JSON
    }
    throw new ApiError(res.status, errorMessage(res.status, res.statusText, parsed))
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>('GET', path)
}

export function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>('POST', path, body ?? {})
}

export interface DatabaseStatus {
  status: 'ok' | 'needs_migration' | 'error'
  current?: string | null
  head?: string | null
  detail?: string
}

export interface Health {
  status: string
  version: string
  server_time_utc: string
  database: DatabaseStatus
}

export interface UiConfig {
  stations: string[]
  display_tz: string
}

export interface ServerTime {
  t1: number
  t2: number
}

export interface Me {
  username: string
  role: string
}

export interface Station {
  name: string
  label: string
}

export interface Subject {
  subject_id: string
  note: string | null
  created_at: string
}

export type ShiftStatus = 'prepared' | 'recording' | 'stopping' | 'finalized' | 'cancelled' | 'error'

export interface Assignment {
  seq: number
  station: string
  station_label: string
  subject_id: string
  subject_note: string | null
  starts_at: string | null
  ends_at: string | null
}

export interface Shift {
  shift_id: string
  label: string
  note: string | null
  status: ShiftStatus
  test_mode: boolean
  session_duration_min: number
  sessions_per_shift: number
  created_at: string
  start_requested_at: string | null
  first_segment_at: string | null
  swap_at: string | null
  auto_stop_at: string | null
  stop_requested_at: string | null
  finalized_at: string | null
  stop_reason: string | null
  error_message: string | null
  recording_dir: string | null
  assignments: Assignment[]
}

export interface ShiftEvent {
  id: number
  shift_id: string | null
  station: string | null
  type: string
  source: string
  server_ts: string
  client_ts: string | null
  payload: Record<string, unknown> | null
}
