import type { ParticipantPanel } from '../lib/api'
import { formatCountdown } from '../lib/format'
import { assessmentName, countsText, statusClass, statusLabel } from '../lib/questionnaire'
import { formatClock } from '../lib/useServerClock'

function formatSince(fromIso: string | null, nowMs: number): string {
  if (!fromIso) return ''
  const s = Math.max(0, Math.floor((nowMs - new Date(fromIso).getTime()) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// Ringkasan KSS/SP-7 satu peserta (isi panel peserta dashboard branch kuesioner, versi ringkas):
// form aktif (atau jadwal berikutnya), baseline, dan rekap status.
export default function QuestionnaireSummary({ p, serverNow, timeZone }: { p: ParticipantPanel; serverNow: number; timeZone: string }) {
  const cur = p.current
  return (
    <>
      {cur ? (
        <div>
          <strong className={statusClass(cur.status)}>
            {assessmentName(cur)} — {statusLabel(cur.status)}
          </strong>
          {cur.status === 'DUE' && (
            <span className="muted"> · terlambat {formatSince(cur.scheduled_at_utc, serverNow)}</span>
          )}
          {cur.reminder_count > 0 && <span className="muted"> · {cur.reminder_count} pengingat</span>}
          {cur.status === 'DEFERRED' && cur.deferred_reason && <span className="muted"> ({cur.deferred_reason})</span>}
        </div>
      ) : p.next_due_at_utc ? (
        <div>
          Berikutnya {formatClock(new Date(p.next_due_at_utc).getTime(), timeZone)}{' '}
          <span className="mono muted">({formatCountdown(p.next_due_at_utc, serverNow)})</span>
        </div>
      ) : (
        <div className="muted">Tidak ada form aktif</div>
      )}
      <div className="small muted">
        Baseline {statusLabel(p.baseline_status)} · {countsText(p.counts)}
      </div>
    </>
  )
}
