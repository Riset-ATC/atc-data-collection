// Klien WHEP minimal (arsitektur §17.1): RTCPeerConnection + fetch SDP.
// Mode non-trickle: tunggu pengumpulan ICE selesai, lalu kirim satu offer.
// Live view hanya untuk memantau — tidak memengaruhi rekaman di server.

export type WhepState = 'connecting' | 'playing' | 'reconnecting' | 'error' | 'closed'

export interface WhepOptions {
  /** URL endpoint WHEP, mis. "/live/meja1/whep" (lewat proxy/Caddy). */
  url: string
  /** Prefix yang ditambahkan ke header Location relatif (mis. "/live"). */
  locationPrefix?: string
  /** Header tambahan, mis. Authorization Bearer token live view (C6). */
  headers?: () => Promise<Record<string, string>> | Record<string, string>
  onStream: (stream: MediaStream) => void
  /** Track audio (mic kamera) bila path punya audio. Hanya untuk diukur; tidak diputar. */
  onAudio?: (track: MediaStreamTrack) => void
  onState?: (state: WhepState, detail?: string) => void
  /** Jeda sebelum mencoba lagi setelah gagal/putus (ms). */
  retryDelayMs?: number
}

const ICE_GATHER_TIMEOUT_MS = 2000

function waitIceGathering(pc: RTCPeerConnection): Promise<void> {
  if (pc.iceGatheringState === 'complete') return Promise.resolve()
  return new Promise((resolve) => {
    const done = () => {
      pc.removeEventListener('icegatheringstatechange', check)
      clearTimeout(timer)
      resolve()
    }
    const check = () => {
      if (pc.iceGatheringState === 'complete') done()
    }
    const timer = setTimeout(done, ICE_GATHER_TIMEOUT_MS)
    pc.addEventListener('icegatheringstatechange', check)
  })
}

/** Membuat koneksi WHEP yang otomatis tersambung ulang. Panggil `close()` untuk berhenti. */
export function startWhep(opts: WhepOptions): { close: () => void } {
  const retryDelay = opts.retryDelayMs ?? 3000
  let pc: RTCPeerConnection | null = null
  let resourceUrl: string | null = null
  let closed = false
  let retryTimer: ReturnType<typeof setTimeout> | undefined

  const setState = (s: WhepState, detail?: string) => opts.onState?.(s, detail)

  const teardown = () => {
    if (pc) {
      pc.ontrack = null
      pc.onconnectionstatechange = null
      pc.close()
      pc = null
    }
    if (resourceUrl) {
      // Beri tahu server agar sesi pembaca dilepas; kegagalan diabaikan.
      fetch(resourceUrl, { method: 'DELETE' }).catch(() => {})
      resourceUrl = null
    }
  }

  const scheduleRetry = (reason: string) => {
    if (closed) return
    teardown()
    setState('reconnecting', reason)
    clearTimeout(retryTimer)
    retryTimer = setTimeout(connect, retryDelay)
  }

  async function connect() {
    if (closed) return
    setState('connecting')
    try {
      const conn = new RTCPeerConnection()
      pc = conn
      conn.addTransceiver('video', { direction: 'recvonly' })
      // Audio (28/11): diminta juga; bila path tanpa mic, MediaMTX hanya mengirim video.
      conn.addTransceiver('audio', { direction: 'recvonly' })
      conn.ontrack = (ev) => {
        if (ev.track.kind === 'video') opts.onStream(ev.streams[0] ?? new MediaStream([ev.track]))
        if (ev.track.kind === 'audio') opts.onAudio?.(ev.track)
      }
      conn.onconnectionstatechange = () => {
        if (conn !== pc) return
        if (conn.connectionState === 'connected') setState('playing')
        if (conn.connectionState === 'failed' || conn.connectionState === 'disconnected') {
          scheduleRetry(`koneksi ${conn.connectionState}`)
        }
      }

      await conn.setLocalDescription(await conn.createOffer())
      await waitIceGathering(conn)

      const extra = opts.headers ? await opts.headers() : {}
      const res = await fetch(opts.url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/sdp', ...extra },
        body: conn.localDescription!.sdp,
      })
      if (res.status !== 201) {
        const text = (await res.text()).slice(0, 200)
        throw new Error(`WHEP ${res.status}${text ? `: ${text}` : ''}`)
      }
      const location = res.headers.get('Location')
      if (location) {
        resourceUrl = location.startsWith('/') ? `${opts.locationPrefix ?? ''}${location}` : location
      }
      const answer = await res.text()
      if (closed || conn !== pc) return
      await conn.setRemoteDescription({ type: 'answer', sdp: answer })
    } catch (e) {
      scheduleRetry(e instanceof Error ? e.message : String(e))
    }
  }

  connect()

  return {
    close() {
      closed = true
      clearTimeout(retryTimer)
      teardown()
      setState('closed')
    },
  }
}
