import { useEffect, useRef, useState, type ReactNode } from 'react'
import { apiPut, errorText, type CameraStatus, type StationStatus, type StreamStatus, type UiConfig } from '../lib/api'
import { formatDateTime } from '../lib/format'
import GimbalControls from './GimbalControls'
import LiveView from './LiveView'
import { Button, cx, Metric, Notice, Select } from './ui'

export type CameraKind = 'wajah' | 'atas'

/** Bitrate masuk (kbps) dari selisih inbound_bytes antar-polling. */
function useBitrate(bytes: number | null | undefined): number | null {
  const prev = useRef<{ bytes: number; t: number } | null>(null)
  const [kbps, setKbps] = useState<number | null>(null)
  useEffect(() => {
    if (bytes == null) {
      prev.current = null
      setKbps(null)
      return
    }
    const t = performance.now()
    if (prev.current && bytes >= prev.current.bytes && t > prev.current.t) {
      setKbps(((bytes - prev.current.bytes) * 8) / (t - prev.current.t)) // bit/ms = kbit/s
    }
    prev.current = { bytes, t }
  }, [bytes])
  return kbps
}

function resolutionLabel(height: number | null | undefined): string {
  if (!height) return '—'
  return `${height}p`
}

function kbpsLabel(kbps: number): string {
  return kbps >= 1000 ? `${(kbps / 1000).toFixed(kbps % 1000 === 0 ? 0 : 1)}M` : `${kbps}k`
}

interface Props {
  station: StationStatus
  camera: CameraKind
  cameras: CameraStatus | null
  uiConfig: UiConfig
  onCamerasChanged: (c: CameraStatus) => void
  /** Isi tambahan tepat di bawah tampilan kamera */
  below?: ReactNode
  /** Proses pelabelan tersedia: tampilkan tombol overlay wajah (kamera wajah saja). */
  overlayAvailable?: boolean
}

