import { useEffect, useRef, type ReactNode } from 'react'

interface Props {
  /** Baris kecil di atas judul, mis. "Sesi 1 → sesi 2". */
  kicker?: string
  title: string
  children?: ReactNode
  confirmLabel: string
  /** Aksi berisiko (hentikan/batalkan) memakai tombol merah. */
  danger?: boolean
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}

// Dialog konfirmasi aksi berisiko (redesign 30/11), pengganti window.confirm: isi jelas (siapa pindah ke mana),
// tombol Batal selalu ada, Escape = batal, fokus awal di Batal agar Enter tidak langsung mengeksekusi.
export default function ConfirmDialog({ kicker, title, children, confirmLabel, danger, busy, onConfirm, onCancel }: Props) {
  const cancelRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    cancelRef.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onCancel()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onCancel])

  return (
    <div className="scrim" onClick={onCancel}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="confirm-title" onClick={(e) => e.stopPropagation()}>
        <div className="sheet-head">
          {kicker && <span className="mono">{kicker}</span>}
          <h3 id="confirm-title">{title}</h3>
        </div>
        <div className="sheet-body">
          {children}
          <div className="sheet-actions">
            <button ref={cancelRef} className="secondary" onClick={onCancel} disabled={busy}>
              Batal
            </button>
            <button className={danger ? 'danger solid' : ''} onClick={onConfirm} disabled={busy}>
              {busy ? 'Memproses…' : confirmLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
