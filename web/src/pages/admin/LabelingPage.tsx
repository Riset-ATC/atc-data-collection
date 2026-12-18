// Pelabelan awal dari kamera wajah (PERCLOS) + SP-7. Hanya untuk peneliti: hasil disembunyikan
// secara bawaan agar tidak memengaruhi jawaban SP-7 operator yang ikut melihat layar.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Button, Card, Field, Metric, Notice, PageHeader, Pill, Segmented, Select, StatusText, tableClass } from '../../components/ui'
import { apiGet, apiPost, errorText, type CalibrationInfo, type CalibrationTarget, type LabelingOverview, type LabelingStation, type LabelWindow } from '../../lib/api'
import { formatDateTime, SHIFT_STATUS_LABEL } from '../../lib/format'
import { labelText as label, mainUnknownReason, percent, useRevealLabels } from '../../lib/labeling'
import { useAdmin } from './AdminLayout'

function WorkerState({ station }: { station: LabelingStation }) {
  const w = station.worker
  if (!w) return <StatusText tone="neutral">Proses pelabelan tidak aktif</StatusText>
  if (w.state === 'processing') return <StatusText tone="ok">Memproses kamera wajah</StatusText>
  if (w.state === 'waiting_stream') return <StatusText tone="warn">Menunggu stream kamera</StatusText>
  return <StatusText tone="neutral">Aktif, tidak ada sesi</StatusText>
}

function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line py-2 text-sm last:border-0">
      <span className="text-muted">{name}</span>
      <span className="tabular text-right font-medium">{children}</span>
    </div>
  )
}

function Quality({ window: w }: { window: LabelWindow }) {
  const reason = mainUnknownReason(w)
  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-2">
      <Pill tone={w.window_quality_status === 'OK' ? 'ok' : 'warn'}>{label(w.window_quality_status)}</Pill>
      {reason && <span className="text-muted">{reason}</span>}
    </span>
  )
}

function StationPanel({ station, reveal, tz }: { station: LabelingStation; reveal: boolean; tz: string }) {
  const progress = station.worker?.session
  const metrics = station.worker?.metrics
  const latest = station.latest_window
  const refined = station.latest_refined
  const hidden = <span className="text-muted">Disembunyikan</span>
  return (
    <Card title={station.label} actions={<WorkerState station={station} />}>
      <p className="text-sm text-muted">
        {station.session ? `Sesi ${station.session.seq} · ${station.session.subject_id}` : 'Tidak ada sesi yang direkam'}
      </p>
      <div className="mt-3 grid grid-cols-3 gap-3">
        <Metric label="FPS diproses" value={metrics ? metrics.effective_fps.toFixed(1) : '—'} sub={metrics?.inference_ms_mean != null ? `inferensi ${metrics.inference_ms_mean} ms` : undefined} />
        <Metric label="Coverage" value={percent(latest?.valid_coverage)} sub="window terakhir" />
        <Metric label="Frame dilewati" value={metrics ? metrics.dropped_frames : '—'} sub={metrics?.errors ? `${metrics.errors} error` : undefined} />
      </div>
      {station.session && (
        <div className="mt-3">
          {progress?.warmup && (
            <Row name="Status">Pemanasan {Math.floor(progress.elapsed_s)} / {progress.window_s} dtk (belum ada label)</Row>
          )}
          {progress && !progress.calibration_id && (
            <Row name="Kalibrasi">
              <Pill tone="warn">Belum ada: label tidak dikeluarkan</Pill>
            </Row>
          )}
          {latest && (
            <>
              <Row name="Window terakhir">{formatDateTime(latest.window_end, tz)}</Row>
              <Row name="Kualitas">
                <Quality window={latest} />
              </Row>
              <Row name="PERCLOS (proxy EAR)">{reveal ? percent(latest.perclos, 1) : hidden}</Row>
              <Row name="Label mata (sementara)">{reveal ? label(latest.eye_label_status) : hidden}</Row>
            </>
          )}
          <Row name="SP-7 terpasang">
            {!refined ? 'Belum ada' : reveal ? `${refined.sp7_score} pada ${formatDateTime(refined.sp7_timestamp, tz)}` : hidden}
          </Row>
          <Row name="Label fusi PERCLOS + SP-7">
            {!refined ? label('PENDING_SP7') : reveal ? `${label(refined.refined_label_status)} (PERCLOS ${percent(refined.perclos, 1)})` : hidden}
          </Row>
        </div>
      )}
    </Card>
  )
}

function captureText(c: CalibrationInfo, now: number): string | null {
  if (!c.requested_phase) return null
  const name = c.requested_phase === 'open' ? 'mata terbuka' : 'mata terpejam'
  if (!c.capture_starts_at || !c.capture_ends_at) return `Menunggu proses pelabelan (${name})…`
  const start = new Date(c.capture_starts_at).getTime()
  const end = new Date(c.capture_ends_at).getTime()
  if (now < start) return `Bersiap ${name}: ${Math.ceil((start - now) / 1000)} dtk`
  if (now < end) return `Merekam ${name}: ${Math.ceil((end - now) / 1000)} dtk`
  return 'Memproses…'
}

