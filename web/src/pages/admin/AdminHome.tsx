import { useEffect, useState } from 'react'
import LiveView from '../../components/LiveView'
import { apiGet, type DatabaseStatus, type Health, type UiConfig } from '../../lib/api'
import { estimateClock, type ClockSample } from '../../lib/time'

function formatServerTime(epochMs: number, timeZone: string): string {
  return new Intl.DateTimeFormat('id-ID', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(epochMs))
}

function DatabaseBadge({ db }: { db: DatabaseStatus }) {
  if (db.status === 'ok') return <span className="ok">Siap (skema {db.current})</span>
  if (db.status === 'needs_migration')
    return (
      <span className="warn">
        Perlu migrasi — jalankan <code>alembic upgrade head</code> di folder server (
        {db.current ?? 'kosong'} → {db.head})
      </span>
    )
  return <span className="error">Error ({db.detail})</span>
}

// Halaman awal admin (C1–C2): status server, jam server, dan live view tiap meja.
// Login, sesi, dan kontrol rekaman menyusul (C4–C8).
export default function AdminHome() {
  const [health, setHealth] = useState<Health | null>(null)
  const [uiConfig, setUiConfig] = useState<UiConfig | null>(null)
  const [clock, setClock] = useState<ClockSample | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        const [h, cfg, c] = await Promise.all([
          apiGet<Health>('/api/health'),
          apiGet<UiConfig>('/api/ui-config'),
          estimateClock(),
        ])
        if (!cancelled) {
          setHealth(h)
          setUiConfig(cfg)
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

  const tz = uiConfig?.display_tz ?? 'Asia/Jakarta'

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
            <dt>Database</dt>
            <dd>
              <DatabaseBadge db={health.database} />
            </dd>
            <dt>Jam server ({tz})</dt>
            <dd className="mono">{clock ? formatServerTime(now + clock.offsetMs, tz) : '—'}</dd>
            <dt>Selisih jam laptop vs server</dt>
            <dd className="mono">
              {clock ? `${clock.offsetMs.toFixed(0)} ms (RTT ${clock.rttMs.toFixed(0)} ms)` : '—'}
            </dd>
          </dl>
        )}
      </section>

      {uiConfig && (
        <section className="card">
          <h2>Live view</h2>
          <div className="liveview-grid">
            {uiConfig.stations.map((station, i) => (
              <LiveView key={station} path={station} title={`Meja ${i + 1} (${station})`} />
            ))}
          </div>
          <p className="muted small">
            Live view hanya untuk memantau. Putus-sambung di sini tidak memengaruhi rekaman di server.
          </p>
        </section>
      )}
    </div>
  )
}
