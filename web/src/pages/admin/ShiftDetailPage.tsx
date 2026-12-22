import { ArrowLeft, Download } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import DriveUploadCard from '../../components/DriveUploadCard'
import ShiftControls from '../../components/ShiftControls'
import ShiftQuestionnaireCard from '../../components/ShiftQuestionnaireCard'
import { buttonClass, Card, cx, Notice, PageHeader, Pill, ShiftStatusPill, tableClass } from '../../components/ui'
import { apiGet, errorText, type Segment, type Shift, type ShiftEvent } from '../../lib/api'
import { eventLabel, isAlert } from '../../lib/events'
import { formatBytes, formatDateTime } from '../../lib/format'
import { useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

const LIVE_STATUSES = new Set(['recording', 'stopping'])
const STOP_REASON_LABEL: Record<string, string> = { manual: 'manual', auto_duration: 'otomatis', error: 'error' }

function Th({ children, first }: { children?: React.ReactNode; first?: boolean }) {
  return <th className={cx(tableClass.th, first && 'pl-5')}>{children}</th>
}
function Td({ children, first, className }: { children?: React.ReactNode; first?: boolean; className?: string }) {
  return <td className={cx(tableClass.td, first && 'pl-5', className)}>{children}</td>
}

// Detail shift: kontrol, info, segmen, penugasan, kuesioner/PVT/ekspor, dan event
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
      setError(errorText(err))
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

  const info: [string, React.ReactNode][] = shift
    ? [
        ['ID shift', <code>{shift.shift_id}</code>],
        [
          'Sesi',
          shift.swap_at
            ? `Model lama: 2 sesi × ${shift.session_duration_min} menit, ganti otomatis di menit ${shift.session_duration_min}.`
            : shift.current_seq != null
              ? `Sesi ${shift.current_seq} berjalan`
              : `${shift.sessions_per_shift} sesi`,
        ],
        ...(shift.note ? ([['Catatan', shift.note]] as [string, React.ReactNode][]) : []),
        ['Dibuat', formatDateTime(shift.created_at, tz)],
        ['Segmen pertama', formatDateTime(shift.first_segment_at, tz)],
        ...(shift.swap_at ? ([['Sesi 1 berakhir', formatDateTime(shift.swap_at, tz)]] as [string, React.ReactNode][]) : []),
        ['Berhenti otomatis', formatDateTime(shift.auto_stop_at, tz)],
        [
          'Berhenti',
          <>
            {formatDateTime(shift.stop_requested_at, tz)}
            {shift.stop_reason && <span className="text-muted"> ({STOP_REASON_LABEL[shift.stop_reason] ?? shift.stop_reason})</span>}
          </>,
        ],
        ['Folder rekaman', shift.recording_dir ? <code>{shift.recording_dir}</code> : '—'],
      ]
    : []

  return (
    <>
      <Link to="/admin/shift" className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-action hover:underline">
        <ArrowLeft size={16} strokeWidth={1.75} />
        Daftar shift
      </Link>
      {error && (
        <div className="mb-4">
          <Notice tone="bad">{error}</Notice>
        </div>
      )}
      {!shift && !error && <p className="text-muted">Memuat…</p>}
      {shift && (
        <>
          <PageHeader
            title={shift.label}
            sub={<ShiftStatusPill status={shift.status} testMode={shift.test_mode} />}
            actions={
              <div className="flex flex-wrap gap-2">
                <a className={buttonClass('secondary', 'sm')} href={`/api/admin/shifts/${shift.shift_id}/export.xlsx`}>
                  <Download size={15} strokeWidth={1.75} />
                  Ekspor Excel
                </a>
                <a className={buttonClass('secondary', 'sm')} href={`/api/admin/shifts/${shift.shift_id}/manifest`}>
                  <Download size={15} strokeWidth={1.75} />
                  Manifest JSON
                </a>
                {(() => {
                  // Semua video + manifest + Excel dalam satu ZIP (21/12). Ukuran dari daftar segmen.
                  const busy = shift.status === 'recording' || shift.status === 'stopping'
                  const bytes = segments.reduce((sum, s) => sum + (s.size_bytes ?? 0), 0)
                  const reason = busy
                    ? 'Shift masih merekam: unduh setelah shift selesai'
                    : segments.length === 0
                      ? 'Shift ini belum punya file rekaman'
                      : null
                  const text = `Unduh rekaman (ZIP${bytes > 0 ? `, ±${formatBytes(bytes)}` : ''})`
                  return reason ? (
                    <span className={cx(buttonClass('secondary', 'sm'), 'cursor-not-allowed opacity-50')} title={reason} aria-disabled="true">
                      <Download size={15} strokeWidth={1.75} />
                      {text}
                    </span>
                  ) : (
                    <a
                      className={buttonClass('secondary', 'sm')}
                      href={`/api/admin/shifts/${shift.shift_id}/recordings.zip`}
                      title={`${segments.length} file video, manifest, dan Excel. Unduhan besar lewat WiFi bisa lama; untuk ukuran sangat besar salin langsung dari server (scp).`}
                    >
                      <Download size={15} strokeWidth={1.75} />
                      {text}
                    </a>
                  )
                })()}
              </div>
            }
          />
          <div className="flex flex-col gap-6">
            {shift.status !== 'finalized' && shift.status !== 'cancelled' && <ShiftControls shift={shift} serverNow={serverNow} onChanged={load} />}

            <Card title="Info shift">
              <dl className="grid grid-cols-[minmax(140px,200px)_1fr] gap-x-6 gap-y-2.5 text-[15px]">
                {info.map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-muted">{k}</dt>
                    <dd className="tabular m-0 min-w-0 break-words">{v}</dd>
                  </div>
                ))}
              </dl>
            </Card>

            <Card title="Penugasan meja" bodyClassName="px-0 pb-2">
              <div className="overflow-x-auto">
                <table className={tableClass.table}>
                  <thead>
                    <tr>
                      <Th first>Sesi</Th>
                      <Th>Meja</Th>
                      <Th>Subjek</Th>
                      <Th>Mulai</Th>
                      <Th>Selesai</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {shift.assignments.map((a) => (
                      <tr key={`${a.seq}-${a.station}`}>
                        <Td first className="tabular">
                          {a.seq}
                        </Td>
                        <Td>{a.station_label}</Td>
                        <Td>
                          <code>{a.subject_id}</code>
                          {a.subject_note && <span className="text-muted"> · {a.subject_note}</span>}
                        </Td>
                        <Td className="tabular">{formatDateTime(a.starts_at, tz)}</Td>
                        <Td className="tabular">{formatDateTime(a.ends_at, tz)}</Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>

            <DriveUploadCard
              shiftId={shift.shift_id}
              recording={shift.status === 'recording' || shift.status === 'stopping'}
              hasFiles={segments.length > 0}
              tz={tz}
            />

            <Card title="Segmen rekaman" bodyClassName="px-0 pb-2" actions={<span className="text-[13px] text-muted">{segments.length} file</span>}>
              {segments.length === 0 ? (
                <p className="px-5 pb-3 text-muted">Belum ada segmen.</p>
              ) : (
                <div className="max-h-[420px] overflow-auto">
                  <table className={tableClass.table}>
                    <thead>
                      <tr>
                        <Th first>Meja</Th>
                        <Th>File</Th>
                        <Th>Mulai</Th>
                        <Th>Durasi</Th>
                        <Th>Ukuran</Th>
                        <Th>Status</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {segments.map((seg) => (
                        <tr key={seg.file_path}>
                          <Td first>{seg.station}</Td>
                          <Td className="break-all text-[13px]">
                            <code>{seg.file_path}</code>
                          </Td>
                          <Td className="tabular whitespace-nowrap">{formatDateTime(seg.file_start_at ?? seg.created_at, tz)}</Td>
                          <Td className="tabular whitespace-nowrap">{seg.duration_s != null ? `${seg.duration_s.toFixed(1)} dtk` : '—'}</Td>
                          <Td className="tabular whitespace-nowrap">{formatBytes(seg.size_bytes)}</Td>
                          <Td>{seg.status === 'complete' ? <Pill tone="ok">Selesai</Pill> : <Pill tone="info">Ditulis…</Pill>}</Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <ShiftQuestionnaireCard shiftId={shift.shift_id} serverNow={serverNow} timeZone={tz} />

            <Card title="Timeline event" bodyClassName="px-0 pb-2" actions={<span className="text-[13px] text-muted">{events.length} event</span>}>
              {events.length === 0 ? (
                <p className="px-5 pb-3 text-muted">Belum ada event.</p>
              ) : (
                <div className="max-h-[480px] overflow-auto">
                  <table className={tableClass.table}>
                    <thead>
                      <tr>
                        <Th first>Waktu server</Th>
                        <Th>Event</Th>
                        <Th>Kode</Th>
                        <Th>Sumber</Th>
                        <Th>Meja</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {events.map((e) => {
                        const alert = isAlert(e)
                        return (
                          <tr key={e.id} className={alert ? 'bg-bad-soft/50' : undefined}>
                            <Td first className="tabular whitespace-nowrap">
                              {formatDateTime(e.server_ts, tz)}
                            </Td>
                            <Td className={alert ? 'font-semibold text-bad' : undefined}>{eventLabel(e)}</Td>
                            <Td className="text-[12px] text-muted">{e.type}</Td>
                            <Td>{e.source}</Td>
                            <Td>{e.station ?? '—'}</Td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        </>
      )}
    </>
  )
}
