import { useEffect, useRef, useState } from 'react'
import { apiPost } from '../lib/api'
import { startWhep, type WhepState } from '../lib/whep'
import FaceOverlay from './FaceOverlay'
import MicMeter from './MicMeter'
import { cx } from './ui'

const STATE_LABEL: Record<WhepState, string> = {
  connecting: 'Menyambungkan…',
  playing: 'Live',
  reconnecting: 'Menyambung ulang…',
  error: 'Gagal',
  closed: 'Ditutup',
}

interface Props {
  /** Nama path MediaMTX, mis. "meja1". */
  path: string
  /** Tampilkan meter mic (kamera wajah). Kamera atas tidak punya audio. */
  mic?: boolean
  /** Overlay wajah dari proses pelabelan (kamera wajah); null = mati. */
  overlay?: { station: string; tz: string } | null
}

// Live view satu kamera via WHEP. Putus/sambung ulang di sini tidak memengaruhi rekaman (rekaman di server).
export default function LiveView({ path, mic = true, overlay = null }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [state, setState] = useState<WhepState>('connecting')
  const [detail, setDetail] = useState<string | undefined>()
  const [audioTrack, setAudioTrack] = useState<MediaStreamTrack | null>(null)

  useEffect(() => {
    const conn = startWhep({
      url: `/live/${encodeURIComponent(path)}/whep`,
      locationPrefix: '/live',
      // Token berumur pendek diambil ulang tiap menyambung
      headers: async () => {
        const { token } = await apiPost<{ token: string }>('/api/admin/live-token')
        return { Authorization: `Bearer ${token}` }
      },
      onStream: (stream) => {
        if (videoRef.current) videoRef.current.srcObject = stream
      },
      onAudio: (track) => {
        setAudioTrack(track)
        track.addEventListener('ended', () => setAudioTrack((t) => (t === track ? null : t)))
      },
      onState: (s, d) => {
        setState(s)
        setDetail(d)
      },
    })
    return () => conn.close()
  }, [path])

  const playing = state === 'playing'
  return (
    <div className="relative aspect-video overflow-hidden rounded-[10px] bg-[#1d2024]">
      <video ref={videoRef} autoPlay playsInline muted className="size-full object-contain" />
      {overlay && playing && <FaceOverlay station={overlay.station} videoRef={videoRef} tz={overlay.tz} />}
      <span
        className={cx(
          'absolute right-3 top-3 inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[13px] font-medium',
          playing ? 'bg-white/90 text-ink' : 'bg-warn-soft text-warn',
        )}
      >
        {playing && <span aria-hidden="true" className="size-2 rounded-full bg-bad" />}
        {STATE_LABEL[state]}
      </span>
      {!playing && detail && <p className="absolute inset-x-3 top-12 text-[13px] text-white/80">{detail}</p>}
      {mic && (
        <div className="absolute inset-x-3 bottom-3">
          <MicMeter track={playing ? audioTrack : null} />
        </div>
      )}
    </div>
  )
}
