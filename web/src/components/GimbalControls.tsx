import { useCallback, useEffect, useState } from 'react'
import { apiDelete, apiGet, apiPost, errorText, type GimbalCamera } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { Button, cx, Notice, Segmented } from './ui'

// Konsol gimbal kamera (OBSBOT) di kartu kamera (24/12): geser pan/tilt/zoom, simpan posisi tetap,
// dan kembalikan ke posisi itu. Server memasang posisi tersimpan otomatis setiap kamera tersambung
// (setelah server mati, kamera dicolok ulang, atau OBSBOT selesai kalibrasi sendiri).

type Step = '1' | '5' | '15'
const ZOOM_STEP = 10
const POLL_MS = 5000

function deg(value: number): string {
  return `${Number.isInteger(value) ? value : value.toFixed(1)}°`
}

function positionText(p: { pan_deg: number; tilt_deg: number; zoom: number | null }): string {
  return `pan ${deg(p.pan_deg)} · tilt ${deg(p.tilt_deg)}${p.zoom != null ? ` · zoom ${p.zoom}` : ''}`
}

export default function GimbalControls({ path, deviceKey, tz }: {
  path: string
  /** Perangkat yang dipilih untuk kamera ini; status dimuat ulang bila berubah */
  deviceKey: string | null | undefined
  tz: string
}) {
  const [state, setState] = useState<GimbalCamera | null>(null)
  const [open, setOpen] = useState(false)
  const [step, setStep] = useState<Step>('5')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null)

  const load = useCallback(async () => {
    try {
      setState(await apiGet<GimbalCamera>(`/api/admin/gimbal/${path}`))
    } catch {
      setState(null) // server lama tanpa fitur gimbal, atau sedang tidak bisa dihubungi
    }
  }, [path])

  useEffect(() => {
    void load()
  }, [load, deviceKey])

  // Posisi bisa berubah tanpa tombol ini (pemulihan otomatis), jadi diperbarui selama konsol terbuka
  useEffect(() => {
    if (!open) return
    const id = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(id)
  }, [open, load])

  async function act(action: () => Promise<GimbalCamera>, okText?: string) {
    setBusy(true)
    setMsg(null)
    try {
      setState(await action())
      if (okText) setMsg({ tone: 'ok', text: okText })
    } catch (err) {
      setMsg({ tone: 'bad', text: errorText(err) })
      void load()
    } finally {
      setBusy(false)
    }
  }

  // Disembunyikan hanya bila server jelas menyatakan tidak didukung / kamera tanpa gimbal
  if (!state || state.supported === false || !state.available || !state.position) return null

  const locked = Boolean(state.locked_by_shift)
  const n = Number(step)
  const move = (body: Record<string, number | boolean>) =>
    act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/move`, { relative: true, ...body }))
  const lockTitle = locked ? `Shift ${state.locked_by_shift} sedang merekam: gimbal hanya bisa dikembalikan ke posisi tersimpan` : undefined
  const preset = state.preset
  const zoom = state.position.zoom
  const zoomRange = state.limits?.zoom

  return (
    <section className="mt-3 rounded-[10px] bg-sunken px-4 py-3" aria-label={`Gimbal ${state.name ?? path}`}>
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <h4 className="text-[15px] font-semibold">Gimbal</h4>
          <p className="truncate text-[13px] text-muted">
            {positionText(state.position)}
            {preset ? ' · posisi tersimpan ada' : ' · belum ada posisi tersimpan'}
          </p>
        </div>
        <Button size="sm" variant={open ? 'primary' : 'secondary'} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
          {open ? 'Tutup' : 'Atur gimbal'}
        </Button>
      </div>

      {state.reason && (
        <div className="mt-3">
          <Notice tone="warn">{state.reason}</Notice>
        </div>
      )}

      {open && (
        <div className="mt-3 grid gap-3">
          <div className="flex flex-wrap items-start gap-4">
            {/* Arah mengikuti gambar live view */}
            <div className="grid grid-cols-3 gap-1" role="group" aria-label="Arah gimbal" title={lockTitle}>
              <span />
              <Button size="icon" aria-label={`Atas ${n}°`} disabled={locked || busy} onClick={() => move({ tilt_deg: n })}>▲</Button>
              <span />
              <Button size="icon" aria-label={`Kiri ${n}°`} disabled={locked || busy} onClick={() => move({ pan_deg: n })}>◀</Button>
              <Button
                size="icon"
                aria-label="Tengah (pan 0°, tilt 0°)"
                title="Tengah"
                disabled={locked || busy}
                onClick={() => act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/center`))}
              >
                ●
              </Button>
              <Button size="icon" aria-label={`Kanan ${n}°`} disabled={locked || busy} onClick={() => move({ pan_deg: -n })}>▶</Button>
              <span />
              <Button size="icon" aria-label={`Bawah ${n}°`} disabled={locked || busy} onClick={() => move({ tilt_deg: -n })}>▼</Button>
              <span />
            </div>
            <div className="grid gap-2">
              <Segmented<Step>
                label="Besar langkah"
                value={step}
                onChange={setStep}
                options={[{ value: '1', label: '1°' }, { value: '5', label: '5°' }, { value: '15', label: '15°' }]}
              />
              {zoom != null && zoomRange && (
                <div className="flex items-center gap-2" role="group" aria-label="Zoom">
                  <Button size="sm" aria-label="Perkecil" disabled={locked || busy || zoom <= zoomRange.min} onClick={() => move({ zoom: -ZOOM_STEP })}>−</Button>
                  <span className="min-w-[72px] text-center text-sm tabular-nums">zoom {zoom}</span>
                  <Button size="sm" aria-label="Perbesar" disabled={locked || busy || zoom >= zoomRange.max} onClick={() => move({ zoom: ZOOM_STEP })}>+</Button>
                </div>
              )}
              {locked && <p className="text-[13px] text-muted">Terkunci selama shift {state.locked_by_shift} merekam.</p>}
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={busy}
              onClick={() => act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/preset`),
                'Posisi tersimpan. Gimbal kembali ke posisi ini setiap kamera tersambung lagi.')}
            >
              Simpan posisi ini
            </Button>
            <Button
              size="sm"
              disabled={busy || !preset}
              onClick={() => act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/restore`), 'Gimbal dikembalikan ke posisi tersimpan.')}
            >
              Kembalikan ke posisi tersimpan
            </Button>
            {preset && (
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => act(() => apiDelete<GimbalCamera>(`/api/admin/gimbal/${path}/preset`), 'Posisi tersimpan dihapus.')}
              >
                Hapus posisi tersimpan
              </Button>
            )}
          </div>
          {preset && (
            <p className="text-[13px] text-muted">
              Tersimpan: {positionText(preset)}
              {preset.camera_name ? ` · ${preset.camera_name}` : ''} · {formatDateTime(preset.saved_at, tz)}
            </p>
          )}
          {msg && <p className={cx('text-[13px] font-medium', msg.tone === 'ok' ? 'text-ok' : 'text-bad')}>{msg.text}</p>}
        </div>
      )}
    </section>
  )
}
