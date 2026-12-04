import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost, type PvtAccess } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { deviceOrigin } from '../lib/urls'
import ConfirmDialog from './ConfirmDialog'
import { Button, Card, Notice, Pill } from './ui'

// Kartu Akses PVT (DEC-28). Perangkat apa pun (tablet peneliti, laptop, HP) membuka /pvt/ lalu mengetik kode ini.
// Mengganti kode mencabut SEMUA perangkat yang sudah masuk.
export default function PvtAccessCard({ timeZone }: { timeZone: string }) {
  const [access, setAccess] = useState<PvtAccess | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)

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
    setBusy(true)
    try {
      setAccess(await apiPost<PvtAccess>('/api/admin/pvt-access/code'))
      setError(null)
      setConfirm(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  const pvtUrl = `${deviceOrigin()}/pvt/`
  return (
    <Card
      title="Akses PVT"
      actions={
        access?.code && (
          <Pill tone={access.devices_online ? 'ok' : 'neutral'} mark={access.devices_online > 0}>
            {access.devices_online} online · {access.devices} masuk
          </Pill>
        )
      }
    >
      {error && (
        <div className="mb-4">
          <Notice tone="bad">{error}</Notice>
        </div>
      )}
      <p className="text-[15px]">
        Buka <code>{pvtUrl}</code> di perangkat mana pun, lalu masukkan kode ini.
      </p>
      <p className="mt-1 text-sm text-muted">PVT awal sebelum shift dimulai; PVT akhir setelah shift selesai.</p>
      {access && (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-4">
          {access.code ? (
            <div>
              <span className="tabular block font-display text-[40px] font-semibold leading-none tracking-[0.12em]">{access.code}</span>
              <span className="mt-2 block text-[13px] text-muted">
                Berlaku s.d. {formatDateTime(access.expires_at_utc, timeZone)}
              </span>
            </div>
          ) : (
            <span className="text-muted">{access.expired ? 'Kode sudah kedaluwarsa.' : 'Belum ada kode.'}</span>
          )}
          <Button variant={access.code ? 'secondary' : 'primary'} onClick={() => (access.code ? setConfirm(true) : rotate())} disabled={busy}>
            {access.code ? 'Ganti kode' : 'Buat kode PVT'}
          </Button>
        </div>
      )}
      {confirm && (
        <ConfirmDialog title="Ganti kode PVT?" confirmLabel="Ganti kode" busy={busy} onConfirm={rotate} onCancel={() => setConfirm(false)}>
          <p>Semua perangkat yang sudah masuk dengan kode lama harus memasukkan kode baru.</p>
        </ConfirmDialog>
      )}
    </Card>
  )
}
