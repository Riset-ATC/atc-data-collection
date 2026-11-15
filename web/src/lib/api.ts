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

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(path, { credentials: 'same-origin' })
  if (!res.ok) {
    throw new ApiError(res.status, `${res.status} ${res.statusText}`)
  }
  return (await res.json()) as T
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
