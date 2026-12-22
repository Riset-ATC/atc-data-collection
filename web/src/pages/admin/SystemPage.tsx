import { useCallback, useEffect, useState } from 'react'
import LineChart, { type Series } from '../../components/LineChart'
import { buttonClass, Card, cx, Notice, PageHeader, StatusText, tableClass } from '../../components/ui'
import { apiGet, errorText, type DatabaseStatus, type Health, type MetricsHistory, type StationStatus, type SystemStatus } from '../../lib/api'
import { formatBytes, formatDateTime } from '../../lib/format'
import { formatClock, useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

// Warna seri FPS (lolos validasi palet); urutan mengikuti kamera
const FPS_COLORS = ['#257de0', '#00b894', '#6a4ce2', '#ee7fac']
const SINGLE = 'var(--color-action)'

function DatabaseRow({ db }: { db: DatabaseStatus | undefined }) {
  if (!db) return <>—</>
  if (db.status === 'ok') return <StatusText tone="ok">Siap (skema {db.current})</StatusText>
  if (db.status === 'needs_migration')
    return (
      <StatusText tone="warn">
        Perlu migrasi: jalankan <code>alembic upgrade head</code> ({db.current ?? 'kosong'} → {db.head})
      </StatusText>
    )
  return <StatusText tone="bad">Error ({db.detail})</StatusText>
}

function pathLabel(path: string): string {
  const m = /^meja(\d+)(_atas)?$/.exec(path)
  return m ? `Meja ${m[1]} ${m[2] ? 'atas' : 'wajah'}` : path
}

function KV({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(160px,240px)_1fr] gap-x-6 gap-y-2.5 text-[15px]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="m-0 min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

// Sistem: server, penyimpanan, grafik FPS/CPU/RAM, dan status path MediaMTX
export default function SystemPage() {
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const { serverNow, offsetMs, rttMs } = useServerClock()
  const [health, setHealth] = useState<Health | null>(null)
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [stations, setStations] = useState<StationStatus[] | null>(null)
  const [metrics, setMetrics] = useState<MetricsHistory | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [h, sys, st, m] = await Promise.all([
        apiGet<Health>('/api/health'),
        apiGet<SystemStatus>('/api/admin/system'),
        apiGet<StationStatus[]>('/api/admin/stations'),
        apiGet<MetricsHistory>('/api/admin/metrics'),
      ])
      setHealth(h)
      setSystem(sys)
      setStations(st)
      setMetrics(m)
      setError(null)
    } catch (err) {
      setError(errorText(err))
    }
  }, [])

  useEffect(() => {
    load()
    const poll = setInterval(load, 5000)
    return () => clearInterval(poll)
  }, [load])

  const points = metrics?.points ?? []
  const times = points.map((p) => p.t)
  const fpsSeries: Series[] = (metrics?.paths ?? []).map((path, i) => ({
    key: path,
    label: pathLabel(path),
    color: FPS_COLORS[i % FPS_COLORS.length],
    values: points.map((p) => p.fps[path] ?? null),
  }))
  const fpsMax = Math.max(uiConfig.camera_target?.fps ?? 30, ...fpsSeries.flatMap((s) => s.values.filter((v): v is number => v != null)))
  const windowS = metrics?.window_s ?? 3600
  const gapS = (metrics?.interval_s ?? 10) * 3

  return (
    <>
      <PageHeader title="Sistem" />
      {error && (
        <div className="mb-4">
          <Notice tone="bad">Tidak dapat memuat status: {error}</Notice>
        </div>
      )}
      <div className="flex flex-col gap-6">
        <Card title="Server">
          <KV
            rows={[
              ['API', health ? <StatusText tone="ok">Terhubung (versi {health.version})</StatusText> : '—'],
              ['Database', <DatabaseRow db={health?.database} />],
              [`Jam server (${tz})`, <span className="tabular">{formatClock(serverNow, tz)}</span>],
              ['Selisih jam laptop vs server', <span className="tabular">{offsetMs != null ? `${offsetMs.toFixed(0)} ms (RTT ${rttMs?.toFixed(0)} ms)` : '—'}</span>],
              [
                'Mode',
                uiConfig.test_mode ? (
                  <StatusText tone="warn">Mode uji</StatusText>
                ) : (
                  <StatusText tone="ok">Mode aktif</StatusText>
                ),
              ],
            ]}
          />
        </Card>

        <Card title="Penyimpanan rekaman">
          {system ? (
            <KV
              rows={[
                ['Folder', <code>{system.disk.recordings_dir}</code>],
                [
                  'Sisa disk',
                  <span className={cx('tabular', !system.disk.enough && 'font-semibold text-bad')}>
                    {system.disk.free_gb.toFixed(2)} GB dari {system.disk.total_gb.toFixed(0)} GB
                  </span>,
                ],
              ]}
            />
          ) : (
            <p className="text-muted">Memuat…</p>
          )}
        </Card>

        <Card title="Log kondisi server">
          <p className="mb-3 text-sm text-muted">
            Dicatat tiap 2 detik oleh server, juga saat dashboard tidak dibuka: CPU, RAM, suhu CPU/GPU/NVMe, daya prosesor, adaptor
            listrik, jumlah kamera aktif, perangkat USB, WiFi/LAN, serta baris BOOT setiap server menyala. Berkas CSV (pemisah
            titik koma) untuk Excel. Untuk mencari penyebab server mati mendadak, lihat baris tepat sebelum setiap BOOT.
          </p>
          <div className="flex flex-wrap gap-2">
            {[
              ['24 jam terakhir', '?hours=24'],
              ['7 hari terakhir', '?hours=168'],
              ['Semua', ''],
            ].map(([label, query]) => (
              <a key={label} className={buttonClass('secondary', 'sm')} href={`/api/admin/system/condition-log.csv${query}`}>
                Unduh {label} (CSV)
              </a>
            ))}
          </div>
        </Card>

        <Card title="Grafik monitoring" actions={<span className="text-[13px] text-muted">1 jam terakhir</span>}>
          <div className="flex flex-col gap-6">
            <section>
              <h3 className="mb-2 text-[15px] font-semibold">FPS kamera</h3>
              {uiConfig.fps_probe === false && <p className="mb-2 text-[13px] text-muted">Pengukur FPS dimatikan (ATC_FPS_PROBE=false).</p>}
              <LineChart times={times} windowS={windowS} gapS={gapS} series={fpsSeries} yMax={fpsMax * 1.1} unit=" fps" timeZone={tz} ariaLabel="FPS per kamera, satu jam terakhir" />
            </section>
            <div className="grid gap-6 lg:grid-cols-2">
              <section>
                <h3 className="mb-2 text-[15px] font-semibold">CPU</h3>
                <LineChart
                  times={times}
                  windowS={windowS}
                  gapS={gapS}
                  series={[{ key: 'cpu', label: 'CPU', color: SINGLE, values: points.map((p) => p.cpu) }]}
                  yMax={100}
                  unit="%"
                  timeZone={tz}
                  area
                  height={160}
                  ariaLabel="Pemakaian CPU server (%), satu jam terakhir"
                />
              </section>
              <section>
                <h3 className="mb-2 text-[15px] font-semibold">RAM</h3>
                <LineChart
                  times={times}
                  windowS={windowS}
                  gapS={gapS}
                  series={[{ key: 'ram', label: 'RAM', color: SINGLE, values: points.map((p) => p.ram) }]}
                  yMax={100}
                  unit="%"
                  timeZone={tz}
                  area
                  height={160}
                  ariaLabel="Pemakaian RAM server (%), satu jam terakhir"
                />
              </section>
            </div>
          </div>
        </Card>

        <Card title="MediaMTX" bodyClassName="px-0 pb-2">
          {stations?.[0]?.stream_error && (
            <div className="px-5 pb-3">
              <Notice tone="bad">{stations[0].stream_error}</Notice>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className={tableClass.table}>
              <thead>
                <tr>
                  {['Path', 'Tersedia', 'Sejak', 'Track', 'FPS', 'Byte masuk', 'Frame error'].map((h, i) => (
                    <th key={h} className={cx(tableClass.th, i === 0 && 'pl-5')}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {stations
                  ?.flatMap((s) => [
                    { path: s.name, st: s.stream, optional: false },
                    ...(s.top ? [{ path: s.top.path, st: s.top.stream, optional: true }] : []),
                  ])
                  .map(({ path, st, optional }) => {
                    const t = st?.tracks?.[0]
                    return (
                      <tr key={path}>
                        <td className={cx(tableClass.td, 'pl-5')}>
                          <code>{path}</code>
                        </td>
                        <td className={tableClass.td}>
                          {st ? st.available ? <StatusText tone="ok">ya</StatusText> : <StatusText tone={optional ? 'warn' : 'bad'}>tidak</StatusText> : '—'}
                        </td>
                        <td className={cx(tableClass.td, 'tabular')}>{formatDateTime(st?.available_since ?? null, tz)}</td>
                        <td className={tableClass.td}>{t ? `${t.codec} ${t.width}×${t.height}` : '—'}</td>
                        <td className={cx(tableClass.td, 'tabular')}>{st?.fps != null ? Math.round(st.fps) : '—'}</td>
                        <td className={cx(tableClass.td, 'tabular')}>{formatBytes(st?.inbound_bytes ?? null)}</td>
                        <td className={cx(tableClass.td, 'tabular')}>{st?.inbound_frames_in_error ?? '—'}</td>
                      </tr>
                    )
                  })}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </>
  )
}
