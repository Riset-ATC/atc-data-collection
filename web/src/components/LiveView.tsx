import { useEffect, useRef, useState } from 'react'
import { startWhep, type WhepState } from '../lib/whep'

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
}

// Live view satu meja via WHEP. Putus/sambung ulang di sini tidak
// memengaruhi rekaman (rekaman berjalan di server).
export default function LiveView({ path, title }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [state, setState] = useState<WhepState>('connecting')
  const [detail, setDetail] = useState<string | undefined>()

  useEffect(() => {
    const conn = startWhep({
      url: `/live/${encodeURIComponent(path)}/whep`,
      locationPrefix: '/live',
      onStream: (stream) => {
        if (videoRef.current) videoRef.current.srcObject = stream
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
      </figcaption>
    </figure>
  )
}
