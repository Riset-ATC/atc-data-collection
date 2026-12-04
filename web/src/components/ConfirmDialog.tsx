import * as Dialog from '@radix-ui/react-dialog'
import { type ReactNode } from 'react'
import { Button } from './ui'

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

// Dialog konfirmasi aksi berisiko (Radix, redesign 4/12): fokus terkunci di dialog, Escape/klik luar = batal,
// fokus awal di Batal agar Enter tidak langsung mengeksekusi. Pengganti window.confirm di seluruh dashboard.
export default function ConfirmDialog({ kicker, title, children, confirmLabel, danger, busy, onConfirm, onCancel }: Props) {
  return (
    <Dialog.Root open onOpenChange={(open) => !open && !busy && onCancel()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-ink/40 animate-fade" />
        <Dialog.Content
          className="fixed left-1/2 top-1/2 z-50 w-[min(480px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-[var(--radius-card)] border border-line bg-surface p-6 shadow-[0_20px_60px_rgba(48,52,58,0.25)] animate-enter"
          onOpenAutoFocus={(e) => {
            e.preventDefault()
            ;(e.currentTarget as HTMLElement).querySelector<HTMLButtonElement>('[data-cancel]')?.focus()
          }}
        >
          {kicker && <p className="mb-1 text-sm text-muted">{kicker}</p>}
          <Dialog.Title className="font-display text-xl font-semibold">{title}</Dialog.Title>
          <Dialog.Description asChild>
            <div className="mt-3 space-y-3 text-[15px] text-ink">{children}</div>
          </Dialog.Description>
          <div className="mt-6 flex justify-end gap-3">
            <Button data-cancel onClick={onCancel} disabled={busy}>
              Batal
            </Button>
            <Button variant={danger ? 'destructive' : 'primary'} onClick={onConfirm} disabled={busy}>
              {busy ? 'Memproses…' : confirmLabel}
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
