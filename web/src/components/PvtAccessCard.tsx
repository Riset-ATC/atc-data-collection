import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost, type PvtAccess } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { deviceOrigin } from '../lib/urls'

// Kartu Akses PVT (DEC-28, dari dashboard peneliti branch kuesioner). Perangkat apa pun (tablet peneliti,
// laptop, HP) membuka /pvt/ lalu mengetik kode ini. Mengganti kode mencabut SEMUA perangkat yang sudah masuk.
export default function PvtAccessCard({ timeZone }: { timeZone: string }) {
  const [access, setAccess] = useState<PvtAccess | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setAccess(await apiGet<PvtAccess>('/api/admin/pvt-access'))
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

  async function rotate() {
    if (
      access?.code &&
      !window.confirm('Buat kode PVT baru? Semua perangkat yang sudah masuk dengan kode lama harus memasukkan kode baru.')
    )
      return
    setBusy(true)
    try {
      setAccess(await apiPost<PvtAccess>('/api/admin/pvt-access/code'))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  const pvtUrl = `${deviceOrigin()}/pvt/`
  return (
    <section className="card">
      <h2>Akses PVT</h2>
      {error && <p className="error">{error}</p>}
      <p className="small">
        Buka <span className="mono">{pvtUrl}</span> di perangkat mana pun (tablet peneliti, laptop, HP), lalu masukkan kode di
        bawah. Beberapa perangkat boleh dipakai bersamaan. PVT sebelum shift hanya bisa dikerjakan selama shift belum dimulai;
        PVT sesudah shift setelah shift selesai.
      </p>
      {access && (
        <div className="row">
          {access.code ? (
            <span className="pvt-code mono">{access.code}</span>
          ) : (
            <span className="muted">{access.expired ? 'Kode sudah kedaluwarsa.' : 'Belum ada kode.'}</span>
          )}
          {access.code && (
            <span className={`pill ${access.devices_online ? 'pill-ok' : ''}`}>
              {access.devices_online} perangkat online · {access.devices} perangkat masuk
            </span>
          )}
          <span className="spacer" />
          <button onClick={rotate} disabled={busy}>
            {access.code ? 'Ganti kode PVT' : 'Buat kode PVT'}
          </button>
        </div>
      )}
      {access?.code && (
        <p className="muted small">
          Dibuat {formatDateTime(access.created_at_utc, timeZone)}, berlaku sampai {formatDateTime(access.expires_at_utc, timeZone)}.
        </p>
      )}
    </section>
  )
}
