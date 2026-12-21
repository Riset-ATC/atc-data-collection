import { useEffect, useRef, useState, type RefObject } from 'react'
import { apiGet, errorText, type LiveFaceResponse, type LiveFaceSnapshot } from '../lib/api'
import { percent, UNKNOWN_REASON } from '../lib/labeling'
import { formatClock } from '../lib/useServerClock'

// Overlay wajah di atas live view (21/12): garis wajah, mata, dan arah kepala dari proses pelabelan
// di server (MediaPipe yang sama dengan data penelitian), plus EAR, status mata, pose, dan PERCLOS.
// Hanya berjalan selama ditampilkan; tiap permintaan membuat proses pelabelan membaca stream meja ini.

const POLL_MS = 150
const STATE_COLOR = { OPEN: '#22c55e', CLOSED: '#ef4444', UNKNOWN: '#f59e0b' } as const
const STATE_TEXT = { OPEN: 'Terbuka', CLOSED: 'Tertutup', UNKNOWN: 'Tidak pasti' } as const

interface Props {
  station: string
  videoRef: RefObject<HTMLVideoElement | null>
  tz: string
}

/** Area gambar video di dalam elemen (object-contain menyisakan pita hitam). */
function contentRect(video: HTMLVideoElement, width: number, height: number) {
  const vw = video.videoWidth || 16
  const vh = video.videoHeight || 9
  const scale = Math.min(width / vw, height / vh)
  const w = vw * scale
  const h = vh * scale
  return { x: (width - w) / 2, y: (height - h) / 2, w, h }
}

function draw(canvas: HTMLCanvasElement, video: HTMLVideoElement, snap: LiveFaceSnapshot | null) {
  const dpr = window.devicePixelRatio || 1
  const { clientWidth: width, clientHeight: height } = canvas
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)
  const pts = snap?.points
  if (!snap || !pts) return
  const r = contentRect(video, width, height)
  const map = ([x, y]: [number, number]): [number, number] => [r.x + x * r.w, r.y + y * r.h]

  const path = (points: [number, number][], close: boolean) => {
    ctx.beginPath()
    points.map(map).forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)))
    if (close) ctx.closePath()
    ctx.stroke()
  }

  ctx.lineJoin = 'round'
  ctx.strokeStyle = 'rgba(255,255,255,0.65)'
  ctx.lineWidth = 1.5
  path(pts.face_oval, true)

  ctx.strokeStyle = STATE_COLOR[snap.state]
  ctx.lineWidth = 2
  path(pts.left_eye, true)
  path(pts.right_eye, true)

  // Arah kepala: dari pusat kontur wajah ke ujung hidung, diperpanjang (tanpa asumsi tanda yaw/pitch)
  const xs = pts.face_oval.map((p) => p[0])
  const ys = pts.face_oval.map((p) => p[1])
  const center: [number, number] = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2]
  const tip: [number, number] = [pts.nose[0] + (pts.nose[0] - center[0]) * 3, pts.nose[1] + (pts.nose[1] - center[1]) * 3]
  const [nx, ny] = map(pts.nose)
  const [tx, ty] = map(tip)
  ctx.strokeStyle = snap.reason === 'head_pose' ? '#ef4444' : '#3b82f6'
  ctx.lineWidth = 3
  ctx.beginPath()
  ctx.moveTo(nx, ny)
  ctx.lineTo(tx, ty)
  ctx.stroke()
  ctx.fillStyle = ctx.strokeStyle
  ctx.beginPath()
  ctx.arc(nx, ny, 3, 0, 2 * Math.PI)
  ctx.fill()
}

const fmt = (v: number | null | undefined, digits = 3) => (v == null ? '—' : v.toFixed(digits))
const deg = (v: number | null | undefined) => (v == null ? '—' : `${v > 0 ? '+' : ''}${v.toFixed(0)}°`)

