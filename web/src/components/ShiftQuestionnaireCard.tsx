import { useCallback, useEffect, useState } from 'react'
import { apiGet, type PvtPhaseStatus, type ShiftQuestionnaire } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { assessmentName, PVT_STATE_LABEL, SCHEDULE_STATE_LABEL, statusClass, statusLabel } from '../lib/questionnaire'
import QuestionnaireSummary from './QuestionnaireSummary'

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
    <>
      <strong className={statusClass(x.state)}>{PVT_STATE_LABEL[x.state] ?? x.state}</strong>
      {x.attempts > 0 && <span className="muted small"> · {x.attempts} percobaan</span>}
      {x.state === 'DITERIMA' && (
        <div className="small">
          median {x.median_rt_ms ?? '—'} ms · lapse {x.lapses ?? '—'} · skor {x.performance_score ?? '—'}%
        </div>
      )}
      {x.flags && x.flags.length > 0 && <div className="small warn">flag: {x.flags.join(', ')}</div>}
    </>
  )
}

// Kuesioner KSS/SP-7, PVT, dan ekspor satu shift (K3; dari Monitoring dashboard peneliti branch kuesioner).
// Satu baris per peserta sesi (2 sesi × 2 meja); PVT per subjek (PRE sebelum shift, POST sesudahnya).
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
      <section className="card">
        <div className="row">
          <h2>Kuesioner SP-7</h2>
          {data?.test_mode && <span className="pill pill-warn">MODE UJI</span>}
          <span className="spacer" />
          {data && (
            <span className="muted small">
              periode {data.protocol.period_ms / 60000} mnt · pengingat {data.protocol.reminder_interval_ms / 60000} mnt · grace{' '}
              {data.protocol.close_grace_ms / 60000} mnt
            </span>
          )}
        </div>
        {error && <p className="error">{error}</p>}
        {data && (
          <table className="table">
            <thead>
              <tr>
                <th>Sesi</th>
                <th>Meja</th>
                <th>Subjek</th>
                <th>Jadwal</th>
                <th>Form & rekap</th>
                <th>Tablet</th>
                <th>Riwayat</th>
              </tr>
            </thead>
            <tbody>
              {data.participants.map((p) => (
                <tr key={p.session_participant_id}>
                  <td>{p.seq}</td>
                  <td>{p.station_label}</td>
                  <td>
                    <span className="mono">{p.subject_id}</span>
                    {p.subject_note && <div className="muted small">{p.subject_note}</div>}
                  </td>
                  <td>{SCHEDULE_STATE_LABEL[p.schedule_state]}</td>
                  <td>
                    {p.session_status === 'DRAFT' ? (
                      <span className="muted">—</span>
                    ) : (
                      <QuestionnaireSummary p={p} serverNow={serverNow} timeZone={timeZone} />
                    )}
                  </td>
                  <td className={p.online ? 'ok' : 'muted'}>
                    {p.online ? 'online' : p.last_seen_at_utc ? `terakhir ${formatDateTime(p.last_seen_at_utc, timeZone)}` : '—'}
                  </td>
                  <td>
                    {p.recent.length === 0 ? (
                      <span className="muted">—</span>
                    ) : (
                      <details>
                        <summary className="small">{p.recent.length} form terakhir</summary>
                        <ul className="small">
                          {p.recent.map((a) => (
                            <li key={a.assessment_id}>
                              {assessmentName(a)} <span className={statusClass(a.status)}>{statusLabel(a.status)}</span>
                              {a.status_reason && <span className="muted"> ({a.status_reason})</span>}
                              {a.kss_score != null && ` · KSS ${a.kss_score}`}
                              {a.sp7_score != null && ` · SP-7 ${a.sp7_score}`}
                              {a.submitted_at_utc && <span className="muted"> · {formatDateTime(a.submitted_at_utc, timeZone)}</span>}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card">
        <h2>PVT</h2>
        <p className="muted small">
          PVT sebelum shift dikerjakan selama shift belum dimulai; PVT sesudah shift setelah shift selesai. Kode akses ada di
          halaman Tablet &amp; PVT.
        </p>
        {data && (
          <table className="table">
            <thead>
              <tr>
                <th>Subjek</th>
                <th>PVT sebelum shift</th>
                <th>PVT sesudah shift</th>
              </tr>
            </thead>
            <tbody>
              {data.pvt.map((s) => (
                <tr key={s.subject_id}>
                  <td>
                    <span className="mono">{s.subject_id}</span>
                    {s.subject_note && <div className="muted small">{s.subject_note}</div>}
                  </td>
                  <td>
                    <PvtCell x={s.PRE} />
                  </td>
                  <td>
                    <PvtCell x={s.POST} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card">
        <h2>Ekspor</h2>
        <h3 className="small">Ringkasan (mudah dibaca, waktu WIB)</h3>
        <p className="muted small">
          Untuk mengecek cepat di Excel: siapa duduk di meja mana dan kapan (termasuk pergantian), jawaban kuesioner SP-7, PVT, dan
          file video mana yang mencakup waktu tertentu.
        </p>
        <div className="row wrap">
          {(data?.summary_tables ?? []).map((t) => (
            <a key={t} className="button" href={`${base}/summary/${t}.csv`}>
              {SUMMARY_LABEL[t] ?? t}
            </a>
          ))}
        </div>
        <h3 className="small">Ekspor lengkap (untuk analisis/model)</h3>
        <p className="muted small">
          Semua kolom dan event mentah; semua waktu *_utc = jam server (UTC). Video shift ini ada di manifest JSON.
        </p>
        <div className="row wrap">
          <a className="button" href={`${base}/export.json`}>
            JSON lengkap
          </a>
          {(data?.csv_tables ?? []).map((t) => (
            <a key={t} className="button" href={`${base}/export/${t}.csv`}>
              CSV {t}
            </a>
          ))}
        </div>
      </section>
    </>
  )
}
