import { useCallback, useEffect, useState } from 'react'
import CameraAssignments from '../../components/CameraAssignments'
import { apiGet, type DatabaseStatus, type Health, type StationStatus, type SystemStatus } from '../../lib/api'
import { formatBytes, formatDateTime } from '../../lib/format'
import { formatClock, useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

function DatabaseBadge({ db }: { db: DatabaseStatus }) {
  if (db.status === 'ok') return <span className="ok">Siap (skema {db.current})</span>
  if (db.status === 'needs_migration')
    return (
      <span className="warn">
        Perlu migrasi — jalankan <code>alembic upgrade head</code> di folder server ({db.current ?? 'kosong'} → {db.head})
      </span>
    )
  return <span className="error">Error ({db.detail})</span>
}

// Layar Sistem (arsitektur §16): status server & database, jam, disk, dan status path MediaMTX.
export default function SystemPage() {
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const { serverNow, offsetMs, rttMs } = useServerClock()
  const [health, setHealth] = useState<Health | null>(null)
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [stations, setStations] = useState<StationStatus[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [h, sys, st] = await Promise.all([
        apiGet<Health>('/api/health'),
        apiGet<SystemStatus>('/api/admin/system'),
        apiGet<StationStatus[]>('/api/admin/stations'),
      ])
      setHealth(h)
      setSystem(sys)
      setStations(st)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  useEffect(() => {
    load()
    const poll = setInterval(load, 5000)
    return () => clearInterval(poll)
  }, [load])

  return (
    <>
      {error && <p className="error">Tidak dapat memuat status: {error}</p>}
      <section className="card">
        <h2>Server</h2>
        <dl className="kv">
          <dt>API</dt>
          <dd>{health ? <span className="ok">Terhubung (versi {health.version})</span> : '—'}</dd>
          <dt>Database</dt>
          <dd>{health ? <DatabaseBadge db={health.database} /> : '—'}</dd>
          <dt>Jam server ({tz})</dt>
          <dd className="mono">{formatClock(serverNow, tz)}</dd>
          <dt>Selisih jam laptop vs server</dt>
          <dd className="mono">
            {offsetMs != null ? `${offsetMs.toFixed(0)} ms (RTT ${rttMs?.toFixed(0)} ms)` : '—'}
          </dd>
          <dt>Mode</dt>
          <dd>
            Sesi acuan {uiConfig.session_min} menit (Ganti sesi manual) · batas shift {uiConfig.shift_max_hours} jam
            {uiConfig.test_mode && <span className="tag">MODE UJI aktif</span>}
          </dd>
        </dl>
      </section>

      <section className="card">
        <h2>Penyimpanan rekaman</h2>
        {system ? (
          <dl className="kv">
            <dt>Folder</dt>
            <dd className="mono">{system.disk.recordings_dir}</dd>
            <dt>Sisa disk</dt>
            <dd className={system.disk.enough ? '' : 'error'}>
              {system.disk.free_gb} GB dari {system.disk.total_gb} GB (ambang mulai shift {system.disk.min_free_gb} GB)
            </dd>
          </dl>
        ) : (
          <p className="muted">Memuat…</p>
        )}
      </section>

      <CameraAssignments stations={stations} />

      <section className="card">
        <h2>MediaMTX</h2>
        {stations?.[0]?.stream_error && <p className="error">{stations[0].stream_error}</p>}
        {stations && (
          <table className="table">
            <thead>
              <tr>
                <th>Path</th>
                <th>Tersedia</th>
                <th>Sejak</th>
                <th>Track</th>
                <th>Byte masuk</th>
                <th>Frame error</th>
                <th>Penonton</th>
              </tr>
            </thead>
            <tbody>
              {stations
                .flatMap((s) => [
                  { path: s.name, st: s.stream, optional: false },
                  ...(s.top ? [{ path: s.top.path, st: s.top.stream, optional: true }] : []),
                ])
                .map(({ path, st, optional }) => {
                  const t = st?.tracks?.[0]
                  return (
                    <tr key={path}>
                      <td className="mono">
                        {path}
                        {optional && <span className="muted small"> (opsional)</span>}
                      </td>
                      <td className={st?.available ? 'ok' : optional ? 'warn' : 'error'}>
                        {st ? (st.available ? 'ya' : 'tidak') : '—'}
                      </td>
                      <td>{formatDateTime(st?.available_since ?? null, tz)}</td>
                      <td>{t ? `${t.codec} ${t.width}×${t.height}` : '—'}</td>
                      <td>{formatBytes(st?.inbound_bytes ?? null)}</td>
                      <td>{st?.inbound_frames_in_error ?? '—'}</td>
                      <td>{st?.readers ?? '—'}</td>
                    </tr>
                  )
                })}
            </tbody>
          </table>
        )}
        <p className="muted small">
          Control API MediaMTX v1.21.3 tidak menyediakan penghitung frame, sehingga FPS diukur dari file segmen (C10).
        </p>
      </section>
    </>
  )
}