export default function FaceOverlay({ station, videoRef, tz }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [data, setData] = useState<LiveFaceResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    // Permintaan berikutnya baru dikirim setelah jawaban datang, agar tidak menumpuk di jaringan lambat
    const loop = async () => {
      if (stopped) return
      if (document.visibilityState === 'visible') {
        try {
          const next = await apiGet<LiveFaceResponse>(`/api/admin/labeling/live/${encodeURIComponent(station)}`)
          if (!stopped) {
            setData(next)
            setError(null)
          }
        } catch (err) {
          if (!stopped) setError(errorText(err))
        }
      }
      if (!stopped) timer = setTimeout(loop, POLL_MS)
    }
    void loop()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [station])

  const snap = data?.snapshot ?? null
  useEffect(() => {
    const canvas = canvasRef.current
    const video = videoRef.current
    if (canvas && video) draw(canvas, video, snap)
  }, [snap, videoRef])

  let notice: string | null = null
  if (error) notice = `Overlay tidak bisa dimuat: ${error}`
  else if (data && !data.worker_running) notice = 'Proses pelabelan tidak berjalan di server'
  else if (!snap) notice = 'Menunggu data overlay… (membuka stream di server)'

  const cal = snap?.calibration ?? null
  const yawDev = snap?.yaw != null ? snap.yaw - (cal?.yaw_ref ?? 0) : null
  const pitchDev = snap?.pitch != null ? snap.pitch - (cal?.pitch_ref ?? 0) : null
  const poseOut =
    (yawDev != null && snap != null && Math.abs(yawDev) > snap.limits.max_yaw_deg) ||
    (pitchDev != null && snap != null && Math.abs(pitchDev) > snap.limits.max_pitch_deg)
  const stateText = snap
    ? !cal
      ? 'Belum dikalibrasi'
      : snap.state === 'UNKNOWN' && snap.reason
        ? `${STATE_TEXT.UNKNOWN}: ${UNKNOWN_REASON[snap.reason] ?? snap.reason}`
        : STATE_TEXT[snap.state]
    : null

  return (
    <>
      <canvas ref={canvasRef} aria-hidden="true" className="pointer-events-none absolute inset-0 size-full" />
      <div className="tabular pointer-events-none absolute left-3 top-3 max-w-[78%] rounded-md bg-black/60 px-2.5 py-1.5 font-mono text-[12px] leading-[18px] text-white">
        {notice ? (
          <span>{notice}</span>
        ) : snap ? (
          <>
            <div className="font-sans text-[13px] font-semibold">
              {snap.subject_note || snap.subject_id || 'Subjek tidak diketahui'}{' '}
              <span style={{ color: cal ? STATE_COLOR[snap.state] : STATE_COLOR.UNKNOWN }}>· Mata {stateText}</span>
            </div>
            <div>
              EAR kiri {fmt(snap.ear_left)} · kanan {fmt(snap.ear_right)}
              {cal && <span className="text-white/70"> (ambang {fmt(cal.threshold_left)}/{fmt(cal.threshold_right)})</span>}
            </div>
            <div className={poseOut ? 'text-[#fca5a5]' : undefined}>
              Kepala yaw {deg(yawDev)} pitch {deg(pitchDev)} {cal ? 'dari acuan' : ''}
              {poseOut && ' · Kepala berpaling'}
              <span className="text-white/70"> (batas ±{snap.limits.max_yaw_deg}°/±{snap.limits.max_pitch_deg}°)</span>
            </div>
            {snap.window && (
              <div>
                PERCLOS {percent(snap.window.perclos, 1)} · coverage {percent(snap.window.valid_coverage)}
                <span className="text-white/70"> s.d. {formatClock(new Date(snap.window.window_end).getTime(), tz)}</span>
              </div>
            )}
            <div className="text-white/70">
              {snap.fps.toFixed(0)} fps · data {data?.age_s != null ? `${data.age_s.toFixed(1)} dtk` : '—'} lalu
            </div>
          </>
        ) : null}
      </div>
    </>
  )
}
