import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost } from '../lib/api'
import { formatDateTime } from '../lib/format'

interface TabletRow {
  station: string
  label: string
  has_link: boolean
  link_expired: boolean
  link_expires_at: string | null
  last_seen_at: string | null
  online: boolean
  occupant: { shift_id: string; seq: number; subject_id: string } | null
}

interface IssuedLink {
  station: string
  label: string
  tablet_url_path: string
  expires_at: string
}

// Tautan tablet per meja (K1). Tablet tetap di meja; penghuninya dihitung server dari penugasan shift,
// jadi tautan cukup dibuka SEKALI di tablet fisik meja itu. Tampilan lengkap menyusul di K3.
export default function TabletLinks({ timeZone }: { timeZone: string }) {
  const [rows, setRows] = useState<TabletRow[] | null>(null)
  const [issued, setIssued] = useState<IssuedLink | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setRows(await apiGet<TabletRow[]>('/api/admin/tablets'))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  useEffect(() => {
    load()
    const poll = setInterval(load, 5000)
    return () => clearInterval(poll)
  }, [load])

  async function issue(row: TabletRow) {
    if (row.has_link && !window.confirm(`Buat tautan baru untuk ${row.label}? Tautan lama di tablet itu berhenti berlaku.`))
      return
    try {
      setIssued(await apiPost<IssuedLink>(`/api/admin/stations/${row.station}/tablet-link`))
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <section className="card">
      <h2>Tablet per meja</h2>
      {error && <p className="error">{error}</p>}
      {issued && (
        <div className="handover">
          <div>
            <strong>Tautan tablet {issued.label}</strong> (hanya ditampilkan sekali, berlaku sampai{' '}
            {formatDateTime(issued.expires_at, timeZone)}). Buka di tablet fisik meja itu:
            <input className="mono wide" readOnly value={`${window.location.origin}${issued.tablet_url_path}`} onFocus={(e) => e.target.select()} />
          </div>
          <button className="link" onClick={() => setIssued(null)}>
            Tutup
          </button>
        </div>
      )}
      {rows && (
        <table className="table">
          <thead>
            <tr>
              <th>Meja</th>
              <th>Tautan</th>
              <th>Tablet</th>
              <th>Penghuni sekarang</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.station}>
                <td>{r.label}</td>
                <td>
                  {r.has_link ? `aktif s.d. ${formatDateTime(r.link_expires_at, timeZone)}` : r.link_expired ? <span className="warn">kedaluwarsa</span> : <span className="muted">belum ada</span>}
                </td>
                <td className={r.online ? 'ok' : 'muted'}>
                  {r.online ? 'online' : r.last_seen_at ? `terakhir ${formatDateTime(r.last_seen_at, timeZone)}` : 'belum pernah'}
                </td>
                <td>{r.occupant ? <span className="mono">{r.occupant.subject_id}</span> : <span className="muted">— (menunggu sesi)</span>}{r.occupant && <span className="muted"> sesi {r.occupant.seq}</span>}</td>
                <td>
                  <button onClick={() => issue(r)}>{r.has_link ? 'Buat ulang tautan' : 'Buat tautan'}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
