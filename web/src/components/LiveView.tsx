import { useEffect, useRef, useState } from 'react'
import { apiPost } from '../lib/api'
import { startWhep, type WhepState } from '../lib/whep'
import MicMeter from './MicMeter'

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
  title: string
  /** Tampilkan meter mic (kamera wajah). Kamera atas tidak punya audio. */
  mic?: boolean
}

// Live view satu meja via WHEP. Putus/sambung ulang di sini tidak
// memengaruhi rekaman (rekaman berjalan di server).
export default function LiveView({ path, title, mic = true }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [state, setState] = useState<WhepState>('connecting')
  const [detail, setDetail] = useState<string | undefined>()
  const [audioTrack, setAudioTrack] = useState<MediaStreamTrack | null>(null)

  useEffect(() => {
    const conn = startWhep({
      url: `/live/${encodeURIComponent(path)}/whep`,
      locationPrefix: '/live',
      // MediaMTX menanyakan izin baca ke FastAPI (C6): token berumur pendek diambil
      // ulang setiap kali menyambung, sehingga reconnect tetap jalan setelah token lama habis.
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

  return (
    <figure className="liveview">
      <div className="liveview-frame">
        <video ref={videoRef} autoPlay playsInline muted />
        <span className={`badge ${state === 'playing' ? 'badge-ok' : 'badge-warn'}`}>
          {STATE_LABEL[state]}
        </span>
      </div>
      <figcaption>
        <strong>{title}</strong>
        {state !== 'playing' && detail && <span className="muted"> — {detail}</span>}
        {mic && <MicMeter track={state === 'playing' ? audioTrack : null} />}
      </figcaption>
    </figure>
  )
}
