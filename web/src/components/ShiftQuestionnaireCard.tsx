import { Download } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { apiGet, type PvtPhaseStatus, type ShiftQuestionnaire } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { assessmentName, PVT_STATE_LABEL, SCHEDULE_STATE_LABEL, statusClass, statusLabel, statusTone } from '../lib/questionnaire'
import QuestionnaireSummary from './QuestionnaireSummary'
import { buttonClass, Card, cx, Notice, Pill, StatusText, tableClass } from './ui'

const POLL_MS = 5000

const SUMMARY_LABEL: Record<string, string> = {
  ringkasan_sesi: 'Sesi & meja',
  ringkasan_kss_sp7: 'KSS & SP-7',
  ringkasan_sp7: 'SP-7',
  ringkasan_pvt: 'PVT',
  ringkasan_segmen: 'Segmen video',
}

function PvtCell({ x }: { x: PvtPhaseStatus }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="flex flex-wrap items-center gap-2">
        <Pill tone={statusTone(x.state)} mark={x.state !== 'BELUM ADA DATA'}>
          {PVT_STATE_LABEL[x.state] ?? x.state}
        </Pill>
        {x.attempts > 0 && <span className="text-[13px] text-muted">{x.attempts} percobaan</span>}
      </span>
      {x.state === 'DITERIMA' && (
        <span className="tabular text-[13px]">
          median {x.median_rt_ms ?? '—'} ms · lapse {x.lapses ?? '—'} · skor {x.performance_score ?? '—'}%
        </span>
      )}
      {x.flags && x.flags.length > 0 && <span className="text-[13px] font-medium text-warn">flag: {x.flags.join(', ')}</span>}
    </div>
  )
}

function Th({ children, first }: { children?: React.ReactNode; first?: boolean }) {
  return <th className={cx(tableClass.th, first && 'pl-5')}>{children}</th>
}
function Td({ children, first, className }: { children?: React.ReactNode; first?: boolean; className?: string }) {
  return <td className={cx(tableClass.td, first && 'pl-5', className)}>{children}</td>
}

