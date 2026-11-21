import { apiGet, type ServerTime } from './api'

export interface ClockSample {
  offsetMs: number // jam server - jam lokal
  rttMs: number
}

// Satu sampel sinkronisasi jam ala NTP (arsitektur §7):
//   offset = ((t1 - t0) + (t2 - t3)) / 2,  RTT = (t3 - t0) - (t2 - t1)
export async function sampleClock(): Promise<ClockSample> {
  const t0 = Date.now()
  const { t1, t2 } = await apiGet<ServerTime>('/api/time')
  const t3 = Date.now()
  return {
    offsetMs: (t1 - t0 + (t2 - t3)) / 2,
    rttMs: t3 - t0 - (t2 - t1),
  }
}

// Ambil beberapa sampel dan pilih RTT terkecil (prinsip clock filter NTP).
export async function estimateClock(samples = 5): Promise<ClockSample> {
  let best: ClockSample | null = null
  for (let i = 0; i < samples; i++) {
    const s = await sampleClock()
    if (!best || s.rttMs < best.rttMs) best = s
  }
  return best!
}
