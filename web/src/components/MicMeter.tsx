import { useEffect, useRef, useState } from 'react'

// Indikator level mic kamera di live view (28/11). Suara TIDAK diputar: track audio hanya
// dianalisis (WebAudio AnalyserNode tanpa sambungan ke speaker). Karena live view membaca stream
// yang sama dengan yang direkam MediaMTX, bar yang bergerak = suara ikut terekam.

const FLOOR_DB = -60 // batas bawah bar
const CLIP_DB = -1 // puncak di atas ini = terlalu keras (berisiko pecah)
const SILENT_DB = -55 // di bawah ini dianggap sunyi
const SILENT_AFTER_MS = 30_000
const TICK_MS = 100

type MicStatus = 'none' | 'starting' | 'ok' | 'silent' | 'clip' | 'paused'

const LABEL: Record<MicStatus, string> = {
  none: 'Tanpa mic',
  starting: 'Mic…',
  ok: 'Mic aktif',
  silent: 'Mic sunyi > 30 dtk',
  clip: 'Suara terlalu keras',
  paused: 'Klik halaman untuk mengaktifkan meter mic',
}

export default function MicMeter({ track }: { track: MediaStreamTrack | null }) {
  const [level, setLevel] = useState(0) // 0..1
  const [status, setStatus] = useState<MicStatus>('none')
  const audioRef = useRef<HTMLAudioElement>(null)

  useEffect(() => {
    if (!track) {
      setStatus('none')
      setLevel(0)
      return
    }
    setStatus('starting')
    const stream = new MediaStream([track])
    // Chrome hanya mengalirkan audio WebRTC ke WebAudio bila stream terpasang di elemen media
    // (dibisukan, jadi tidak ada suara yang keluar).
    if (audioRef.current) audioRef.current.srcObject = stream
    const ctx = new AudioContext()
    const analyser = ctx.createAnalyser()
    analyser.fftSize = 2048
    ctx.createMediaStreamSource(stream).connect(analyser) // sengaja TIDAK ke ctx.destination
    const buf = new Float32Array(analyser.fftSize)
    let quietSince = performance.now()
    let clipUntil = 0

    const resume = () => void ctx.resume()
    document.addEventListener('click', resume)
    const timer = setInterval(() => {
      if (ctx.state !== 'running') {
        setStatus('paused')
        return
      }
      analyser.getFloatTimeDomainData(buf)
      let sum = 0
      let peak = 0
      for (const v of buf) {
        sum += v * v
        peak = Math.max(peak, Math.abs(v))
      }
      const rmsDb = 20 * Math.log10(Math.sqrt(sum / buf.length) || 1e-9)
      const peakDb = 20 * Math.log10(peak || 1e-9)
      const now = performance.now()
      setLevel(Math.min(1, Math.max(0, (rmsDb - FLOOR_DB) / -FLOOR_DB)))
      if (rmsDb > SILENT_DB) quietSince = now
      if (peakDb > CLIP_DB) clipUntil = now + 2000
      setStatus(now < clipUntil ? 'clip' : now - quietSince > SILENT_AFTER_MS ? 'silent' : 'ok')
    }, TICK_MS)
    void ctx.resume()

    return () => {
      clearInterval(timer)
      document.removeEventListener('click', resume)
      void ctx.close()
      if (audioRef.current) audioRef.current.srcObject = null
    }
  }, [track])

  // Meter batang (Figma): 14 batang terisi sesuai level; warna hijau normal, kuning bila terlalu keras/sunyi.
  const BARS = 14
  const lit = Math.round(level * BARS)
  const color = status === 'clip' ? 'bg-[#f2c14e]' : status === 'silent' ? 'bg-white/40' : 'bg-[#7ee2a0]'
  return (
    <div className="inline-flex items-center gap-2.5 rounded-[6px] bg-black/45 px-2 py-1.5" title="Level mic kamera (suara tidak diputar)">
      <audio ref={audioRef} muted autoPlay />
      <div className="flex h-5 items-end gap-[3px]" aria-hidden="true">
        {Array.from({ length: BARS }, (_, i) => (
          <span key={i} className={`h-full w-[5px] rounded-[2px] ${i < lit ? color : 'bg-white/15'}`} />
        ))}
      </div>
      <span className="text-[12px] font-medium text-white/90">{LABEL[status]}</span>
    </div>
  )
}
