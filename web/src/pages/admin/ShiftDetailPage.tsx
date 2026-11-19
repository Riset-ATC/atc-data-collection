import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { apiGet, apiPost, type Segment, type Shift, type ShiftEvent } from '../../lib/api'
import { formatBytes, formatCountdown, formatDateTime, SHIFT_STATUS_LABEL } from '../../lib/format'
import { estimateClock } from '../../lib/time'
import { useAdmin } from './AdminLayout'

const LIVE_STATUSES = new Set(['recording', 'stopping'])
const STOP_REASON_LABEL: Record<string, string> = { manual: 'manual', auto_duration: 'otomatis', error: 'error' }

// Detail shift: info, Start/Stop (C7), hitung mundur, penugasan per sesi, segmen, timeline event.
// Semua state dari server; timer tukar & stop berjalan di server walau halaman ini ditutup.
export default function ShiftDetailPage() {
  const { shiftId = '' } = useParams()
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const [shift, setShift] = useState<Shift | null>(null)
  const [events, setEvents] = useState<ShiftEvent[]>([])
  const [segments, setSegments] = useState<Segment[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [offsetMs, setOffsetMs] = useState(0)
  const [now, setNow] = useState(Date.now())

  const load = useCallback(async () => {
    try {
      const [s, ev, seg] = await Promise.all([
        apiGet<Shift>(`/api/admin/shifts/${shiftId}`),
        apiGet<ShiftEvent[]>(`/api/admin/shifts/${shiftId}/events`),
        apiGet<Segment[]>(`/api/admin/shifts/${shiftId}/segments`),
      ])
      setShift(s)
      setEvents(ev)
      setSegments(seg)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [shiftId])

  useEffect(() => {
    load()
    estimateClock()
      .then((c) => setOffsetMs(c.offsetMs))
      .catch(() => {})
    const tick = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(tick)
  }, [load])

  // Selama merekam/menghentikan, segarkan dari server tiap 2 detik.
  const live = shift ? LIVE_STATUSES.has(shift.status) : false
  useEffect(() => {
    if (!live) return
    const poll = setInterval(load, 2000)
    return () => clearInterval(poll)
  }, [live, load])

  async function act(action: 'start' | 'stop' | 'cancel' | 'handover-done', confirmText?: string) {
    if (!shift || (confirmText && !window.confirm(confirmText))) return
    setBusy(true)
    setError(null)
    try {
      await apiPost<Shift>(`/api/admin/shifts/${shift.shift_id}/${action}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
      await load()
    }
  }

  const serverNow = now + offsetMs

  return (
    <>
      <p>
        <Link to="/admin/shift">← Daftar shift</Link>
      </p>
      {error && <p className="error">{error}</p>}
      {!shift && !error && <p className="muted">Memuat…</p>}
      {shift && (
        <>
          <section className="card">
            <div className="row">
              <h2>{shift.label}</h2>
              <span className={`status status-${shift.status}`}>{SHIFT_STATUS_LABEL[shift.status] ?? shift.status}</span>
              {shift.test_mode && <span className="tag">MODE UJI</span>}
              <span className="spacer" />
              {shift.status === 'prepared' && (
                <>
                  <button onClick={() => act('start')} disabled={busy}>
                    {busy ? 'Memproses…' : 'Mulai shift'}
                  </button>
                  <button
                    className="danger"
                    onClick={() => act('cancel', `Batalkan shift "${shift.label}"? Subjeknya bisa dipakai shift lain.`)}
                    disabled={busy}
                  >
                    Batalkan shift
                  </button>
                </>
              )}
              {shift.status === 'recording' && (
                <button
                  className="danger"
                  onClick={() => act('stop', `Hentikan rekaman shift "${shift.label}" sekarang, sebelum jadwal auto-stop?`)}
                  disabled={busy}
                >
                  Hentikan shift
                </button>
              )}
            </div>
            {shift.status === 'recording' && (
              <div className="countdown">
                {!shift.first_segment_at ? (
                  <span className="warn">Menunggu segmen pertama dari MediaMTX… timer belum berjalan.</span>
                ) : (
                  <>
                    {shift.phase === 'session_1' && (
                      <>
                        <span>Sesi 1 dari {shift.sessions_per_shift}</span>
                        <span>
                          Sesi 1 berakhir dalam <strong className="mono">{formatCountdown(shift.swap_at, serverNow)}</strong>
                        </span>
                      </>
                    )}
                    {shift.phase === 'session_2' && <span>Sesi 2 dari {shift.sessions_per_shift}</span>}
                    <span>
                      Auto-stop{shift.phase !== 'session_2' && ' (perkiraan)'} dalam{' '}
                      <strong className="mono">{formatCountdown(shift.auto_stop_at, serverNow)}</strong>
                    </span>
                  </>
                )}
              </div>
            )}
            {shift.status === 'recording' && shift.phase === 'handover' && (
              <div className="handover">
                <div>
                  <strong>Masa pergantian operator.</strong> Sesi 1 sudah berakhir; rekaman tetap berjalan. Tekan tombol
                  ini saat operator sesi 2 sudah duduk di mejanya. Bila tidak ditekan, sesi 2 dimulai otomatis dalam{' '}
                  <strong className="mono">{formatCountdown(shift.handover_deadline_at, serverNow)}</strong>.
                </div>
                <button onClick={() => act('handover-done')} disabled={busy}>
                  Pergantian selesai
                </button>
              </div>
            )}
            {shift.status === 'stopping' && <p className="warn">Menunggu segmen terakhir kedua meja dan menulis manifest…</p>}
            {shift.error_message && <p className="error">{shift.error_message}</p>}
            <dl className="kv">
              <dt>ID shift</dt>
              <dd className="mono">{shift.shift_id}</dd>
              <dt>Durasi</dt>
              <dd>
                {shift.sessions_per_shift} sesi × {shift.session_duration_min} menit penuh. Sesi 1 berakhir di menit{' '}
                {shift.session_duration_min}, lalu masa pergantian operator; sesi 2 berjalan {shift.session_duration_min}{' '}
                menit sejak pergantian selesai, lalu rekaman berhenti otomatis.
              </dd>
              {shift.note && (
                <>
                  <dt>Catatan</dt>
                  <dd>{shift.note}</dd>
                </>
              )}
              <dt>Dibuat</dt>
              <dd>{formatDateTime(shift.created_at, tz)}</dd>
              <dt>Segmen pertama</dt>
              <dd>{formatDateTime(shift.first_segment_at, tz)}</dd>
              <dt>Tukar subjek</dt>
              <dd>{formatDateTime(shift.swap_at, tz)}</dd>
              <dt>Auto-stop</dt>
              <dd>
                {formatDateTime(shift.auto_stop_at, tz)}
                {shift.auto_stop_at && shift.phase !== 'session_2' && shift.status === 'recording' && (
                  <span className="muted"> (perkiraan; pasti setelah sesi 2 dimulai)</span>
                )}
              </dd>
              <dt>Berhenti</dt>
              <dd>
                {formatDateTime(shift.stop_requested_at, tz)}
                {shift.stop_reason && <span className="muted"> ({STOP_REASON_LABEL[shift.stop_reason] ?? shift.stop_reason})</span>}
              </dd>
              <dt>Folder rekaman</dt>
              <dd className="mono">{shift.recording_dir ?? '—'}</dd>
            </dl>
            <p className="small">
              <a href={`/api/admin/shifts/${shift.shift_id}/manifest`}>Unduh manifest JSON</a>
            </p>
          </section>

          <section className="card">
            <h2>Segmen rekaman</h2>
            {segments.length === 0 && <p className="muted">Belum ada segmen.</p>}
            {segments.length > 0 && (
              <table className="table">
                <thead>
                  <tr>
                    <th>Meja</th>
                    <th>File</th>
                    <th>Mulai</th>
                    <th>Durasi</th>
                    <th>Ukuran</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {segments.map((seg) => (
                    <tr key={seg.file_path}>
                      <td>{seg.station}</td>
                      <td className="mono small">{seg.file_path}</td>
                      <td>{formatDateTime(seg.file_start_at ?? seg.created_at, tz)}</td>
                      <td>{seg.duration_s != null ? `${seg.duration_s.toFixed(1)} dtk` : '—'}</td>
                      <td>{formatBytes(seg.size_bytes)}</td>
                      <td>{seg.status === 'complete' ? 'Selesai' : 'Ditulis…'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="card">
            <h2>Penugasan meja</h2>
            <table className="table">
              <thead>
                <tr>
                  <th>Sesi</th>
                  <th>Meja</th>
                  <th>Subjek</th>
                  <th>Mulai</th>
                  <th>Selesai</th>
                </tr>
              </thead>
              <tbody>
                {shift.assignments.map((a) => (
                  <tr key={`${a.seq}-${a.station}`}>
                    <td>{a.seq}</td>
                    <td>{a.station_label}</td>
                    <td>
                      <span className="mono">{a.subject_id}</span>
                      {a.subject_note && <span className="muted"> — {a.subject_note}</span>}
                    </td>
                    <td>{formatDateTime(a.starts_at, tz)}</td>
                    <td>{formatDateTime(a.ends_at, tz)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="card">
            <h2>Timeline event</h2>
            {events.length === 0 && <p className="muted">Belum ada event.</p>}
            {events.length > 0 && (
              <table className="table">
                <thead>
                  <tr>
                    <th>Waktu server</th>
                    <th>Event</th>
                    <th>Sumber</th>
                    <th>Meja</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((e) => (
                    <tr key={e.id}>
                      <td>{formatDateTime(e.server_ts, tz)}</td>
                      <td className="mono">{e.type}</td>
                      <td>{e.source}</td>
                      <td>{e.station ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </>
  )
}