function CalibrationRow({ target, now, active, busy, onCapture }: {
  target: CalibrationTarget
  now: number
  active: boolean
  busy: boolean
  onCapture: (target: CalibrationTarget, phase: 'open' | 'closed') => void
}) {
  const c = target.latest
  const running = c ? captureText(c, now) : null
  const valid = c?.status === 'VALID'
  const usable = Boolean(target.usable_calibration_id)
  const disabled = !active || busy
  return (
    <tr>
      <td className={tableClass.td}>{target.station_label}</td>
      <td className={tableClass.td}>{target.subject_note ? `${target.subject_note} (${target.subject_id})` : target.subject_id}</td>
      <td className={tableClass.td}>
        {running ? (
          <Pill tone="info">{running}</Pill>
        ) : usable ? (
          <Pill tone="ok">Siap</Pill>
        ) : valid ? (
          <Pill tone="warn">Kedaluwarsa</Pill>
        ) : c?.status === 'INVALID' ? (
          <Pill tone="bad">Tidak layak</Pill>
        ) : c?.has_open ? (
          <Pill tone="warn">Terbuka sudah, lanjut terpejam</Pill>
        ) : (
          <Pill>Belum dikalibrasi</Pill>
        )}
        {c?.reason && !usable && <p className="mt-1 max-w-md text-[13px] text-warn">{c.reason}</p>}
        {usable && c && c.status !== 'VALID' && (
          <p className="mt-1 max-w-md text-[13px] text-muted">Kalibrasi valid sebelumnya masih dapat dipakai.</p>
        )}
        {valid && (
          <p className="tabular mt-1 text-[13px] text-muted">
            EAR terbuka {c.ear_open.map((v) => v?.toFixed(3)).join(' / ')} · terpejam {c.ear_closed.map((v) => v?.toFixed(3)).join(' / ')}
          </p>
        )}
      </td>
      <td className={tableClass.td}>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={disabled} onClick={() => onCapture(target, 'open')}>
            {valid ? 'Ulang: terbuka' : '1. Rekam terbuka'}
          </Button>
          {!valid && (
            <Button size="sm" disabled={disabled || !c?.has_open} onClick={() => onCapture(target, 'closed')}>
              2. Rekam terpejam
            </Button>
          )}
        </div>
      </td>
    </tr>
  )
}

