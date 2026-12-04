import { Check, Copy, QrCode as QrIcon, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost, type TabletRow } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { deviceOrigin } from '../lib/urls'
import ConfirmDialog from './ConfirmDialog'
import QrCode from './QrCode'
import { Button, Card, Notice, Pill } from './ui'

interface IssuedLink {
  station: string
  label: string
  tablet_url_path: string
  expires_at: string
}

/** Tablet meja ini sudah membuka tautan YANG BARU dibuat: baris dari server harus tautan yang sama (masa berlaku
 *  sama; data polling lama masih milik tautan sebelumnya) dan last_seen_at lebih baru dari link_created_at. */
function scanned(row: TabletRow | undefined, link: IssuedLink): boolean {
  if (!row?.last_seen_at || !row.link_created_at || !row.link_expires_at) return false
  if (Math.abs(Date.parse(row.link_expires_at) - Date.parse(link.expires_at)) > 1000) return false
  return Date.parse(row.last_seen_at) > Date.parse(row.link_created_at)
}

function TabletStatus({ row, timeZone }: { row: TabletRow; timeZone: string }) {
  if (row.online) return <Pill tone="ok">Terhubung</Pill>
  if (row.last_seen_at)
    return (
      <Pill tone="neutral" mark={false}>
        Terakhir {formatDateTime(row.last_seen_at, timeZone)}
      </Pill>
    )
  return (
    <Pill tone="neutral" mark={false}>
      Belum pernah terhubung
    </Pill>
  )
}

function CopyField({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard butuh HTTPS/izin; teks tetap bisa diseleksi manual */
    }
  }
  return (
    <div className="flex w-full max-w-[420px] items-center gap-2">
      <input
        readOnly
        value={value}
        onFocus={(e) => e.target.select()}
        aria-label="Tautan tablet"
        className="h-10 min-w-0 flex-1 rounded-[var(--radius-control)] border border-line-strong bg-sunken px-3 text-center text-[13px]"
      />
      <Button size="icon" onClick={copy} aria-label="Salin tautan" className="shrink-0">
        {copied ? <Check size={18} strokeWidth={1.75} /> : <Copy size={18} strokeWidth={1.75} />}
      </Button>
    </div>
  )
}

function DeskTablet({
  row,
  issued,
  timeZone,
  onIssue,
  onClose,
}: {
  row: TabletRow
  issued: IssuedLink | null
  timeZone: string
  onIssue: () => void
  onClose: () => void
}) {
  const url = issued ? `${deviceOrigin()}${issued.tablet_url_path}` : null
  return (
    <Card title={<span className="font-display text-xl">{row.label}</span>} actions={<TabletStatus row={row} timeZone={timeZone} />}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-[15px]">
        <dt className="text-muted">Penghuni sekarang</dt>
        <dd className="m-0">
          {row.occupant ? (
            <>
              <code>{row.occupant.subject_id}</code> <span className="text-muted">· sesi {row.occupant.seq}</span>
            </>
          ) : (
            <span className="text-muted">Menunggu sesi</span>
          )}
        </dd>
        <dt className="text-muted">Tautan</dt>
        <dd className="m-0">
          {row.has_link ? (
            <span className="tabular">Aktif s.d. {formatDateTime(row.link_expires_at, timeZone)}</span>
          ) : row.link_expired ? (
            <span className="font-semibold text-warn">Kedaluwarsa</span>
          ) : (
            <span className="text-muted">Belum ada</span>
          )}
        </dd>
      </dl>

      {url && issued ? (
        <div className="mt-5 flex flex-col items-center gap-3 rounded-[10px] border border-line bg-sunken px-4 py-5 text-center animate-enter">
          <p className="text-sm text-muted">Pindai dengan kamera tablet {row.label}. Hanya tampil sekali.</p>
          <QrCode text={url} size={220} />
          <CopyField value={url} />
          <p className="text-[13px] text-muted">Berlaku s.d. {formatDateTime(issued.expires_at, timeZone)}. Tertutup otomatis begitu tablet terhubung.</p>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Tutup QR
          </Button>
        </div>
      ) : (
        <div className="mt-5 flex justify-end">
          <Button variant={row.has_link ? 'secondary' : 'primary'} onClick={onIssue}>
            {row.has_link ? <RefreshCw size={16} strokeWidth={1.75} /> : <QrIcon size={16} strokeWidth={1.75} />}
            {row.has_link ? 'Buat ulang tautan' : 'Buat tautan'}
          </Button>
        </div>
      )}
    </Card>
  )
}

// Tautan tablet per meja (redesign 4/12). QR per meja berdiri sendiri dan tertutup otomatis ketika tablet meja itu
// sudah membuka tautannya (dari polling 5 dtk); meja lain tidak terpengaruh. Tautan cukup dibuka sekali per tablet.
export default function TabletLinks({ timeZone }: { timeZone: string }) {
  const [rows, setRows] = useState<TabletRow[] | null>(null)
  const [issued, setIssued] = useState<Record<string, IssuedLink>>({})
  const [justConnected, setJustConnected] = useState<Record<string, boolean>>({})
  const [confirm, setConfirm] = useState<TabletRow | null>(null)
  const [busy, setBusy] = useState(false)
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

  // Tutup QR meja yang tabletnya sudah terhubung lewat tautan baru.
  useEffect(() => {
    if (!rows) return
    const done = Object.entries(issued)
      .filter(([st, link]) => scanned(rows.find((r) => r.station === st), link))
      .map(([st]) => st)
    if (!done.length) return
    setIssued((cur) => Object.fromEntries(Object.entries(cur).filter(([st]) => !done.includes(st))))
    setJustConnected((cur) => ({ ...cur, ...Object.fromEntries(done.map((st) => [st, true])) }))
  }, [rows, issued])

  async function issue(row: TabletRow) {
    setBusy(true)
    try {
      const link = await apiPost<IssuedLink>(`/api/admin/stations/${row.station}/tablet-link`)
      setIssued((cur) => ({ ...cur, [row.station]: link }))
      setJustConnected((cur) => ({ ...cur, [row.station]: false }))
      setConfirm(null)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="flex flex-col gap-4">
      <header>
        <h2 className="text-lg font-semibold">Tablet per meja</h2>
        <p className="text-sm text-muted">Tablet tetap di meja; penghuninya mengikuti sesi. Tautan cukup dibuka sekali di tablet itu.</p>
      </header>
      {error && <Notice tone="bad">{error}</Notice>}
      {!rows && !error && <p className="text-muted">Memuat…</p>}
      <div className="grid gap-6 lg:grid-cols-2">
        {rows?.map((r) => (
          <div key={r.station} className="flex flex-col gap-3">
            <DeskTablet
              row={r}
              issued={issued[r.station] ?? null}
              timeZone={timeZone}
              onIssue={() => (r.has_link ? setConfirm(r) : issue(r))}
              onClose={() => setIssued(({ [r.station]: _closed, ...rest }) => rest)}
            />
            {justConnected[r.station] && <Notice tone="ok">Tablet {r.label} sudah terhubung; QR ditutup.</Notice>}
          </div>
        ))}
      </div>
      {confirm && (
        <ConfirmDialog
          title={`Buat tautan baru untuk ${confirm.label}?`}
          confirmLabel="Buat tautan baru"
          busy={busy}
          onConfirm={() => issue(confirm)}
          onCancel={() => setConfirm(null)}
        >
          <p>Tautan lama di tablet itu berhenti berlaku, jadi tablet harus memindai QR yang baru.</p>
        </ConfirmDialog>
      )}
    </section>
  )
}
