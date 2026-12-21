// Pelabelan awal dari kamera wajah (PERCLOS) + SP-7. Halaman dashboard admin, hanya dibuka peneliti
// (operator memakai tablet), jadi hasil selalu ditampilkan (21/12; sebelumnya disembunyikan bawaan).
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Button, Card, Field, Metric, Notice, PageHeader, Pill, Select, StatusText, tableClass } from '../../components/ui'
import { apiGet, apiPost, errorText, type CalibrationInfo, type CalibrationTarget, type LabelingOverview, type LabelingStation, type LabelWindow } from '../../lib/api'
import { formatDateTime, SHIFT_STATUS_LABEL } from '../../lib/format'
import { labelText as label, mainUnknownReason, percent } from '../../lib/labeling'
import LiveView from '../../components/LiveView'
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

function StationPanel({ station, tz }: { station: LabelingStation; tz: string }) {
  const progress = station.worker?.session
  const metrics = station.worker?.metrics
  const latest = station.latest_window
  const refined = station.latest_refined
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
              <Row name="PERCLOS (proxy EAR)">{percent(latest.perclos, 1)}</Row>
              <Row name="Label mata (sementara)">{label(latest.eye_label_status)}</Row>
            </>
          )}
          <Row name="SP-7 terpasang">
            {!refined ? 'Belum ada' : `${refined.sp7_score} pada ${formatDateTime(refined.sp7_timestamp, tz)}`}
          </Row>
          <Row name="Label fusi PERCLOS + SP-7">
            {!refined ? label('PENDING_SP7') : `${label(refined.refined_label_status)} (PERCLOS ${percent(refined.perclos, 1)})`}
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
  // Pratinjau kamera hanya saat diminta (live view memakan bandwidth WiFi). Dipakai untuk memastikan
  // wajah di kamera meja ini memang subjek yang dikalibrasi (21/12: posisi duduk tertukar dari rencana
  // shift membuat satu kalibrasi gagal 9 kali karena kamera merekam orang lain).
  const [preview, setPreview] = useState(false)
  const { uiConfig } = useAdmin()
  return (
    <>
    <tr>
      <td className={tableClass.td}>
        {target.station_label}
        <div className="mt-1">
          {target.seated_now ? <Pill tone="ok">Posisi sekarang</Pill> : <Pill tone="warn">Setelah tukar meja</Pill>}
        </div>
      </td>
      <td className={tableClass.td}>
        {target.subject_note ? `${target.subject_note} (${target.subject_id})` : target.subject_id}
        {!target.seated_now && !usable && (
          <p className="mt-1 max-w-xs text-[13px] text-warn">
            Saat ini {target.subject_note || target.subject_id} tidak duduk di {target.station_label}. Minta kedua operator bertukar
            tempat duduk dulu, cek “Lihat kamera”, baru rekam.
          </p>
        )}
      </td>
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
          <Button size="sm" variant="ghost" onClick={() => setPreview((v) => !v)}>
            {preview ? 'Tutup kamera' : 'Lihat kamera'}
          </Button>
        </div>
      </td>
    </tr>
    {preview && (
      <tr>
        <td className={tableClass.td} colSpan={4}>
          <div className="max-w-md">
            <LiveView path={target.station} mic={false} overlay={active ? { station: target.station, tz: uiConfig.display_tz } : null} />
          </div>
          <p className="mt-1 text-[13px] text-muted">
            Overlay menampilkan EAR wajah yang terlihat di kamera; status mata memakai kalibrasi subjek yang menurut jadwal sesi
            duduk di meja ini. Pastikan wajah di kamera {target.station_label} adalah{' '}
            {target.subject_note ? `${target.subject_note} (${target.subject_id})` : target.subject_id}. Bila bukan, tukar posisi duduk
            atau perbaiki penugasan meja di shift sebelum merekam.
          </p>
        </td>
      </tr>
    )}
    </>
  )
}

export default function LabelingPage() {
  const { uiConfig } = useAdmin()
  const [data, setData] = useState<LabelingOverview | null>(null)
  const [offset, setOffset] = useState(0) // jam server - jam browser
  const [now, setNow] = useState(Date.now())
  const [selectedShiftId, setSelectedShiftId] = useState('')
  const [error, setError] = useState<string | null>(null)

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
        sub="Label awal untuk dataset dari PERCLOS kamera wajah dan SP-7"
      />
      <div className="flex flex-col gap-4">
        {error && <Notice tone="bad">{error}</Notice>}
        {data?.config_error && <Notice tone="bad">{data.config_error}. Proses pelabelan tidak akan berjalan sampai diperbaiki.</Notice>}
        {data && !data.model_present && <Notice tone="warn">Model Face Landmarker belum diunduh (tools/fetch_face_landmarker.py).</Notice>}
        {data && data.stations.every((s) => !s.worker) && (
          <Notice>Proses pelabelan tidak berjalan. Rekaman, kuesioner, dan PVT tidak terpengaruh; label bisa dihitung susulan dari video.</Notice>
        )}

        <div className="grid gap-4 xl:grid-cols-2">
          {data?.stations.map((s) => <StationPanel key={s.station} station={s} tz={uiConfig.display_tz} />)}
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
            >
              <p className="mb-3 text-justify text-sm text-muted">
                Kalibrasi berlaku {cfg?.calibration_max_age_h ?? 24} jam untuk{' '}
                {cfg?.calibration_scope === 'subject'
                  ? 'subjek yang sama'
                  : 'pasangan subjek dan meja yang sama'}
                . Masa berlaku dihitung dari awal sesi. Status Siap di tabel memakai waktu sekarang, jadi periksa kembali jika shift baru
                dimulai setelah kalibrasi kedaluwarsa. Karena operator bertukar meja, pastikan empat pasangan pada tabel sudah berstatus
                Siap sebelum shift dimulai. Kalibrasi yang masih berlaku digunakan kembali saat sesi berganti, sehingga tidak perlu jeda
                atau kalibrasi ulang antar sesi.
              </p>
              {selectedShift.status === 'recording' || selectedShift.status === 'stopping' ? (
                <Notice tone="warn">
                  Shift ini sudah berjalan. Perekaman kalibrasi saat ini mengecualikan frame di meja tersebut dan dapat mengurangi
                  coverage; lakukan hanya saat kondisi benar-benar aman.
                </Notice>
              ) : (
                <p className="mb-3 text-justify text-sm text-muted">
                  Rekam dulu baris “Posisi sekarang”. Baris “Setelah tukar meja” (posisi sesi berikutnya) hanya bisa direkam setelah
                  kedua operator bertukar tempat duduk; bila tidak, kamera merekam orang lain dan kalibrasi ditolak. Cek lewat “Lihat
                  kamera” bahwa wajah di kamera meja itu memang subjek di baris tersebut. Minta subjek melihat layar dengan mata terbuka
                  wajar, lalu tekan “Rekam terbuka”. Setelah itu, minta subjek memejamkan
                  mata dan tekan “Rekam terpejam”. Beri tahu subjek kapan boleh membuka mata. Perekaman dimulai setelah jeda{' '}
                  {cfg?.calibration_lead_s} detik.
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
