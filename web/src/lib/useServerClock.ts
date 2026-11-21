import { useEffect, useState } from 'react'
import { estimateClock } from './time'

/** Jam server (ms epoch) yang berjalan di browser: jam lokal + offset hasil sinkronisasi (§7). */
export function useServerClock(tickMs = 500): { serverNow: number; offsetMs: number | null; rttMs: number | null } {
  const [offsetMs, setOffsetMs] = useState<number | null>(null)
  const [rttMs, setRttMs] = useState<number | null>(null)
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    let cancelled = false
    const sync = () =>
      estimateClock()
        .then((c) => {
          if (!cancelled) {
            setOffsetMs(c.offsetMs)
            setRttMs(c.rttMs)
          }
        })
        .catch(() => {})
    sync()
    const resync = setInterval(sync, 60_000)
    const tick = setInterval(() => setNow(Date.now()), tickMs)
    return () => {
      cancelled = true
      clearInterval(resync)
      clearInterval(tick)
    }
  }, [tickMs])

  return { serverNow: now + (offsetMs ?? 0), offsetMs, rttMs }
}

export function formatClock(epochMs: number, timeZone: string): string {
  return new Intl.DateTimeFormat('id-ID', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(epochMs))
}