// Kuesioner SP-7, PVT, dan ekspor satu shift (K3). Satu baris per peserta sesi; PVT per subjek.
export default function ShiftQuestionnaireCard({ shiftId, serverNow, timeZone }: { shiftId: string; serverNow: number; timeZone: string }) {
  const [data, setData] = useState<ShiftQuestionnaire | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setData(await apiGet<ShiftQuestionnaire>(`/api/admin/shifts/${shiftId}/questionnaire`))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [shiftId])

  useEffect(() => {
    load()
    const poll = setInterval(load, POLL_MS)
    return () => clearInterval(poll)
  }, [load])

  const base = `/api/admin/shifts/${shiftId}`
  return (
    <>
      <Card
        title="Kuesioner SP-7"
        bodyClassName="px-0 pb-2"
        actions={
          data && (
            <span className="text-[13px] text-muted">
              periode {data.protocol.period_ms / 60000} mnt · pengingat {data.protocol.reminder_interval_ms / 60000} mnt · grace{' '}
              {data.protocol.close_grace_ms / 60000} mnt
            </span>
          )
        }
      >
        {error && (
          <div className="px-5 pb-3">
            <Notice tone="bad">{error}</Notice>
          </div>
        )}
        {data && (
          <div className="overflow-x-auto">
            <table className={tableClass.table}>
              <thead>
                <tr>
                  <Th first>Sesi</Th>
                  <Th>Meja</Th>
                  <Th>Subjek</Th>
                  <Th>Jadwal</Th>
                  <Th>Form & rekap</Th>
                  <Th>Tablet</Th>
                  <Th>Riwayat</Th>
                </tr>
              </thead>
              <tbody>
                {data.participants.map((p) => (
                  <tr key={p.session_participant_id}>
                    <Td first className="tabular">
                      {p.seq}
                    </Td>
                    <Td>{p.station_label}</Td>
                    <Td>
                      <code>{p.subject_id}</code>
                      {p.subject_note && <div className="text-[13px] text-muted">{p.subject_note}</div>}
                    </Td>
                    <Td>{SCHEDULE_STATE_LABEL[p.schedule_state]}</Td>
                    <Td>{p.session_status === 'DRAFT' ? <span className="text-muted">—</span> : <QuestionnaireSummary p={p} serverNow={serverNow} timeZone={timeZone} />}</Td>
                    <Td>
                      {p.online ? (
                        <StatusText tone="ok">online</StatusText>
                      ) : (
                        <span className="text-muted">{p.last_seen_at_utc ? `terakhir ${formatDateTime(p.last_seen_at_utc, timeZone)}` : '—'}</span>
                      )}
                    </Td>
                    <Td>
                      {p.recent.length === 0 ? (
                        <span className="text-muted">—</span>
                      ) : (
                        <details>
                          <summary className="cursor-pointer text-sm font-medium text-action">{p.recent.length} form terakhir</summary>
                          <ul className="mt-2 flex list-none flex-col gap-1 p-0 text-[13px]">
                            {p.recent.map((a) => (
                              <li key={a.assessment_id}>
                                {assessmentName(a)} <span className={cx('font-semibold', statusClass(a.status))}>{statusLabel(a.status)}</span>
                                {a.status_reason && <span className="text-muted"> ({a.status_reason})</span>}
                                {a.kss_score != null && ` · KSS ${a.kss_score}`}
                                {a.sp7_score != null && ` · SP-7 ${a.sp7_score}`}
                                {a.submitted_at_utc && <span className="text-muted"> · {formatDateTime(a.submitted_at_utc, timeZone)}</span>}
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="PVT" bodyClassName="px-0 pb-2" actions={<span className="text-[13px] text-muted">Awal sebelum shift · akhir setelah shift selesai</span>}>
        {data && (
          <div className="overflow-x-auto">
            <table className={tableClass.table}>
              <thead>
                <tr>
                  <Th first>Subjek</Th>
                  <Th>PVT awal</Th>
                  <Th>PVT akhir</Th>
                </tr>
              </thead>
              <tbody>
                {data.pvt.map((s) => (
                  <tr key={s.subject_id}>
                    <Td first>
                      <code>{s.subject_id}</code>
                      {s.subject_note && <div className="text-[13px] text-muted">{s.subject_note}</div>}
                    </Td>
                    <Td>
                      <PvtCell x={s.PRE} />
                    </Td>
                    <Td>
                      <PvtCell x={s.POST} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Ekspor">
        <div className="grid gap-6 md:grid-cols-2">
          <section>
            <h3 className="text-[15px] font-semibold">Ringkasan</h3>
            <p className="mb-3 text-sm text-muted">Mudah dibaca di Excel, waktu {timeZone}.</p>
            <div className="flex flex-wrap gap-2">
              {(data?.summary_tables ?? []).map((t) => (
                <a key={t} className={buttonClass('secondary', 'sm')} href={`${base}/summary/${t}.csv`}>
                  <Download size={15} strokeWidth={1.75} />
                  {SUMMARY_LABEL[t] ?? t}
                </a>
              ))}
            </div>
          </section>
          <section>
            <h3 className="text-[15px] font-semibold">Ekspor lengkap</h3>
            <p className="mb-3 text-sm text-muted">Semua kolom dan event mentah untuk analisis; waktu *_utc = UTC.</p>
            <div className="flex flex-wrap gap-2">
              <a className={buttonClass('secondary', 'sm')} href={`${base}/export.json`}>
                <Download size={15} strokeWidth={1.75} />
                JSON lengkap
              </a>
              {(data?.csv_tables ?? []).map((t) => (
                <a key={t} className={buttonClass('secondary', 'sm')} href={`${base}/export/${t}.csv`}>
                  <Download size={15} strokeWidth={1.75} />
                  CSV {t}
                </a>
              ))}
            </div>
          </section>
        </div>
      </Card>
    </>
  )
}
