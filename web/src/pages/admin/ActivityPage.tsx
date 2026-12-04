import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Card, cx, Notice, PageHeader, Pill, StatusText, tableClass, type Tone } from '../../components/ui'
import { apiGet, type ParticipantPanel, type Shift, type ShiftEvent, type ShiftQuestionnaire, type Subject, type TabletRow } from '../../lib/api'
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

// ---- Status tablet per meja (chip kanan atas) ---------------------------------------

function TabletChip({ row, now }: { row: TabletRow; now: number }) {
  let body
  if (!row.has_link) body = <StatusText tone="neutral">{row.link_expired ? 'Tautan kedaluwarsa' : 'Belum ada tautan'}</StatusText>
  else if (row.online) body = <StatusText tone="ok">Terhubung</StatusText>
  else body = <StatusText tone="bad">Offline{row.last_seen_at ? ` (${offlineFor(row.last_seen_at, now)})` : ''}</StatusText>
  return (
    <div className="rounded-[10px] border border-line bg-surface px-4 py-2.5">
      <p className="text-sm font-semibold">Tablet {row.label}</p>
      <div className="text-[15px]">{body}</div>
    </div>
  )
}

// ---- Kartu kuesioner satu meja --------------------------------------------------------

function nextName(p: ParticipantPanel): string {
  const periodic = p.recent.filter((a) => a.kind === 'PERIODIC').map((a) => a.slot_index)
  return `Berkala #${periodic.length ? Math.max(...periodic) + 1 : 1}`
}

function QuestionnaireCard({ row, now, tz }: { row: TabletRow; now: number; tz: string }) {
  const p = row.questionnaire
  if (!p) {
    return (
      <div className="flex min-h-[168px] flex-col rounded-[10px] border border-line bg-sunken p-4">
        <p className="font-semibold">{row.label}</p>
        <p className="m-auto text-center text-sm text-muted">Tidak ada sesi aktif</p>
      </div>
    )
  }
  const cur = p.current
  let pill: { tone: Tone; text: string }
  let title: string
  let main
  if (cur && cur.status === 'DUE') {
    pill = { tone: 'warn', text: 'Terlambat' }
    title = assessmentName(cur)
    main = (
      <>
        <span className="tabular font-display text-[28px] font-semibold text-bad">{mmss(cur.scheduled_at_utc, now)}</span>
        <span className="text-[13px] text-muted">Waktu keterlambatan{cur.reminder_count ? ` · ${cur.reminder_count} pengingat` : ''}</span>
      </>
    )
  } else if (cur && cur.status === 'DEFERRED') {
    pill = { tone: 'warn', text: 'Ditunda' }
    title = assessmentName(cur)
    main = (
      <>
        <span className="tabular font-display text-[28px] font-semibold text-warn">{mmss(cur.deferred_at_utc, now)}</span>
        <span className="text-[13px] text-muted">Sejak ditunda{cur.deferred_reason ? ` · ${cur.deferred_reason}` : ''}</span>
      </>
    )
  } else if (cur && cur.status === 'IN_PROGRESS') {
    pill = { tone: 'info', text: 'Sedang diisi' }
    title = assessmentName(cur)
    main = <span className="font-display text-xl font-semibold text-action">Sedang diisi</span>
  } else if (p.schedule_state === 'WAITING_SESSION') {
    pill = { tone: 'neutral', text: 'Menunggu sesi' }
    title = 'Baseline'
    main = <span className="text-sm text-muted">Kuesioner awal muncul saat sesi dimulai</span>
  } else if (p.schedule_state === 'CLOSED') {
    pill = { tone: 'neutral', text: 'Sesi selesai' }
    title = `Sesi ${p.seq}`
    main = <span className="text-sm text-muted">Tidak ada kuesioner lagi</span>
  } else {
    const last = p.recent.find((a) => a.status === 'SUBMITTED')
    pill = { tone: 'ok', text: 'Selesai' }
    title = last ? assessmentName(last) : 'Baseline'
    main = (
      <>
        <span className="font-display text-xl font-semibold text-ok">Tersimpan</span>
        {p.next_due_at_utc && (
          <span className="text-[13px] text-muted">
            Berikutnya: {nextName(p)} · {formatClock(new Date(p.next_due_at_utc).getTime(), tz)}
          </span>
        )}
      </>
    )
  }
  return (
    <div className="flex min-h-[168px] flex-col rounded-[10px] border border-line bg-surface p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate font-semibold">{personName(p)}</p>
          <p className="text-[13px] text-muted">
            {row.label} · Sesi {p.seq}
          </p>
        </div>
        <Pill tone={pill.tone}>{pill.text}</Pill>
      </div>
      <div className="mt-3 flex flex-1 flex-col items-center justify-center gap-0.5 text-center">
        <span className="text-[15px] font-semibold">{title}</span>
        {main}
      </div>
    </div>
  )
}

// ---- Kartu PVT (shift 24 jam terakhir) ------------------------------------------------

const PVT_PILL: Record<string, { tone: Tone; text: string }> = {
  DITERIMA: { tone: 'ok', text: 'Selesai' },
  'BELUM ADA DATA': { tone: 'neutral', text: 'Belum' },
  ABORTED: { tone: 'warn', text: 'Dibatalkan' },
  INTERRUPTED: { tone: 'warn', text: 'Terputus' },
  FAILED: { tone: 'bad', text: 'Gagal' },
}

function pvtPill(state: string) {
  const v = PVT_PILL[state] ?? { tone: 'warn' as Tone, text: state.toLowerCase() }
  return <Pill tone={v.tone}>{v.text}</Pill>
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

  const pvtCards = (pvt.rows ?? []).flatMap(({ shift, data }) => data.pvt.map((s) => ({ shift, s })))

  return (
    <>
      <PageHeader
        title="Aktivitas"
        sub="Monitoring kuisioner dan PVT"
        actions={tablets?.map((r) => <TabletChip key={r.station} row={r} now={serverNow} />)}
      />
      {tabletError && (
        <div className="mb-4">
          <Notice tone="bad">Status tablet tidak dapat dimuat: {tabletError}</Notice>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Kuisioner">
          <div className="grid gap-3 sm:grid-cols-2">
            {tablets?.map((r) => <QuestionnaireCard key={r.station} row={r} now={serverNow} tz={tz} />)}
            {!tablets && !tabletError && <p className="text-muted">Memuat…</p>}
          </div>
        </Card>

        <Card title="PVT" actions={<span className="text-[13px] text-muted">24 jam terakhir</span>}>
          {pvt.error && <Notice tone="bad">{pvt.error}</Notice>}
          {pvt.rows && pvtCards.length === 0 && <p className="text-muted">Belum ada shift dalam 24 jam terakhir.</p>}
          {!pvt.rows && !pvt.error && <p className="text-muted">Memuat…</p>}
          {pvtCards.length > 0 && (
            <div className="-mr-2 grid max-h-[340px] gap-3 overflow-y-auto pr-2 sm:grid-cols-2">
              {pvtCards.map(({ shift, s }) => (
                <div key={`${shift.shift_id}-${s.subject_id}`} className="rounded-[10px] border border-line p-4">
                  <p className="truncate font-semibold" title={s.subject_id}>
                    {personName(s)} <span className="font-normal text-muted">· {shift.label}</span>
                  </p>
                  <dl className="mt-2 grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-2 text-[15px]">
                    <dt>PVT Awal</dt>
                    <dd className="m-0">{pvtPill(s.PRE.state)}</dd>
                    <dt>PVT Akhir</dt>
                    <dd className="m-0">{pvtPill(s.POST.state)}</dd>
                  </dl>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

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
