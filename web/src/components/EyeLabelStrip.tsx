// Ringkasan label awal (PERCLOS + SP-7) satu meja, di bawah tampilan kamera halaman Rekaman
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import type { LabelingStation } from '../lib/api'
import { labelText, mainUnknownReason, percent } from '../lib/labeling'
import { formatClock } from '../lib/useServerClock'
import { Pill } from './ui'

function Cell({ name, value, sub }: { name: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col">
      <span className="text-xs leading-4 text-muted">{name}</span>
      <span className="tabular min-w-0 break-words text-[15px] font-semibold leading-5">{value}</span>
      {sub && <span className="tabular text-xs leading-4 text-muted">{sub}</span>}
    </div>
  )
}

/** Pesan pengganti angka bila belum ada window yang bisa ditampilkan; null = tampilkan angka. */
function waiting(station: LabelingStation): ReactNode {
  const progress = station.worker?.session
  if (!station.worker) return 'Proses pelabelan tidak aktif. Rekaman tidak terpengaruh.'
  if (!station.session) return 'Menunggu rekaman dimulai.'
  if (progress && !progress.calibration_id) {
    return (
      <>
        Mata belum dikalibrasi, label tidak dikeluarkan. <Link to="/admin/pelabelan">Kalibrasi</Link>
      </>
    )
  }
  if (!station.latest_window) {
    return progress?.warmup
      ? `Pemanasan ${Math.floor(progress.elapsed_s)} / ${progress.window_s} dtk, belum ada label.`
      : 'Menunggu window pertama.'
  }
  return null
}

export default function EyeLabelStrip({ station, reveal, tz }: { station: LabelingStation; reveal: boolean; tz: string }) {
  const message = waiting(station)
  const latest = station.latest_window
  const refined = station.latest_refined
  const hidden = <span className="text-muted">Disembunyikan</span>
  const reason = latest ? mainUnknownReason(latest) : null
  return (
    <section aria-label={`Label awal ${station.label}`} className="mt-3">
      <header className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[15px] font-semibold">Label Awal (Mata)</h4>
        {!message && latest && (
          <Pill tone={latest.window_quality_status === 'OK' ? 'ok' : 'warn'}>
            {labelText(latest.window_quality_status)} · coverage {percent(latest.valid_coverage)}
          </Pill>
        )}
      </header>
      {message || !latest ? (
        <p className="rounded-[10px] bg-sunken px-4 py-3 text-sm text-muted">{message}</p>
      ) : (
        <div className="@container rounded-[10px] bg-sunken px-4 py-3">
          <div className="grid grid-cols-1 gap-3 @md:grid-cols-3 @md:gap-4">
            <Cell
              name="PERCLOS"
              value={reveal ? percent(latest.perclos, 1) : hidden}
              sub={`s.d. ${formatClock(new Date(latest.window_end).getTime(), tz)}`}
            />
            <Cell name="Label mata" value={reveal ? labelText(latest.eye_label_status) : hidden} sub="sementara" />
            <Cell
              name="Label + SP-7"
              value={!refined ? labelText('PENDING_SP7') : reveal ? labelText(refined.refined_label_status) : hidden}
              sub={
                refined?.sp7_timestamp
                  ? `SP-7 ${reveal ? `${refined.sp7_score} ` : ''}pukul ${formatClock(new Date(refined.sp7_timestamp).getTime(), tz)}`
                  : undefined
              }
            />
          </div>
          {reason && <p className="mt-3 text-[13px] leading-5 text-warn">{reason}</p>}
        </div>
      )}
    </section>
  )
}
