import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { apiGet, apiPost, type Shift, type ShiftStatus, type Station, type Subject } from '../../lib/api'
import { formatDateTime, SHIFT_STATUS_LABEL } from '../../lib/format'
import { useAdmin } from './AdminLayout'

function subjectLabel(s: Subject): string {
  return s.note ? `${s.subject_id} — ${s.note}` : s.subject_id
}

// Ringkasan "Sesi 1: A@meja1, B@meja2" dari penugasan.
export function SessionPlan({ shift }: { shift: Shift }) {
  const bySeq = new Map<number, typeof shift.assignments>()
  for (const a of shift.assignments) bySeq.set(a.seq, [...(bySeq.get(a.seq) ?? []), a])
  return (
    <ul className="plain">
      {[...bySeq.entries()].map(([seq, items]) => (
        <li key={seq}>
          <span className="muted">Sesi {seq}:</span>{' '}
          {items.map((a, i) => (
            <span key={a.station}>
              {i > 0 && ', '}
              {a.station_label} <span className="mono">{a.subject_id}</span>
            </span>
          ))}
        </li>
      ))}
    </ul>
  )
}

function CreateShiftForm({ stations, subjects, onCreated }: { stations: Station[]; subjects: Subject[]; onCreated: (s: Shift) => void }) {
  const { uiConfig } = useAdmin()
  const [duration, setDuration] = useState(String(uiConfig.session_min))
  const [maxDuration, setMaxDuration] = useState(String(uiConfig.shift_max_hours * 60))
  const [label, setLabel] = useState('')
  const [note, setNote] = useState('')
  const [picked, setPicked] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const second = useMemo(() => {
    // Sesi 2 = subjek bertukar meja (dibuat saat peneliti menekan Ganti sesi).
    const order = stations.map((s) => picked[s.name] ?? '')
    return Object.fromEntries(stations.map((s, i) => [s.name, [...order].reverse()[i]]))
  }, [stations, picked])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const shift = await apiPost<Shift>('/api/admin/shifts', {
        label,
        note: note.trim() || null,
        assignments: picked,
        // Durasi acuan & batas shift lain hanya diterima server di mode uji (ATC_TEST_MODE).
        session_duration_min: uiConfig.test_mode ? Number(duration) : undefined,
        max_duration_min: uiConfig.test_mode ? Number(maxDuration) : undefined,
      })
      setLabel('')
      setNote('')
      setPicked({})
      onCreated(shift)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  if (stations.length !== 2) {
    return <p className="error">Model shift membutuhkan tepat 2 meja (ATC_STATIONS berisi {stations.length}).</p>
  }

  return (
    <form className="form" onSubmit={submit}>
      <label>
        Label shift
        <input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={48} required placeholder="mis. Shift 1 - 20 Nov" />
      </label>
      <div className="grid-2">
        {stations.map((st) => (
          <label key={st.name}>
            {st.label} — sesi 1
            <select value={picked[st.name] ?? ''} onChange={(e) => setPicked({ ...picked, [st.name]: e.target.value })} required>
              <option value="">— pilih subjek —</option>
              {subjects.map((s) => (
                <option key={s.subject_id} value={s.subject_id}>
                  {subjectLabel(s)}
                </option>
              ))}
            </select>
            <span className="muted small">
              Setelah Ganti sesi: <span className="mono">{second[st.name] || '—'}</span>
            </span>
          </label>
        ))}
      </div>
      <p className="muted small">
        Sesi berganti hanya saat Anda menekan <strong>Ganti sesi</strong> di Monitor (kedua operator bertukar meja); jumlah
        sesi tidak dibatasi. Shift berhenti otomatis {uiConfig.shift_max_hours} jam setelah rekaman mulai bila tidak
        dihentikan.
      </p>
      {uiConfig.test_mode && (
        <div className="grid-2">
          <label>
            Durasi sesi acuan (menit, tanda di Monitor) — MODE UJI
            <input type="number" min={1} max={240} value={duration} onChange={(e) => setDuration(e.target.value)} />
          </label>
          <label>
            Batas shift (menit) — MODE UJI; selain bawaan shift diberi label MODE UJI
            <input type="number" min={1} max={1440} value={maxDuration} onChange={(e) => setMaxDuration(e.target.value)} />
          </label>
        </div>
      )}
      <label>
        Catatan (opsional)
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
      </label>
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={busy || subjects.length < 2}>
        {busy ? 'Membuat…' : 'Buat shift'}
      </button>
      {subjects.length < 2 && (
        <p className="muted small">
          Butuh minimal 2 subjek. Buat dulu di halaman <Link to="/admin/subjek">Subjek</Link>.
        </p>
      )}
    </form>
  )
}

const FILTERS: (ShiftStatus | '')[] = ['', 'prepared', 'recording', 'finalized', 'cancelled', 'error']

export default function ShiftsPage() {
  const { uiConfig } = useAdmin()
  const navigate = useNavigate()
  const [shifts, setShifts] = useState<Shift[] | null>(null)
  const [stations, setStations] = useState<Station[]>([])
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [filter, setFilter] = useState<ShiftStatus | ''>('')
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const query = filter ? `?status=${filter}` : ''
      const [sh, st, su] = await Promise.all([
        apiGet<Shift[]>(`/api/admin/shifts${query}`),
        apiGet<Station[]>('/api/admin/stations'),
        apiGet<Subject[]>('/api/admin/subjects'),
      ])
      setShifts(sh)
      setStations(st)
      setSubjects(su)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [filter])

  useEffect(() => {
    load()
  }, [load])

  return (
    <>
      <section className="card">
        <h2>Buat shift</h2>
        <p className="muted small">
          Pilih operator untuk meja 1 dan meja 2 di sesi 1. Sesi berikutnya dimulai saat Anda menekan Ganti sesi di Monitor:
          kedua operator bertukar meja. Jumlah sesi tidak dibatasi.
        </p>
        <CreateShiftForm stations={stations} subjects={subjects} onCreated={(s) => navigate(`/admin/shift/${s.shift_id}`)} />
      </section>

      <section className="card">
        <div className="row">
          <h2>Daftar shift</h2>
          <span className="spacer" />
          <select value={filter} onChange={(e) => setFilter(e.target.value as ShiftStatus | '')}>
            {FILTERS.map((f) => (
              <option key={f} value={f}>
                {f ? SHIFT_STATUS_LABEL[f] : 'Semua status'}
              </option>
            ))}
          </select>
        </div>
        {error && <p className="error">{error}</p>}
        {!shifts && !error && <p className="muted">Memuat…</p>}
        {shifts && shifts.length === 0 && <p className="muted">Belum ada shift.</p>}
        {shifts && shifts.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Shift</th>
                <th>Status</th>
                <th>Penugasan</th>
                <th>Dibuat ({uiConfig.display_tz})</th>
              </tr>
            </thead>
            <tbody>
              {shifts.map((s) => (
                <tr key={s.shift_id}>
                  <td>
                    <Link to={`/admin/shift/${s.shift_id}`}>{s.label}</Link>
                    <div className="mono small muted">{s.shift_id}</div>
                  </td>
                  <td>
                    <span className={`status status-${s.status}`}>{SHIFT_STATUS_LABEL[s.status] ?? s.status}</span>
                    {s.test_mode && <span className="tag">MODE UJI</span>}
                  </td>
                  <td>
                    <SessionPlan shift={s} />
                  </td>
                  <td>{formatDateTime(s.created_at, uiConfig.display_tz)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}
