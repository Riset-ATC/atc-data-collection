import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Card, cx, Notice, PageHeader, StatusText, tableClass } from '../../components/ui'
import { apiGet, type ParticipantPanel, type PvtPhaseStatus, type Shift, type ShiftEvent, type ShiftQuestionnaire, type Subject, type SubjectPvt, type TabletRow } from '../../lib/api'
import { eventLabel, isAlert } from '../../lib/events'
import { formatDateTime } from '../../lib/format'
import { assessmentName } from '../../lib/questionnaire'
import { formatClock, useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

const TABLET_POLL_MS = 5000
const PVT_POLL_MS = 15_000
const EVENT_POLL_MS = 2000
const MAX_EVENTS = 200
const DAY_MS = 24 * 3600_000

function mmss(fromIso: string | null, now: number): string {
  if (!fromIso) return '—'
  const s = Math.max(0, Math.floor((now - new Date(fromIso).getTime()) / 1000))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

/** Lama offline: mm:ss di bawah 1 jam (seperti Figma), lalu "3 jam 12 mnt" / "2 hari" agar tetap terbaca. */
function offlineFor(fromIso: string, now: number): string {
  const s = Math.max(0, Math.floor((now - new Date(fromIso).getTime()) / 1000))
  if (s < 3600) return mmss(fromIso, now)
  if (s < 86_400) return `${Math.floor(s / 3600)} jam ${Math.floor((s % 3600) / 60)} mnt`
  return `${Math.floor(s / 86_400)} hari`
}

function personName(p: { subject_id: string; subject_note: string | null }): string {
  return p.subject_note || p.subject_id
}

// ---- Kartu per meja: tablet, kuesioner, PVT shift ini ---------------------------------

type Ink = 'ink' | 'ok' | 'warn' | 'bad' | 'muted' | 'action'
const INK: Record<Ink, string> = { ink: 'text-ink', ok: 'text-ok', warn: 'text-warn', bad: 'text-bad', muted: 'text-muted', action: 'text-action' }

function TabletState({ row, now }: { row: TabletRow; now: number }) {
  if (!row.has_link) return <StatusText tone="neutral">{row.link_expired ? 'Tautan kedaluwarsa' : 'Belum ada tautan'}</StatusText>
  if (row.online) return <StatusText tone="ok">Tablet terhubung</StatusText>
  return <StatusText tone="bad">Tablet offline{row.last_seen_at ? ` ${offlineFor(row.last_seen_at, now)}` : ''}</StatusText>
}

function nextName(p: ParticipantPanel): string {
  const periodic = p.recent.filter((a) => a.kind === 'PERIODIC').map((a) => a.slot_index)
  return `Berkala #${periodic.length ? Math.max(...periodic) + 1 : 1}`
}

/** Isi blok Kuesioner: status (kata + warna), angka utama, dan nama kuesioner. */
function questionnaireState(p: ParticipantPanel | null, now: number, tz: string): { status: string; ink: Ink; value: string; detail: string } {
  if (!p) return { status: 'Tidak ada sesi', ink: 'muted', value: '—', detail: '' }
  const cur = p.current
  if (cur?.status === 'DUE') return { status: 'Terlambat', ink: 'bad', value: mmss(cur.scheduled_at_utc, now), detail: assessmentName(cur) }
  if (cur?.status === 'DEFERRED') return { status: 'Ditunda', ink: 'warn', value: mmss(cur.deferred_at_utc, now), detail: assessmentName(cur) }
  if (cur?.status === 'IN_PROGRESS') return { status: 'Sedang diisi', ink: 'action', value: '…', detail: assessmentName(cur) }
  if (p.schedule_state === 'WAITING_SESSION') return { status: 'Menunggu sesi', ink: 'muted', value: '—', detail: 'Baseline' }
  if (p.schedule_state === 'CLOSED') return { status: 'Sesi selesai', ink: 'muted', value: '—', detail: '' }
  return {
    status: 'Tersimpan',
    ink: 'ok',
    value: p.next_due_at_utc ? formatClock(new Date(p.next_due_at_utc).getTime(), tz) : '—',
    detail: p.next_due_at_utc ? `Berikutnya: ${nextName(p)}` : '',
  }
}

const PVT_STATE: Record<string, { text: string; ink: Ink }> = {
  DITERIMA: { text: 'Selesai', ink: 'ok' },
  'BELUM ADA DATA': { text: 'Belum', ink: 'muted' },
  ABORTED: { text: 'Dibatalkan', ink: 'warn' },
  INTERRUPTED: { text: 'Terputus', ink: 'warn' },
  FAILED: { text: 'Gagal', ink: 'bad' },
}
function pvtState(ph: PvtPhaseStatus | undefined) {
  if (!ph) return { text: '—', ink: 'muted' as Ink }
  return PVT_STATE[ph.state] ?? { text: ph.state.toLowerCase(), ink: 'warn' as Ink }
}
function PvtText({ ph }: { ph: PvtPhaseStatus | undefined }) {
  const v = pvtState(ph)
  return (
    <span className={cx('font-semibold', INK[v.ink])}>
      {v.text}
      {ph?.state === 'DITERIMA' && ph.median_rt_ms != null && <span className="tabular font-normal text-muted"> · {Math.round(ph.median_rt_ms)} ms</span>}
    </span>
  )
}

function Tile({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={cx('flex flex-col gap-1 rounded-[10px] bg-sunken px-4 py-3', className)}>
      <span className="text-[13px] text-muted">{label}</span>
      {children}
    </div>
  )
}

function DeskCard({ row, pvt, now, tz }: { row: TabletRow; pvt: SubjectPvt | undefined; now: number; tz: string }) {
  const p = row.questionnaire
  const q = questionnaireState(p, now, tz)
  return (
    <Card
      title={<span className="font-display text-xl">{row.label}</span>}
      actions={<TabletState row={row} now={now} />}
    >
      <p className="mb-4 truncate text-[15px]">
        {p ? (
          <>
            <span className="font-semibold">{personName(p)}</span>
            <span className="text-muted"> · Sesi {p.seq}</span>
          </>
        ) : (
          <span className="text-muted">Tidak ada sesi aktif</span>
        )}
      </p>
      <div className="grid grid-cols-2 gap-3">
        <Tile label="Kuesioner" className="row-span-2 justify-between">
          <span className={cx('text-[15px] font-semibold', INK[q.ink])}>{q.status}</span>
          <span className={cx('tabular font-display text-[34px] font-semibold leading-none', q.ink === 'bad' ? 'text-bad' : 'text-ink')}>{q.value}</span>
          <span className="text-[13px] text-muted">{q.detail || ' '}</span>
        </Tile>
        <Tile label="PVT awal">
          <PvtText ph={pvt?.PRE} />
        </Tile>
        <Tile label="PVT akhir">
          <PvtText ph={pvt?.POST} />
        </Tile>
      </div>
    </Card>
  )
}

function usePvt24h() {
  const [rows, setRows] = useState<{ shift: Shift; data: ShiftQuestionnaire }[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    try {
      const shifts = await apiGet<Shift[]>('/api/admin/shifts')
      const cutoff = Date.now() - DAY_MS
      const recent = shifts.filter((s) => {
        if (s.status === 'prepared' || s.status === 'recording' || s.status === 'stopping') return true
        const last = s.finalized_at ?? s.stop_requested_at ?? s.created_at
        return s.status !== 'cancelled' && new Date(last).getTime() >= cutoff
      })
      const data = await Promise.all(recent.map((s) => apiGet<ShiftQuestionnaire>(`/api/admin/shifts/${s.shift_id}/questionnaire`)))
      setRows(recent.map((shift, i) => ({ shift, data: data[i] })))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])
  useEffect(() => {
    load()
    const t = setInterval(load, PVT_POLL_MS)
    return () => clearInterval(t)
  }, [load])
  return { rows, error }
}

// ---- Event log -----------------------------------------------------------------------

function useEvents() {
  const [events, setEvents] = useState<ShiftEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const lastId = useRef<number | null>(null)
  useEffect(() => {
    let cancelled = false
    let inFlight = false
    async function poll() {
      // Saat server lambat, polling berikutnya bisa berangkat sebelum yang lama kembali dengan after_id yang sama:
      // satu permintaan sekaligus, dan event digabung berdasarkan id agar tidak tampil dobel.
      if (inFlight) return
      inFlight = true
      try {
        const query = lastId.current == null ? `?limit=${MAX_EVENTS}` : `?after_id=${lastId.current}`
        const fresh = await apiGet<ShiftEvent[]>(`/api/admin/events${query}`)
        if (cancelled) return
        if (fresh.length > 0) {
          lastId.current = Math.max(lastId.current ?? 0, fresh[fresh.length - 1].id)
          setEvents((prev) => {
            const seen = new Set(prev.map((e) => e.id))
            return [...fresh.filter((e) => !seen.has(e.id)).reverse(), ...prev].slice(0, MAX_EVENTS)
          })
        }
        setError(null)
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      } finally {
        inFlight = false
      }
    }
    poll()
    const t = setInterval(poll, EVENT_POLL_MS)
    return () => {
      cancelled = true
      clearInterval(t)
    }
  }, [])
  return { events, error }
}

// Aktivitas (Figma redesign 4/12): status tablet, kuesioner per meja, PVT 24 jam terakhir, dan event log.
export default function ActivityPage() {
  const { uiConfig } = useAdmin()
  const tz = uiConfig.display_tz
  const { serverNow } = useServerClock()
  const [tablets, setTablets] = useState<TabletRow[] | null>(null)
  const [tabletError, setTabletError] = useState<string | null>(null)
  const [subjects, setSubjects] = useState<Subject[]>([])
  const pvt = usePvt24h()
  const { events, error: eventError } = useEvents()

  useEffect(() => {
    const load = () =>
      apiGet<TabletRow[]>('/api/admin/tablets')
        .then((t) => {
          setTablets(t)
          setTabletError(null)
        })
        .catch((err) => setTabletError(err instanceof Error ? err.message : String(err)))
    load()
    apiGet<Subject[]>('/api/admin/subjects').then(setSubjects).catch(() => {})
    const t = setInterval(load, TABLET_POLL_MS)
    return () => clearInterval(t)
  }, [])

  const subjectName = useMemo(() => {
    const map = new Map(subjects.map((s) => [s.subject_id, s.note]))
    return (id: string) => (map.get(id) ? `${map.get(id)} (${id})` : id)
  }, [subjects])

  // PVT shift yang sedang berjalan (atau shift terbaru) untuk kartu meja.
  const currentPvt = (subjectId: string | undefined, shiftId: string | undefined) => {
    if (!subjectId || !pvt.rows) return undefined
    const hit = pvt.rows.find((r) => r.shift.shift_id === shiftId) ?? pvt.rows[0]
    return hit?.data.pvt.find((x) => x.subject_id === subjectId)
  }
  const history = (pvt.rows ?? []).flatMap(({ shift, data }) => data.pvt.map((s) => ({ shift, s })))

  return (
    <>
      <PageHeader title="Aktivitas" sub="Monitoring kuisioner dan PVT" />
      {tabletError && (
        <div className="mb-4">
          <Notice tone="bad">{tabletError}</Notice>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        {tablets?.map((r) => (
          <DeskCard
            key={r.station}
            row={r}
            pvt={currentPvt(r.occupant?.subject_id ?? r.questionnaire?.subject_id, r.occupant?.shift_id)}
            now={serverNow}
            tz={tz}
          />
        ))}
        {!tablets && !tabletError && <p className="text-muted">Memuat…</p>}
      </div>

      <Card title="Riwayat PVT" className="mt-6" bodyClassName="px-0 pb-2" actions={<span className="text-[13px] text-muted">24 jam terakhir</span>}>
        {pvt.error && (
          <div className="px-5 pb-3">
            <Notice tone="bad">{pvt.error}</Notice>
          </div>
        )}
        <div className="max-h-[300px] overflow-y-auto">
          <table className={tableClass.table}>
            <thead>
              <tr>
                <th className={cx(tableClass.th, 'pl-5')}>ATC</th>
                <th className={tableClass.th}>Shift</th>
                <th className={tableClass.th}>PVT awal</th>
                <th className={cx(tableClass.th, 'pr-5')}>PVT akhir</th>
              </tr>
            </thead>
            <tbody>
              {pvt.rows && history.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-5 py-6 text-center text-muted">
                    Belum ada data
                  </td>
                </tr>
              )}
              {history.map(({ shift, s }) => (
                <tr key={`${shift.shift_id}-${s.subject_id}`}>
                  <td className={cx(tableClass.td, 'pl-5 font-semibold')} title={s.subject_id}>
                    {personName(s)}
                  </td>
                  <td className={tableClass.td}>{shift.label}</td>
                  <td className={tableClass.td}>
                    <PvtText ph={s.PRE} />
                  </td>
                  <td className={cx(tableClass.td, 'pr-5')}>
                    <PvtText ph={s.POST} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <h2 className="mb-3 mt-8 font-display text-2xl font-semibold">Event Log</h2>
      <Card bodyClassName="p-0">
        {eventError && (
          <div className="p-4">
            <Notice tone="bad">{eventError}</Notice>
          </div>
        )}
        <div className="max-h-[min(560px,60vh)] overflow-y-auto">
          <table className={tableClass.table}>
            <thead>
              <tr>
                <th className={cx(tableClass.th, 'pl-5')}>Timestamp</th>
                <th className={tableClass.th}>Objek</th>
                <th className={tableClass.th}>Event</th>
                <th className={cx(tableClass.th, 'pr-5')}>Subjek</th>
              </tr>
            </thead>
            <tbody>
              {events.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-5 py-8 text-center text-muted">
                    Belum ada aktivitas.
                  </td>
                </tr>
              )}
              {events.map((e) => {
                const subject = typeof e.payload?.subject_id === 'string' ? e.payload.subject_id : null
                return (
                  <tr key={e.id} className={isAlert(e) ? 'bg-bad-soft/60' : undefined}>
                    <td className={cx(tableClass.td, 'tabular whitespace-nowrap pl-5')}>{formatDateTime(e.server_ts, tz)}</td>
                    <td className={tableClass.td}>{e.station ?? '—'}</td>
                    <td className={cx(tableClass.td, isAlert(e) && 'font-semibold text-bad')}>{eventLabel(e)}</td>
                    <td className={cx(tableClass.td, 'pr-5')}>{subject ? subjectName(subject) : <span className="text-muted">—</span>}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  )
}