// Kartu satu kamera: ATC, pilihan perangkat, live view, dan monitoring video
export default function StationCard({ station, camera, cameras, uiConfig, onCamerasChanged, below, overlayAvailable = false }: Props) {
  const isTop = camera === 'atas'
  const path = isTop ? station.top?.path ?? `${station.name}_atas` : station.name
  const stream: StreamStatus | null = isTop ? station.top?.stream ?? null : station.stream
  const lastEvent = isTop ? station.top?.last_stream_event : station.last_stream_event
  const recording = isTop ? station.top?.recording : station.recording
  const kbps = useBitrate(stream?.inbound_bytes)
  const track = stream?.tracks?.[0]
  const cur = station.current
  const target = uiConfig.camera_target

  // Terkunci selama shift merekam
  const row = cameras?.stations.find((s) => s.station === path)
  const [choice, setChoice] = useState<string>(row?.device ?? '')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)
  useEffect(() => setChoice(row?.device ?? ''), [row?.device])
  const [mic, setMic] = useState<string>(row?.mic ?? '')
  useEffect(() => setMic(row?.mic ?? ''), [row?.mic])
  const locked = Boolean(cameras?.locked_by_shift)
  // Overlay wajah (21/12): mati secara bawaan; saat hidup, server ikut memproses stream meja ini
  const [overlay, setOverlay] = useState(false)
  const changed = (row?.device ?? '') !== choice || (row?.mic ?? '') !== mic

  async function save() {
    setBusy(true)
    setMsg(null)
    try {
      const body = { device: choice || null, ...(isTop ? {} : { mic: mic || null }) }
      onCamerasChanged(await apiPut<CameraStatus>(`/api/admin/cameras/${path}`, body))
      setMsg({ tone: 'ok', text: 'Tersimpan. Kamera tersambung ulang dalam beberapa detik.' })
    } catch (err) {
      setMsg({ tone: 'bad', text: errorText(err) })
    } finally {
      setBusy(false)
    }
  }

  const available = stream?.available ?? false
  const disconnectedWhileRecording = !available && recording != null
  const operator = cur?.subject_id ? cur.subject_note || cur.subject_id : null

  return (
    <article className="rounded-[var(--radius-card)] bg-surface shadow-card p-4">
      <header className="mb-3 flex items-start justify-between gap-3">
        <h3 className="min-w-0 truncate font-display text-lg font-semibold">
          {operator ?? <span className="text-muted">Belum ada operator</span>}
          {operator && cur?.subject_note && <span className="ml-2 font-sans text-[15px] font-normal text-muted">({cur.subject_id})</span>}
        </h3>
        <span className="shrink-0 text-sm text-muted">Kamera {isTop ? 'Atas' : 'Wajah'}</span>
      </header>

      {cameras?.supported ? (
        <div className="mb-3 flex gap-2">
          <Select
            aria-label={`Perangkat kamera ${isTop ? 'atas' : 'wajah'} ${station.label}`}
            value={choice}
            disabled={locked || busy}
            title={locked ? `Shift ${cameras.locked_by_shift} sedang merekam: kamera tidak bisa diganti` : undefined}
            onChange={(e) => setChoice(e.target.value)}
          >
            <option value="">— pilih kamera —</option>
            {cameras.devices.map((d) => {
              const usedBy = cameras.stations.find((o) => o.station !== path && o.device === d.path)
              return (
                <option key={d.path} value={d.path} disabled={!!usedBy}>
                  {d.name}
                  {d.usb_port ? ` · USB ${d.usb_port}` : ''}
                  {usedBy ? ` (dipakai ${usedBy.label})` : ''}
                </option>
              )
            })}
            {row?.device && !row.device_detected && <option value={row.device}>{row.device} (tidak terdeteksi)</option>}
          </Select>
          <Button onClick={save} disabled={!changed || locked || busy}>
            Simpan
          </Button>
        </div>
      ) : null}
      {cameras?.supported && !isTop && (
        <div className="mb-3">
          <Select
            aria-label={`Mikrofon ${station.label}`}
            value={mic}
            disabled={locked || busy}
            onChange={(e) => setMic(e.target.value)}
          >
            <option value="">Mikrofon: otomatis{row?.mic_auto ? ` (${row.mic_auto})` : ' (mic kamera)'}</option>
            {cameras.mics.map((m) => {
              const usedBy = cameras.stations.find((o) => o.station !== path && o.mic === m.id)
              return (
                <option key={m.id} value={m.id} disabled={!!usedBy}>
                  {m.name}
                  {usedBy ? ` (dipakai ${usedBy.label})` : ''}
                </option>
              )
            })}
            {row?.mic && !row.mic_detected && <option value={row.mic}>Mikrofon tersimpan (tidak terdeteksi)</option>}
            <option value="off">Tanpa audio</option>
          </Select>
        </div>
      )}
      {cameras?.reason && (
        <div className="mb-3">
          <Notice tone="warn">{cameras.reason}</Notice>
        </div>
      )}
      {msg && <p className={cx('mb-3 text-[13px] font-medium', msg.tone === 'ok' ? 'text-ok' : 'text-bad')}>{msg.text}</p>}
      {row?.device && !row.device_detected && (
        <div className="mb-3">
          <Notice tone="warn">Kamera tidak terdeteksi</Notice>
        </div>
      )}

      {available && overlayAvailable && !isTop && (
        <div className="mb-2 flex justify-end">
          <Button size="sm" variant={overlay ? 'primary' : 'ghost'} aria-pressed={overlay} onClick={() => setOverlay((v) => !v)}>
            {overlay ? 'Sembunyikan overlay wajah' : 'Tampilkan overlay wajah'}
          </Button>
        </div>
      )}
      {available ? (
        <LiveView
          path={path}
          mic={!isTop}
          overlay={overlay && overlayAvailable && !isTop ? { station: station.name, tz: uiConfig.display_tz } : null}
        />
      ) : (
        <div className="grid aspect-video place-items-center rounded-[10px] border border-dashed border-line-strong bg-sunken px-6 text-center text-sm text-muted">
          {station.stream_error ? 'MediaMTX tidak bisa dihubungi' : isTop ? 'Kamera atas belum tersambung' : 'Kamera tidak tersambung'}
        </div>
      )}
      {disconnectedWhileRecording && (
        <div className="mt-3">
          <Notice tone="bad">
            Kamera terputus saat merekam
            {lastEvent?.type === 'stream_unavailable' && ` sejak ${formatDateTime(lastEvent.at, uiConfig.display_tz)}`}
          </Notice>
        </div>
      )}
      {(stream?.inbound_frames_in_error ?? 0) > 0 && (
        <p className="mt-2 text-[13px] font-medium text-warn">{stream?.inbound_frames_in_error} frame error</p>
      )}
      {/* Hanya tampil untuk kamera bergimbal (OBSBOT) di server Linux */}
      {cameras?.supported && <GimbalControls path={path} deviceKey={row?.device} tz={uiConfig.display_tz} />}
      {below}

      <h4 className="mb-2 mt-4 text-[15px] font-semibold">Monitoring Video</h4>
      <div className="grid grid-cols-3 gap-3 rounded-[10px] bg-sunken px-4 py-3">
        <Metric
          label={`Bitrate${target?.bitrate_kbps ? ` (${kbpsLabel(target.bitrate_kbps)})` : ''}`}
          value={available && kbps != null ? (kbps / 1000).toFixed(1) : '—'}
          sub="Mbps"
        />
        <Metric label="Resolusi" value={available ? resolutionLabel(track?.height) : '—'} sub={available && track ? `${track.width} × ${track.height}` : ' '} />
        <Metric
          label="Frame Rate"
          value={available && stream?.fps != null ? Math.round(stream.fps) : '—'}
          sub={target ? `FPS · target ${target.fps}` : 'FPS'}
          valueClassName={available && stream?.fps != null && target && stream.fps < target.fps - 2 ? 'text-warn' : undefined}
        />
      </div>
    </article>
  )
}
