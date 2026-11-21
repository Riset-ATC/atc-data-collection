import { useEffect, useRef, useState } from 'react'
import { apiGet, type ShiftEvent } from '../lib/api'
import { eventLabel, isAlert } from '../lib/events'
import { formatDateTime } from '../lib/format'

const MAX_EVENTS = 50
const POLL_MS = 2000

// Panel event terbaru (arsitektur §16): sumbernya event log server, jadi tetap ada setelah refresh.
// Polling memakai after_id sehingga hanya event baru yang diambil.
export default function EventPanel({ timeZone }: { timeZone: string }) {
  const [events, setEvents] = useState<ShiftEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const lastId = useRef<number | null>(null)

  useEffect(() => {
    let cancelled = false
    async function poll() {
      try {
        const query = lastId.current == null ? `?limit=${MAX_EVENTS}` : `?after_id=${lastId.current}`
        const fresh = await apiGet<ShiftEvent[]>(`/api/admin/events${query}`)
        if (cancelled) return
        if (fresh.length > 0) {
          lastId.current = fresh[fresh.length - 1].id
          setEvents((prev) => [...fresh.slice().reverse(), ...prev].slice(0, MAX_EVENTS))
        }
        setError(null)
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      }
    }
    poll()
    const timer = setInterval(poll, POLL_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [])

  return (
    <section className="card">
      <h2>Event terbaru</h2>
      {error && <p className="error small">{error}</p>}
      {events.length === 0 && !error && <p className="muted">Belum ada event.</p>}
      {events.length > 0 && (
        <ul className="events">
          {events.map((e) => (
            <li key={e.id} className={isAlert(e) ? 'alert' : undefined}>
              <span className="mono small muted">{formatDateTime(e.server_ts, timeZone)}</span>
              {e.station && <span className="tag-station">{e.station}</span>}
              <span>{eventLabel(e)}</span>
              {e.shift_id && <span className="mono small muted">{e.shift_id}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
