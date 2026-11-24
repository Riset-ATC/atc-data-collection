import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import ShiftControls from '../../components/ShiftControls'
import ShiftQuestionnaireCard from '../../components/ShiftQuestionnaireCard'
import { apiGet, type Segment, type Shift, type ShiftEvent } from '../../lib/api'
import { eventLabel, isAlert } from '../../lib/events'
import { formatBytes, formatDateTime } from '../../lib/format'
import { useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

const LIVE_STATUSES = new Set(['recording', 'stopping'])
const STOP_REASON_LABEL: Record<string, string> = { manual: 'manual', auto_duration: 'otomatis', error: 'error' }

// Detail shift: info, Start/Stop (C7), hitung mundur, penugasan per sesi, segmen, kuesioner/PVT/ekspor (K3),
// timeline event.
// Semua state dari server; timer tukar & stop berjalan di server walau halaman ini ditutup.
export default function ShiftDetailPage() {
  const { shiftId = '' } = useParams()
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const [shift, setShift] = useState<Shift | null>(null)
  const [events, setEvents] = useState<ShiftEvent[]>([])
  const [segments, setSegments] = useState<Segment[]>([])
  const [error, setError] = useState<string | null>(null)
  const { serverNow } = useServerClock()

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
  }, [load])

  // Selama merekam/menghentikan, segarkan dari server tiap 2 detik.
  const live = shift ? LIVE_STATUSES.has(shift.status) : false
  useEffect(() => {
    if (!live) return
    const poll = setInterval(load, 2000)
    return () => clearInterval(poll)
  }, [live, load])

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
            <ShiftControls shift={shift} serverNow={serverNow} onChanged={load} />
            <dl className="kv">
              <dt>ID shift</dt>
              <dd className="mono">{shift.shift_id}</dd>
              <dt>Sesi</dt>
              <dd>
                {shift.swap_at ? (
                  <>
                    Shift model lama: 2 sesi × {shift.session_duration_min} menit, pergantian otomatis di menit{' '}
                    {shift.session_duration_min}.
                  </>
                ) : (
                  <>
                    {shift.sessions_per_shift} sesi sejauh ini. Sesi berganti saat peneliti menekan <strong>Ganti sesi</strong>{' '}
                    (kedua operator bertukar meja); tanda muncul setelah {shift.session_duration_min} menit.
                    {shift.max_duration_min && <> Batas shift {shift.max_duration_min / 60} jam sejak rekaman mulai.</>}
                  </>
                )}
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
              {shift.swap_at && (
                <>
                  <dt>Sesi 1 berakhir</dt>
                  <dd>{formatDateTime(shift.swap_at, tz)}</dd>
                </>
              )}
              <dt>Auto-stop (batas shift)</dt>
              <dd>{formatDateTime(shift.auto_stop_at, tz)}</dd>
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

          <ShiftQuestionnaireCard shiftId={shift.shift_id} serverNow={serverNow} timeZone={tz} />

          <section className="card">
            <h2>Timeline event</h2>
            {events.length === 0 && <p className="muted">Belum ada event.</p>}
            {events.length > 0 && (
              <table className="table">
                <thead>
                  <tr>
                    <th>Waktu server</th>
                    <th>Event</th>
                    <th>Kode</th>
                    <th>Sumber</th>
                    <th>Meja</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((e) => (
                    <tr key={e.id} className={isAlert(e) ? 'alert' : undefined}>
                      <td>{formatDateTime(e.server_ts, tz)}</td>
                      <td>{eventLabel(e)}</td>
                      <td className="mono small muted">{e.type}</td>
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