export default function LabelingPage() {
  const { uiConfig } = useAdmin()
  const [data, setData] = useState<LabelingOverview | null>(null)
  const [offset, setOffset] = useState(0) // jam server - jam browser
  const [now, setNow] = useState(Date.now())
  const [selectedShiftId, setSelectedShiftId] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [reveal, setReveal] = useRevealLabels()

  const load = useCallback(async () => {
    try {
      const next = await apiGet<LabelingOverview>('/api/admin/labeling/overview')
      setData(next)
      setOffset(new Date(next.server_time_utc).getTime() - Date.now())
      setError(null)
    } catch (err) {
      setError(errorText(err))
    }
  }, [])

  const calibrationShifts = data?.calibration_shifts ?? []
  const selectedShift = calibrationShifts.find((s) => s.shift_id === selectedShiftId) ?? calibrationShifts[0] ?? null
  const allTargets = calibrationShifts.flatMap((c) => c.targets)
  const capturing = allTargets.some((t) => t.latest?.requested_phase)

  useEffect(() => {
    load()
    const timer = setInterval(load, capturing ? 1000 : 3000)
    return () => clearInterval(timer)
  }, [load, capturing])

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(timer)
  }, [])

  async function capture(target: CalibrationTarget, phase: 'open' | 'closed') {
    try {
      // Kalibrasi VALID tidak diubah; mengulang berarti membuat yang baru
      let id = target.latest && target.latest.status !== 'VALID' ? target.latest.calibration_id : null
      if (!id) {
        const created = await apiPost<CalibrationInfo>('/api/admin/labeling/calibrations', {
          station: target.station,
          subject_id: target.subject_id,
        })
        id = created.calibration_id
      }
      await apiPost(`/api/admin/labeling/calibrations/${id}/capture`, { phase })
      await load()
    } catch (err) {
      await load()
      setError(errorText(err))
    }
  }

  const serverNow = now + offset
  const cfg = data?.config
  return (
    <>
      <PageHeader
        title="Pelabelan Mata"
        sub="Label awal untuk dataset dari PERCLOS kamera wajah dan SP-7. Bukan diagnosis atau penilaian kelaikan kerja."
        actions={
          <Segmented
            label="Tampilkan hasil"
            value={reveal ? 'show' : 'hide'}
            onChange={(v) => setReveal(v === 'show')}
            options={[
              { value: 'hide', label: 'Hasil disembunyikan' },
              { value: 'show', label: 'Tampilkan hasil' },
            ]}
          />
        }
      />
      <div className="flex flex-col gap-4">
        <Notice tone="warn">Hanya untuk peneliti. Jangan perlihatkan PERCLOS atau label kepada subjek sebelum SP-7 diisi.</Notice>
        {error && <Notice tone="bad">{error}</Notice>}
        {data?.config_error && <Notice tone="bad">{data.config_error}. Proses pelabelan tidak akan berjalan sampai diperbaiki.</Notice>}
        {data && !data.model_present && <Notice tone="warn">Model Face Landmarker belum diunduh (tools/fetch_face_landmarker.py).</Notice>}
        {data && data.stations.every((s) => !s.worker) && (
          <Notice>Proses pelabelan tidak berjalan. Rekaman, kuesioner, dan PVT tidak terpengaruh; label bisa dihitung susulan dari video.</Notice>
        )}

        <div className="grid gap-4 xl:grid-cols-2">
          {data?.stations.map((s) => <StationPanel key={s.station} station={s} reveal={reveal} tz={uiConfig.display_tz} />)}
        </div>

        {!selectedShift ? (
          <Card title="Kalibrasi mata">
            <p className="text-sm text-muted">Belum ada shift siap atau sedang berjalan untuk ditampilkan.</p>
          </Card>
        ) : (
          <>
            {calibrationShifts.length > 1 && (
              <div className="max-w-sm">
                <Field label="Shift berikutnya">
                  <Select value={selectedShift.shift_id} onChange={(e) => setSelectedShiftId(e.target.value)}>
                    {calibrationShifts.map((shift) => (
                      <option key={shift.shift_id} value={shift.shift_id}>
                        {shift.label} · {SHIFT_STATUS_LABEL[shift.status] ?? shift.status}
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
            )}
            <Card
              key={selectedShift.shift_id}
              title={`Kalibrasi mata · ${selectedShift.label}`}
              actions={<StatusText tone={selectedShift.status === 'prepared' ? 'neutral' : 'ok'}>{SHIFT_STATUS_LABEL[selectedShift.status] ?? selectedShift.status}</StatusText>}
            >
              <p className="mb-3 text-sm text-muted">
                Kalibrasi berlaku {cfg?.calibration_max_age_h ?? 24} jam untuk{' '}
                {cfg?.calibration_scope === 'subject'
                  ? 'subjek yang sama'
                  : 'pasangan subjek dan meja yang sama'}
                , dihitung terhadap awal sesi. Status Siap di tabel memakai waktu sekarang; periksa lagi bila shift baru dimulai setelah
                masa berlaku lewat. Karena operator bertukar meja, cek empat pasangan pada tabel dan lakukan yang belum berstatus Siap
                sebelum shift dimulai. Kalibrasi yang masih berlaku dipakai ulang saat sesi berganti, jadi tidak perlu jeda atau
                kalibrasi ulang di antara sesi.
              </p>
              {selectedShift.status === 'recording' || selectedShift.status === 'stopping' ? (
                <Notice tone="warn">
                  Shift ini sudah berjalan. Perekaman kalibrasi saat ini mengecualikan frame di meja tersebut dan dapat mengurangi
                  coverage; lakukan hanya saat kondisi benar-benar aman.
                </Notice>
              ) : (
                <p className="mb-3 text-sm text-muted">
                  Minta subjek melihat layar dengan mata terbuka wajar, tekan “Rekam terbuka”. Lalu minta subjek memejamkan mata,
                  tekan “Rekam terpejam”, dan beri tahu saat boleh membuka. Perekaman mulai setelah jeda {cfg?.calibration_lead_s} dtk.
                </p>
              )}
              <div className="overflow-x-auto">
                <table className={tableClass.table}>
                  <thead>
                    <tr>
                      {['Meja', 'Subjek', 'Status', 'Rekam'].map((h) => (
                        <th key={h} className={tableClass.th}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {selectedShift.targets.map((t) => (
                      <CalibrationRow
                        key={`${t.station}-${t.subject_id}`}
                        target={t}
                        now={serverNow}
                        active={Boolean(data?.stations.find((s) => s.station === t.station)?.worker)}
                        busy={allTargets.some((o) => o.station === t.station && o.latest?.requested_phase)}
                        onCapture={capture}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </>
        )}

        {cfg && (
          <p className="tabular text-[13px] text-muted">
            Konfigurasi {cfg.config_version}: window {cfg.window_s} dtk, geser {cfg.stride_s} dtk, coverage minimal{' '}
            {percent(cfg.min_valid_coverage)}, PERCLOS &gt; {percent(cfg.perclos_threshold)}, SP-7 fatigue ≥ {cfg.fatigue_sp7_min},
            non-fatigue ≤ {cfg.nonfatigue_sp7_max}.
          </p>
        )}
      </div>
    </>
  )
}
