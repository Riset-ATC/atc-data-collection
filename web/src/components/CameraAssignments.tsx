import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPut, type CameraStatus, type StationStatus } from '../lib/api'

// Kamera per meja (C9; kamera atas 28/11: satu baris per kamera, wajah + atas per meja).
// Kamera tercolok di SERVER, jadi daftarnya dibaca server (/dev/v4l/by-path),
// bukan dari browser. Yang dipilih hanya perangkatnya; mode (±480p 16:9, 30 fps) tetap di server.
// Setelah disimpan, kamera meja itu tersambung ulang dalam beberapa detik; cek lewat live view Monitor.
export default function CameraAssignments({ stations }: { stations: StationStatus[] | null }) {
  const [data, setData] = useState<CameraStatus | null>(null)
  const [choice, setChoice] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const d = await apiGet<CameraStatus>('/api/admin/cameras')
      setData(d)
      setChoice(Object.fromEntries(d.stations.map((s) => [s.station, s.device ?? ''])))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function save(station: string, label: string) {
    setBusy(station)
    setMessage(null)
    try {
      const d = await apiPut<CameraStatus>(`/api/admin/cameras/${station}`, { device: choice[station] || null })
      setData(d)
      setMessage(`Kamera ${label} disimpan. Kamera tersambung ulang dalam beberapa detik — cek live view di Monitor.`)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(null)
    }
  }

  // Status stream per path MediaMTX (kamera wajah = meja1, kamera atas = meja1_atas).
  const streams = new Map<string, StationStatus['stream']>()
  for (const st of stations ?? []) {
    streams.set(st.name, st.stream)
    if (st.top) streams.set(st.top.path, st.top.stream)
  }

  const deviceLabel = (path: string) => {
    const d = data?.devices.find((x) => x.path === path)
    return d ? `${d.name} — port USB ${d.usb_port}` : path
  }

  return (
    <section className="card">
      <div className="row">
        <h2>Kamera per meja</h2>
        <span className="spacer" />
        <button className="link" onClick={load}>
          Muat ulang daftar
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      {message && <p className="ok small">{message}</p>}
      {data && !data.supported && (
        <p className="muted">Daftar kamera hanya tersedia di server Linux (/dev/v4l/by-path). Mode pengembangan memakai kamera virtual.</p>
      )}
      {data?.supported && (
        <>
          {data.locked_by_shift && (
            <p className="warn small">Shift {data.locked_by_shift} sedang merekam: kamera tidak bisa diganti sampai shift selesai.</p>
          )}
          {data.devices.length === 0 && <p className="warn">Tidak ada kamera terdeteksi. Pastikan kamera tercolok, lalu muat ulang.</p>}
          <table className="table">
            <thead>
              <tr>
                <th>Meja · kamera</th>
                <th>Kamera</th>
                <th>Stream</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.stations.map((s) => {
                const stream = streams.get(s.station)
                const changed = (choice[s.station] ?? '') !== (s.device ?? '')
                return (
                  <tr key={s.station}>
                    <td>
                      {s.label}
                      {s.camera === 'atas' && <div className="muted small">opsional, tanpa audio</div>}
                    </td>
                    <td>
                      <select
                        value={choice[s.station] ?? ''}
                        disabled={!!data.locked_by_shift || busy !== null}
                        onChange={(e) => setChoice({ ...choice, [s.station]: e.target.value })}
                      >
                        <option value="">— belum dipilih —</option>
                        {data.devices.map((d) => {
                          const usedBy = data.stations.find((o) => o.station !== s.station && o.device === d.path)
                          return (
                            <option key={d.path} value={d.path} disabled={!!usedBy}>
                              {d.name} — port USB {d.usb_port}
                              {usedBy ? ` (dipakai ${usedBy.label})` : ''}
                            </option>
                          )
                        })}
                        {s.device && !s.device_detected && <option value={s.device}>{s.device} (tidak terdeteksi)</option>}
                      </select>
                      {s.device && !s.device_detected && <div className="warn small">Kamera terpilih tidak terdeteksi — tercabut?</div>}
                      {s.device && s.device_detected && !changed && <div className="muted small">{deviceLabel(s.device)}</div>}
                    </td>
                    <td className={stream?.available ? 'ok' : 'muted'}>
                      {stream ? (stream.available ? 'tersedia' : 'tidak ada') : '—'}
                      {stream?.available && stream.tracks && stream.tracks.length > 0 && (
                        <div className="muted small">{stream.tracks.map((tr) => tr.codec ?? '?').join(' + ')}</div>
                      )}
                    </td>
                    <td>
                      <button onClick={() => save(s.station, s.label)} disabled={!changed || !!data.locked_by_shift || busy !== null}>
                        Simpan
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="muted small">
            Port USB menentukan identitas kamera: beri label fisik "Meja 1 Wajah", "Meja 1 Atas", dst. pada port yang dipakai,
            karena dua kamera identik hanya bisa dibedakan dari port-nya. Maksimal 2 kamera per controller USB (lihat
            panduan deploy).
          </p>
        </>
      )}
    </section>
  )
}
