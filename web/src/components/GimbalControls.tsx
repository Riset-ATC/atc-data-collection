import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { apiDelete, apiGet, apiPost, errorText, type GimbalCamera } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { Button, cx, Notice, Segmented } from './ui'

// Konsol gimbal kamera (OBSBOT) di kartu kamera (24/12): geser pan/tilt/zoom, simpan posisi tetap,
// dan kembalikan ke posisi itu. Server memasang posisi tersimpan otomatis setiap kamera tersambung
// (setelah server mati, kamera dicolok ulang, atau OBSBOT selesai kalibrasi sendiri).

type Step = '1' | '5' | '15'
type MoveBody = { pan_deg?: number; tilt_deg?: number; zoom?: number }
const ZOOM_STEP = 10
const POLL_MS = 5000
// Tombol ditahan: satu langkah langsung, lalu berulang setelah jeda ini selama masih ditekan
const HOLD_DELAY_MS = 400
const HOLD_TICK_MS = 60

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

/**
 * Tombol arah/zoom: klik = satu langkah, tahan = terus bergeser sampai dilepas (mouse, sentuh, atau
 * Enter/Spasi). Setiap langkah adalah permintaan terpisah yang ditunggu sampai selesai, jadi bila
 * koneksi putus gimbal ikut berhenti; tidak ada perintah "gerak terus" yang bisa tertinggal jalan.
 */
function HoldButton({ label, disabled, onStart, onStop, children }: {
  label: string
  disabled: boolean
  onStart: () => void
  onStop: () => void
  children: ReactNode
}) {
  const isKey = (key: string) => key === 'Enter' || key === ' '
  return (
    <Button
      size="icon"
      aria-label={label}
      title={`${label} (tahan untuk terus bergeser)`}
      disabled={disabled}
      className="touch-none select-none"
      onPointerDown={(e) => {
        if (e.button !== 0) return
        e.currentTarget.setPointerCapture(e.pointerId)
        onStart()
      }}
      onPointerUp={onStop}
      onPointerCancel={onStop}
      onLostPointerCapture={onStop}
      onContextMenu={(e) => e.preventDefault()} // tekan lama di layar sentuh tidak membuka menu
      onKeyDown={(e) => {
        if (!isKey(e.key)) return
        e.preventDefault()
        if (!e.repeat) onStart()
      }}
      onKeyUp={(e) => {
        if (isKey(e.key)) onStop()
      }}
      onBlur={onStop}
    >
      {children}
    </Button>
  )
}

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
  const [holding, setHolding] = useState(false)
  const hold = useRef<{ active: boolean } | null>(null)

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

  const stopHold = useCallback(() => {
    if (hold.current) hold.current.active = false
  }, [])

  // Tombol dilepas di luar jendela / tab disembunyikan / kartu hilang: berhenti
  useEffect(() => {
    const onHidden = () => document.visibilityState === 'hidden' && stopHold()
    window.addEventListener('blur', stopHold)
    document.addEventListener('visibilitychange', onHidden)
    return () => {
      window.removeEventListener('blur', stopHold)
      document.removeEventListener('visibilitychange', onHidden)
      stopHold()
    }
  }, [stopHold])

  async function startHold(body: MoveBody) {
    if (hold.current) return // tombol lain masih ditahan
    const h = { active: true }
    hold.current = h
    setHolding(true)
    setMsg(null)
    const url = `/api/admin/gimbal/${path}/move`
    let steps = 0
    try {
      while (h.active) {
        setState(await apiPost<GimbalCamera>(url, { relative: true, record: false, ...body }))
        steps += 1
        await sleep(steps === 1 ? HOLD_DELAY_MS : HOLD_TICK_MS)
      }
    } catch (err) {
      setMsg({ tone: 'bad', text: errorText(err) })
    }
    hold.current = null
    setHolding(false)
    if (steps > 0) {
      // Satu event per tekanan, berisi posisi akhir
      try {
        setState(await apiPost<GimbalCamera>(url, { relative: true }))
      } catch {
        void load()
      }
    }
  }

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
  const dirDisabled = locked || busy
  const holdProps = (label: string, body: MoveBody, disabled = dirDisabled) => ({
    label,
    disabled,
    onStart: () => void startHold(body),
    onStop: stopHold,
  })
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
              <HoldButton {...holdProps(`Atas ${n}°`, { tilt_deg: n })}>▲</HoldButton>
              <span />
              <HoldButton {...holdProps(`Kiri ${n}°`, { pan_deg: n })}>◀</HoldButton>
              <Button
                size="icon"
                aria-label="Tengah (pan 0°, tilt 0°)"
                title="Tengah"
                disabled={dirDisabled || holding}
                onClick={() => act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/center`))}
              >
                ●
              </Button>
              <HoldButton {...holdProps(`Kanan ${n}°`, { pan_deg: -n })}>▶</HoldButton>
              <span />
              <HoldButton {...holdProps(`Bawah ${n}°`, { tilt_deg: -n })}>▼</HoldButton>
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
                  <HoldButton {...holdProps('Perkecil', { zoom: -ZOOM_STEP }, dirDisabled || zoom <= zoomRange.min)}>−</HoldButton>
                  <span className="min-w-[72px] text-center text-sm tabular-nums">zoom {zoom}</span>
                  <HoldButton {...holdProps('Perbesar', { zoom: ZOOM_STEP }, dirDisabled || zoom >= zoomRange.max)}>+</HoldButton>
                </div>
              )}
              {locked ? (
                <p className="text-[13px] text-muted">Terkunci selama shift {state.locked_by_shift} merekam.</p>
              ) : (
                <p className="text-[13px] text-muted">Klik = satu langkah. Tahan = terus bergeser sampai dilepas.</p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={busy || holding}
              onClick={() => act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/preset`),
                'Posisi tersimpan. Gimbal kembali ke posisi ini setiap kamera tersambung lagi.')}
            >
              Simpan posisi ini
            </Button>
            <Button
              size="sm"
              disabled={busy || holding || !preset}
              onClick={() => act(() => apiPost<GimbalCamera>(`/api/admin/gimbal/${path}/restore`), 'Gimbal dikembalikan ke posisi tersimpan.')}
            >
              Kembalikan ke posisi tersimpan
            </Button>
            {preset && (
              <Button
                size="sm"
                variant="ghost"
                disabled={busy || holding}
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
