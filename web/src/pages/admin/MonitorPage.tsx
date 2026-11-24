import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import EventPanel from '../../components/EventPanel'
import ShiftControls from '../../components/ShiftControls'
import StationCard from '../../components/StationCard'
import { apiGet, type Shift, type StationStatus, type SystemStatus, type TabletRow } from '../../lib/api'
import { formatClock, useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

const POLL_MS = 2000
const SYSTEM_POLL_MS = 30_000

// Monitor (beranda admin, arsitektur §16): status bar, kepala shift, dua kartu meja, panel event.
// Semua state dibaca dari server tiap 2 detik, sehingga refresh/tab baru/ganti laptop tetap aman.
export default function MonitorPage() {
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const { serverNow } = useServerClock()
  const [stations, setStations] = useState<StationStatus[] | null>(null)
  const [tablets, setTablets] = useState<TabletRow[]>([])
  const [active, setActive] = useState<Shift | null>(null)
  const [prepared, setPrepared] = useState<Shift[]>([])
  const [chosenId, setChosenId] = useState<string>('')
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [st, rec, stopping, prep] = await Promise.all([
        apiGet<StationStatus[]>('/api/admin/stations'),
        apiGet<Shift[]>('/api/admin/shifts?status=recording'),
        apiGet<Shift[]>('/api/admin/shifts?status=stopping'),
        apiGet<Shift[]>('/api/admin/shifts?status=prepared'),
      ])
      setStations(st)
      setActive(rec[0] ?? stopping[0] ?? null)
      // Shift yang disiapkan paling awal dibuat = urutan pemakaian yang wajar (shift 1, lalu shift 2).
      setPrepared([...prep].reverse())
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  // Tablet & KSS/SP-7 (K3) dimuat terpisah: gagal memuatnya tidak mengganggu status kamera.
  const loadTablets = useCallback(async () => {
    try {
      setTablets(await apiGet<TabletRow[]>('/api/admin/tablets'))
    } catch {
      setTablets([])
    }
  }, [])

  const loadSystem = useCallback(async () => {
    try {
      setSystem(await apiGet<SystemStatus>('/api/admin/system'))
    } catch {
      // ditampilkan sebagai "—"; error utama sudah dari load()
    }
  }, [])

  useEffect(() => {
    load()
    loadSystem()
    loadTablets()
    const poll = setInterval(() => {
      load()
      loadTablets()
    }, POLL_MS)
    const pollSystem = setInterval(loadSystem, SYSTEM_POLL_MS)
    return () => {
      clearInterval(poll)
      clearInterval(pollSystem)
    }
  }, [load, loadSystem, loadTablets])

  const chosen = prepared.find((s) => s.shift_id === chosenId) ?? prepared[0] ?? null

  // Prasyarat tombol Mulai (§16); server tetap memeriksa ulang saat Start.
  const startBlockedReason = useMemo(() => {
    if (!stations) return 'Memuat status meja…'
    const mtxError = stations.find((s) => s.stream_error)?.stream_error
    if (mtxError) return `MediaMTX tidak bisa dihubungi: ${mtxError}`
    const notReady = stations.filter((s) => !s.stream?.available).map((s) => s.label)
    if (notReady.length) return `Kamera belum tersedia: ${notReady.join(', ')}`
    if (system && !system.disk.enough)
      return `Sisa disk ${system.disk.free_gb} GB di bawah ambang ${system.disk.min_free_gb} GB`
    return null
  }, [stations, system])

  const recordingNow = active?.status === 'recording'
  const mtxDown = stations?.some((s) => s.stream_error) ?? false

  return (
    <>
      <div className={`statusbar ${recordingNow ? 'rec' : ''}`}>
        <span>
          Jam server ({tz}) <strong className="mono">{formatClock(serverNow, tz)}</strong>
        </span>
        <span className={recordingNow ? 'rec-dot' : 'muted'}>{recordingNow ? '● REC' : 'Tidak merekam'}</span>
        <span>
          Disk{' '}
          {system ? (
            <strong className={system.disk.enough ? '' : 'error'}>{system.disk.free_gb} GB kosong</strong>
          ) : (
            '—'
          )}
        </span>
        <span>
          MediaMTX{' '}
          {stations ? <strong className={mtxDown ? 'error' : 'ok'}>{mtxDown ? 'tidak terhubung' : 'terhubung'}</strong> : '—'}
        </span>
      </div>
      {error && <p className="error">Tidak dapat memuat status dari server: {error}</p>}

      <section className="card">
        {active ? (
          <ShiftControls shift={active} serverNow={serverNow} onChanged={load} linkToDetail />
        ) : chosen ? (
          <>
            {prepared.length > 1 && (
              <label className="inline-label">
                Shift berikutnya:{' '}
                <select value={chosen.shift_id} onChange={(e) => setChosenId(e.target.value)}>
                  {prepared.map((s) => (
                    <option key={s.shift_id} value={s.shift_id}>
                      {s.label} ({s.shift_id})
                    </option>
                  ))}
                </select>
              </label>
            )}
            <ShiftControls
              shift={chosen}
              serverNow={serverNow}
              onChanged={load}
              linkToDetail
              startBlockedReason={startBlockedReason}
            />
            <p className="muted small">
              {chosen.assignments
                .filter((a) => a.seq === (chosen.current_seq ?? chosen.sessions_per_shift))
                .map((a) => `${a.station_label}: ${a.subject_note ? `${a.subject_note} (${a.subject_id})` : a.subject_id}`)
                .join(' · ')}{' '}
              — tiap Ganti sesi, kedua operator bertukar meja.
            </p>
          </>
        ) : (
          <p className="muted">
            Tidak ada shift yang sedang merekam atau disiapkan. <Link to="/admin/shift">Buat shift</Link>.
          </p>
        )}
      </section>

      <div className="station-grid">
        {stations?.map((s) => (
          <StationCard
            key={s.name}
            station={s}
            tablet={tablets.find((t) => t.station === s.name) ?? null}
            serverNow={serverNow}
            timeZone={tz}
          />
        ))}
      </div>

      <EventPanel timeZone={tz} />
    </>
  )
}
