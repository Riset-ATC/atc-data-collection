import type { ParticipantPanel } from '../lib/api'
import { formatCountdown } from '../lib/format'
import { assessmentName, countsText, statusLabel, statusTone } from '../lib/questionnaire'
import { formatClock } from '../lib/useServerClock'
import { Pill } from './ui'

function formatSince(fromIso: string | null, nowMs: number): string {
  if (!fromIso) return ''
  const s = Math.max(0, Math.floor((nowMs - new Date(fromIso).getTime()) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// Ringkasan SP-7 satu peserta: form aktif (atau jadwal berikutnya), baseline, dan rekap status.
export default function QuestionnaireSummary({ p, serverNow, timeZone }: { p: ParticipantPanel; serverNow: number; timeZone: string }) {
  const cur = p.current
  return (
    <div className="flex flex-col gap-1">
      {cur ? (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <Pill tone={cur.status === 'DUE' ? 'warn' : statusTone(cur.status)}>
            {assessmentName(cur)} · {statusLabel(cur.status)}
          </Pill>
          {cur.status === 'DUE' && <span className="tabular text-sm text-muted">terlambat {formatSince(cur.scheduled_at_utc, serverNow)}</span>}
          {cur.reminder_count > 0 && <span className="text-sm text-muted">{cur.reminder_count} pengingat</span>}
          {cur.status === 'DEFERRED' && cur.deferred_reason && <span className="text-sm text-muted">({cur.deferred_reason})</span>}
        </div>
      ) : p.next_due_at_utc ? (
        <div>
          Berikutnya <span className="tabular font-semibold">{formatClock(new Date(p.next_due_at_utc).getTime(), timeZone)}</span>{' '}
          <span className="tabular text-sm text-muted">({formatCountdown(p.next_due_at_utc, serverNow)})</span>
        </div>
      ) : (
        <div className="text-muted">Tidak ada form aktif</div>
      )}
      <div className="text-[13px] text-muted">
        Baseline {statusLabel(p.baseline_status)} · {countsText(p.counts)}
      </div>
    </div>
  )
}
