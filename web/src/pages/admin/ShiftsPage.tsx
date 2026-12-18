import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { Pencil } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { Button, Card, cx, Field, Input, Notice, PageHeader, Select, ShiftStatusPill, tableClass } from '../../components/ui'
import { apiGet, apiPost, apiPut, errorText, type Shift, type ShiftStatus, type Station, type Subject } from '../../lib/api'
import { formatDateTime, SHIFT_STATUS_LABEL } from '../../lib/format'
import { useAdmin } from './AdminLayout'

function subjectLabel(s: Subject): string {
  return s.note ? `${s.note} (${s.subject_id})` : s.subject_id
}

// Ringkasan "Sesi 1: Meja 1 A, Meja 2 B" dari penugasan.
function SessionPlan({ shift }: { shift: Shift }) {
  const bySeq = new Map<number, typeof shift.assignments>()
  for (const a of shift.assignments) bySeq.set(a.seq, [...(bySeq.get(a.seq) ?? []), a])
  return (
    <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
      {[...bySeq.entries()].map(([seq, items]) => (
        <li key={seq}>
          <span className="text-muted">Sesi {seq}:</span>{' '}
          {items.map((a, i) => (
            <span key={a.station}>
              {i > 0 && ', '}
              {a.station_label} <code>{a.subject_id}</code>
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
        // Durasi lain hanya diterima server di mode uji
        session_duration_min: uiConfig.test_mode ? Number(duration) : undefined,
        max_duration_min: uiConfig.test_mode ? Number(maxDuration) : undefined,
      })
      setLabel('')
      setNote('')
      setPicked({})
      onCreated(shift)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  if (stations.length !== 2) {
    return <Notice tone="bad">Model shift membutuhkan tepat 2 meja (ATC_STATIONS berisi {stations.length}).</Notice>
  }

  return (
    <form className="flex flex-col gap-5" onSubmit={submit}>
      <Field label="Label shift" className="max-w-md">
        <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={48} required placeholder="mis. Shift 1 - 20 Nov" />
      </Field>
      <div className="grid gap-4 md:grid-cols-2">
        {stations.map((st) => (
          <Field
            key={st.name}
            label={`${st.label} · sesi 1`}
            hint={
              <>
                Setelah ganti sesi: <code>{second[st.name] || '—'}</code>
              </>
            }
          >
            <Select value={picked[st.name] ?? ''} onChange={(e) => setPicked({ ...picked, [st.name]: e.target.value })} required>
              <option value="">— pilih partisipan —</option>
              {subjects.map((s) => (
                <option key={s.subject_id} value={s.subject_id}>
                  {subjectLabel(s)}
                </option>
              ))}
            </Select>
          </Field>
        ))}
      </div>
      {uiConfig.test_mode && (
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Durasi sesi acuan (menit)">
            <Input type="number" min={1} max={240} value={duration} onChange={(e) => setDuration(e.target.value)} />
          </Field>
          <Field label="Batas shift (menit)">
            <Input type="number" min={1} max={1440} value={maxDuration} onChange={(e) => setMaxDuration(e.target.value)} />
          </Field>
        </div>
      )}
      <Field label="Catatan (opsional)">
        <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
      </Field>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap items-center gap-4">
        <Button type="submit" variant="primary" disabled={busy || subjects.length < 2}>
          {busy ? 'Membuat…' : 'Buat shift'}
        </Button>
        {subjects.length < 2 && (
          <span className="text-sm text-muted">
            Butuh minimal 2 partisipan.{' '}
            <Link to="/admin/partisipan" className="font-medium text-action underline">
              Buat di Partisipan
            </Link>
          </span>
        )}
      </div>
    </form>
  )
}

function EditShiftDialog({ shift, stations, subjects, onClose, onSaved }: {
  shift: Shift
  stations: Station[]
  subjects: Subject[]
  onClose: () => void
  onSaved: () => Promise<void>
}) {
  const { uiConfig } = useAdmin()
  const [label, setLabel] = useState(shift.label)
  const [note, setNote] = useState(shift.note ?? '')
  const [duration, setDuration] = useState(String(shift.session_duration_min))
  const [maxDuration, setMaxDuration] = useState(String(shift.max_duration_min))
  const [picked, setPicked] = useState<Record<string, string>>(() =>
    Object.fromEntries(shift.assignments.filter((a) => a.seq === 1).map((a) => [a.station, a.subject_id])),
  )
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await apiPut<Shift>(`/api/admin/shifts/${shift.shift_id}`, {
        label,
        note: note.trim() || null,
        assignments: picked,
        session_duration_min: uiConfig.test_mode ? Number(duration) : undefined,
        max_duration_min: uiConfig.test_mode ? Number(maxDuration) : undefined,
      })
      await onSaved()
      onClose()
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog.Root open onOpenChange={(open) => !open && !busy && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-ink/40 animate-fade" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[min(560px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-[var(--radius-card)] border border-line bg-surface p-6 shadow-[0_20px_60px_rgba(48,52,58,0.25)] animate-enter">
          <Dialog.Title className="font-display text-xl font-semibold">Edit shift siap</Dialog.Title>
          <Dialog.Description className="mt-2 text-sm text-muted">
            Perubahan hanya berlaku sebelum shift dimulai.
          </Dialog.Description>
          <form className="mt-5 flex flex-col gap-4" onSubmit={submit}>
            <Field label="Label shift">
              <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={48} required />
            </Field>
            <Field label="Catatan (opsional)">
              <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              {stations.map((station) => (
                <Field key={station.name} label={`${station.label} · sesi 1`}>
                  <Select
                    value={picked[station.name] ?? ''}
                    required
                    onChange={(e) => setPicked({ ...picked, [station.name]: e.target.value })}
                  >
                    <option value="">— pilih partisipan —</option>
                    {subjects.map((subject) => (
                      <option
                        key={subject.subject_id}
                        value={subject.subject_id}
                        disabled={Object.entries(picked).some(
                          ([name, id]) => name !== station.name && id === subject.subject_id,
                        )}
                      >
                        {subjectLabel(subject)}
                      </option>
                    ))}
                  </Select>
                </Field>
              ))}
            </div>
            {uiConfig.test_mode && (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Durasi sesi acuan (menit)">
                  <Input
                    type="number"
                    min={1}
                    max={240}
                    value={duration}
                    onChange={(e) => setDuration(e.target.value)}
                  />
                </Field>
                <Field label="Batas shift (menit)">
                  <Input
                    type="number"
                    min={1}
                    max={1440}
                    value={maxDuration}
                    onChange={(e) => setMaxDuration(e.target.value)}
                  />
                </Field>
              </div>
            )}
            {error && <Notice tone="bad">{error}</Notice>}
            <div className="flex justify-end gap-3 pt-1">
              <Button onClick={onClose} disabled={busy}>Batal</Button>
              <Button type="submit" variant="primary" disabled={busy}>
                {busy ? 'Menyimpan…' : 'Simpan perubahan'}
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

const FILTERS: (ShiftStatus | '')[] = ['', 'prepared', 'recording', 'finalized', 'cancelled', 'error']

// Atur Shift
export default function ShiftsPage() {
  const { uiConfig } = useAdmin()
  const navigate = useNavigate()
  const [shifts, setShifts] = useState<Shift[] | null>(null)
  const [stations, setStations] = useState<Station[]>([])
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [filter, setFilter] = useState<ShiftStatus | ''>('')
  const [editing, setEditing] = useState<Shift | null>(null)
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
      setError(errorText(err))
    }
  }, [filter])

  useEffect(() => {
    load()
  }, [load])

  return (
    <>
      <PageHeader title="Atur Shift" />
      <div className="flex flex-col gap-6">
        <Card title="Buat shift">
          <CreateShiftForm stations={stations} subjects={subjects} onCreated={(s) => navigate(`/admin/shift/${s.shift_id}`)} />
        </Card>

        <Card
          title="Daftar shift"
          bodyClassName="px-0 pb-2"
          actions={
            <Select aria-label="Saring status shift" className="w-44" value={filter} onChange={(e) => setFilter(e.target.value as ShiftStatus | '')}>
              {FILTERS.map((f) => (
                <option key={f} value={f}>
                  {f ? SHIFT_STATUS_LABEL[f] : 'Semua status'}
                </option>
              ))}
            </Select>
          }
        >
          {error && (
            <div className="px-5 pb-3">
              <Notice tone="bad">{error}</Notice>
            </div>
          )}
          {!shifts && !error && <p className="px-5 text-muted">Memuat…</p>}
          {shifts && shifts.length === 0 && <p className="px-5 pb-3 text-muted">Belum ada shift.</p>}
          {shifts && shifts.length > 0 && (
            <div className="max-h-[min(640px,70vh)] overflow-auto">
              <table className={tableClass.table}>
                <thead>
                  <tr>
                    <th className={cx(tableClass.th, 'pl-5')}>Shift</th>
                    <th className={tableClass.th}>Status</th>
                    <th className={tableClass.th}>Penugasan</th>
                    <th className={tableClass.th}>Dibuat ({uiConfig.display_tz})</th>
                    <th className={cx(tableClass.th, 'pr-5')}>Aksi</th>
                  </tr>
                </thead>
                <tbody>
                  {shifts.map((s) => (
                    <tr key={s.shift_id} className="hover:bg-sunken">
                      <td className={cx(tableClass.td, 'pl-5')}>
                        <Link to={`/admin/shift/${s.shift_id}`} className="font-semibold text-action hover:underline">
                          {s.label}
                        </Link>
                        <div className="text-[12px] text-muted">{s.shift_id}</div>
                      </td>
                      <td className={tableClass.td}>
                        <ShiftStatusPill status={s.status} testMode={s.test_mode} />
                      </td>
                      <td className={tableClass.td}>
                        <SessionPlan shift={s} />
                      </td>
                      <td className={cx(tableClass.td, 'tabular whitespace-nowrap')}>{formatDateTime(s.created_at, uiConfig.display_tz)}</td>
                      <td className={cx(tableClass.td, 'pr-5')}>
                        {s.status === 'prepared' && (
                          <Button size="sm" onClick={() => setEditing(s)} aria-label={`Edit shift ${s.label}`}>
                            <Pencil size={15} strokeWidth={1.75} />
                            Edit
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
      {editing && (
        <EditShiftDialog
          key={editing.shift_id}
          shift={editing}
          stations={stations}
          subjects={subjects}
          onClose={() => setEditing(null)}
          onSaved={load}
        />
      )}
    </>
  )
}
