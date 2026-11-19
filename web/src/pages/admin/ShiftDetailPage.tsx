import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { apiGet, apiPost, type Shift, type ShiftEvent } from '../../lib/api'
import { formatDateTime, SHIFT_STATUS_LABEL } from '../../lib/format'
import { useAdmin } from './AdminLayout'

// Detail shift: info, penugasan per sesi, timeline event. Start/stop menyusul di C7–C8.
export default function ShiftDetailPage() {
  const { shiftId = '' } = useParams()
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const [shift, setShift] = useState<Shift | null>(null)
  const [events, setEvents] = useState<ShiftEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const [s, ev] = await Promise.all([
        apiGet<Shift>(`/api/admin/shifts/${shiftId}`),
        apiGet<ShiftEvent[]>(`/api/admin/shifts/${shiftId}/events`),
      ])
      setShift(s)
      setEvents(ev)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [shiftId])

  useEffect(() => {
    load()
  }, [load])

  async function cancel() {
    if (!shift || !window.confirm(`Batalkan shift "${shift.label}"? Subjeknya bisa dipakai shift lain.`)) return
    setBusy(true)
    try {
      await apiPost<Shift>(`/api/admin/shifts/${shift.shift_id}/cancel`)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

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
                <button className="danger" onClick={cancel} disabled={busy}>
                  Batalkan shift
                </button>
              )}
            </div>
            <dl className="kv">
              <dt>ID shift</dt>
              <dd className="mono">{shift.shift_id}</dd>
              <dt>Durasi</dt>
              <dd>
                {shift.sessions_per_shift} sesi × {shift.session_duration_min} menit (tukar subjek di menit{' '}
                {shift.session_duration_min}, berhenti di menit {shift.session_duration_min * shift.sessions_per_shift})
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
              <dd>{formatDateTime(shift.auto_stop_at, tz)}</dd>
            </dl>
            <p className="muted small">Start/stop rekaman dari dashboard menyusul (C7–C8).</p>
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
