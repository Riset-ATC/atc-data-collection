import { useEffect, useState } from 'react'
import { apiGet, type Health } from '../../lib/api'
import { estimateClock, type ClockSample } from '../../lib/time'

const DISPLAY_TZ = 'Asia/Jakarta' // akan diambil dari konfigurasi server (ATC_DISPLAY_TZ) di tahap berikutnya

function formatServerTime(epochMs: number): string {
  return new Intl.DateTimeFormat('id-ID', {
    timeZone: DISPLAY_TZ,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(epochMs))
}

// Halaman awal admin (C1): hanya memastikan frontend ↔ backend terhubung
// dan menampilkan jam server. Monitor meja, sesi, dan login menyusul (C4–C8).
export default function AdminHome() {
  const [health, setHealth] = useState<Health | null>(null)
  const [clock, setClock] = useState<ClockSample | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        const [h, c] = await Promise.all([apiGet<Health>('/api/health'), estimateClock()])
        if (!cancelled) {
          setHealth(h)
          setClock(c)
          setError(null)
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e))
      }
    }
    load()
    const refresh = setInterval(load, 30_000)
    const tick = setInterval(() => setNow(Date.now()), 250)
    return () => {
      cancelled = true
      clearInterval(refresh)
      clearInterval(tick)
    }
  }, [])

  return (
    <div className="page">
      <header className="header">
        <h1>ATC Video Collection</h1>
        <span className="muted">Panel peneliti</span>
      </header>

      <section className="card">
        <h2>Status server</h2>
        {error && <p className="error">Tidak dapat terhubung ke server: {error}</p>}
        {!error && !health && <p className="muted">Memuat…</p>}
        {health && (
          <dl className="kv">
            <dt>Status</dt>
            <dd className="ok">{health.status === 'ok' ? 'Terhubung' : health.status}</dd>
            <dt>Versi API</dt>
            <dd>{health.version}</dd>
            <dt>Jam server ({DISPLAY_TZ})</dt>
            <dd className="mono">{clock ? formatServerTime(now + clock.offsetMs) : '—'}</dd>
            <dt>Selisih jam laptop vs server</dt>
            <dd className="mono">
              {clock ? `${clock.offsetMs.toFixed(0)} ms (RTT ${clock.rttMs.toFixed(0)} ms)` : '—'}
            </dd>
          </dl>
        )}
      </section>

      <p className="muted">Monitor meja, sesi, dan login akan tersedia pada tahap berikutnya.</p>
    </div>
  )
}
