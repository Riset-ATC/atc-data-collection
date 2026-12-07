import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { apiPost, errorText, type Shift } from '../lib/api'
import { formatElapsed, SHIFT_STATUS_LABEL } from '../lib/format'
import ConfirmDialog from './ConfirmDialog'
import { Button, cx, Notice, Pill } from './ui'

interface Props {
  shift: Shift
  serverNow: number
  /** Dipanggil setelah aksi (berhasil atau gagal) agar state dibaca ulang dari server. */
  onChanged: () => void | Promise<void>
  /** Judul shift menjadi tautan ke halaman detail (dipakai di Rekaman). */
  linkToDetail?: boolean
  /** Alasan tombol Mulai dinonaktifkan (prasyarat di Rekaman), bila ada. */
  startBlockedReason?: string | null
}

type Action = 'start' | 'stop' | 'cancel' | 'next-session'

function subjectName(a: Shift['assignments'][number]): string {
  return a.subject_note || a.subject_id
}

/** Nilai panjang (label shift, nama operator) mengecil dan boleh 2 baris, bukan terpotong "…". */
function Tile({
  label,
  value,
  tone,
  long,
  live,
  marker,
  footer,
}: {
  label: string
  value: ReactNode
  tone?: 'warn'
  long?: boolean
  /** Shift sedang merekam: bidang putih bergaris tipis, bukan abu-abu. */
  live?: boolean
  /** Titik di depan label: `rec` berdenyut merah, `hold` diam (shift sedang dihentikan). */
  marker?: 'rec' | 'hold'
  footer?: ReactNode
}) {
  return (
    <div
      className={cx(
        'flex min-w-0 flex-col justify-center rounded-[10px] px-5 py-4 transition-colors duration-300',
        live ? 'bg-surface ring-1 ring-line ring-inset' : 'bg-sunken',
      )}
    >
      <span className="flex items-center gap-2 text-[15px] text-muted">
        {marker && (
          <span
            aria-hidden="true"
            className={cx('size-2 shrink-0 rounded-full', marker === 'rec' ? 'bg-bad motion-safe:animate-live' : 'bg-warn')}
          />
        )}
        {label}
      </span>
      <span
        className={cx(
          'tabular font-display font-semibold',
          long ? 'line-clamp-2 break-words text-[19px] leading-snug' : 'truncate text-[26px] leading-tight',
          tone === 'warn' && 'text-warn',
        )}
      >
        {value}
      </span>
      {footer && <div className="mt-2.5">{footer}</div>}
    </div>
  )
}

/** Bar tipis progres waktu; penuh dan berwarna peringatan bila melewati batas. */
function Progress({ fraction, tone }: { fraction: number; tone?: 'warn' }) {
  const pct = Math.min(1, Math.max(0, fraction)) * 100
  return (
    <div aria-hidden="true" className="h-1 overflow-hidden rounded-full bg-line">
      <div
        className={cx('h-full rounded-full transition-[width] duration-1000 ease-linear', tone === 'warn' ? 'bg-warn' : 'bg-action')}
        style={{ width: `${pct}%` }}
      />
    </div>
  )
}

/** Satu titik per sesi; sesi yang sedang berjalan paling tegas. */
function SessionPips({ seq }: { seq: number }) {
  const shown = Math.min(seq, 12)
  return (
    <div aria-hidden="true" className="flex items-center gap-1.5">
      {Array.from({ length: shown }, (_, i) => (
        <span key={i} className={cx('h-1 rounded-full', i === shown - 1 ? 'w-5 bg-action' : 'w-2.5 bg-line-strong/60')} />
      ))}
    </div>
  )
}

// Ringkasan shift dan aksi Mulai / Ganti sesi / Hentikan
export default function ShiftControls({ shift, serverNow, onChanged, linkToDetail, startBlockedReason }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<Action | null>(null)

  async function act(action: Action, body?: unknown) {
    setBusy(true)
    setError(null)
    try {
      await apiPost<Shift>(`/api/admin/shifts/${shift.shift_id}/${action}`, body)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
      setConfirm(null)
      await onChanged()
    }
  }

  const seq = shift.current_seq
  const running = seq == null ? [] : shift.assignments.filter((a) => a.seq === seq)
  const sessionStart = shift.current_session_started_at
  const sessionMs = sessionStart ? serverNow - new Date(sessionStart).getTime() : 0
  const longSession = sessionStart != null && sessionMs >= shift.session_duration_min * 60_000
  const canChange = shift.status === 'recording' && Boolean(shift.first_segment_at) && seq != null && running.length === 2
  const recording = shift.status === 'recording'
  const planned = shift.assignments.filter((a) => a.seq === (shift.current_seq ?? shift.sessions_per_shift))
  const label = linkToDetail ? (
    <Link to={`/admin/shift/${shift.shift_id}`} className="text-ink no-underline hover:underline">
      {shift.label}
    </Link>
  ) : (
    shift.label
  )

  return (
    <section className="rounded-[var(--radius-card)] bg-surface shadow-card p-3">
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-[repeat(4,minmax(0,1fr))_minmax(200px,auto)]">
        {recording || shift.status === 'stopping' ? (
          <>
            <Tile label="Shift Aktif" value={label} long={shift.label.length > 9} live marker={recording ? 'rec' : 'hold'} />
            <Tile label="Sesi Aktif" value={seq != null ? `Sesi ${seq}` : '—'} live footer={seq != null && <SessionPips seq={seq} />} />
            <Tile
              label="Sesi Berjalan"
              value={shift.first_segment_at ? formatElapsed(sessionStart, serverNow) : '—'}
              tone={longSession ? 'warn' : undefined}
              live
              footer={
                sessionStart && <Progress fraction={sessionMs / (shift.session_duration_min * 60_000)} tone={longSession ? 'warn' : undefined} />
              }
            />
            <Tile
              label="Total Waktu"
              value={shift.first_segment_at ? formatElapsed(shift.first_segment_at, serverNow) : '—'}
              live
              footer={
                shift.first_segment_at &&
                shift.max_duration_min && (
                  <Progress fraction={(serverNow - new Date(shift.first_segment_at).getTime()) / (shift.max_duration_min * 60_000)} />
                )
              }
            />
          </>
        ) : (
          <>
            <Tile label="Shift" value={label} long={shift.label.length > 9} />
            <Tile label="Status" value={SHIFT_STATUS_LABEL[shift.status] ?? shift.status} />
            {planned.slice(0, 2).map((a) => (
              <Tile key={a.station} label={a.station_label} value={subjectName(a)} long={subjectName(a).length > 11} />
            ))}
          </>
        )}
        <div className="col-span-2 flex flex-wrap justify-end gap-2 xl:col-span-1 xl:flex-col xl:flex-nowrap xl:justify-center">
          {shift.status === 'prepared' && (
            <>
              <Button variant="primary" size="lg" onClick={() => act('start')} disabled={busy || Boolean(startBlockedReason)} title={startBlockedReason ?? undefined}>
                {busy ? 'Memproses…' : 'Mulai shift'}
              </Button>
              <Button variant="danger" onClick={() => setConfirm('cancel')} disabled={busy}>
                Batalkan
              </Button>
            </>
          )}
          {recording && (
            <>
              <Button
                variant="primary"
                size="lg"
                onClick={() => setConfirm('next-session')}
                disabled={busy || !canChange}
                title={canChange ? undefined : 'Tunggu sesi 1 benar-benar mulai (segmen pertama)'}
              >
                {seq != null ? `Ganti ke sesi ${seq + 1}` : 'Ganti sesi'}
              </Button>
              <Button variant="danger" size="lg" onClick={() => setConfirm('stop')} disabled={busy}>
                Hentikan Shift
              </Button>
            </>
          )}
          {shift.status === 'stopping' && <Pill tone="warn">Menghentikan…</Pill>}
        </div>
      </div>

      <div className="flex flex-col gap-2 empty:hidden [&:not(:empty)]:mt-3">
        {shift.test_mode && linkToDetail && (
          <div>
            <Pill tone="warn" mark={false}>
              Mode uji
            </Pill>
          </div>
        )}
        {shift.status === 'prepared' && startBlockedReason && <Notice tone="warn">{startBlockedReason}</Notice>}
        {recording && !shift.first_segment_at && <Notice tone="warn">Menunggu segmen pertama…</Notice>}
        {recording && longSession && (
          <Notice tone="warn">
            Sesi {seq} sudah {shift.session_duration_min} menit.
          </Notice>
        )}
        {shift.status === 'stopping' && <Notice tone="info">Menghentikan rekaman…</Notice>}
        {shift.error_message && <Notice tone="bad">{shift.error_message}</Notice>}
        {error && <Notice tone="bad">{error}</Notice>}
      </div>

      {confirm === 'next-session' && seq != null && (
        <ConfirmDialog
          kicker={`Sesi ${seq} → sesi ${seq + 1}`}
          title="Tukar operator sekarang?"
          confirmLabel={`Ya, mulai sesi ${seq + 1}`}
          busy={busy}
          onCancel={() => setConfirm(null)}
          onConfirm={() => act('next-session', { expected_seq: seq })}
        >
          <p>Sesi {seq} berakhir sekarang. Rekaman tetap berjalan dan dipotong di titik ini; tablet tiap meja menampilkan kuesioner awal untuk operator barunya.</p>
          <ul className="divide-y divide-line rounded-[10px] border border-line">
            {running.map((a) => {
              const other = running.find((b) => b.station !== a.station)!
              return (
                <li key={a.station} className="grid grid-cols-[88px_1fr_auto_1fr] items-center gap-2 px-4 py-2.5 text-sm">
                  <span className="text-muted">{a.station_label}</span>
                  <span className="truncate">{subjectName(a)}</span>
                  <span aria-hidden="true" className="text-muted">→</span>
                  <strong className="truncate">{subjectName(other)}</strong>
                </li>
              )
            })}
          </ul>
        </ConfirmDialog>
      )}
      {confirm === 'stop' && (
        <ConfirmDialog
          title={`Hentikan shift "${shift.label}"?`}
          confirmLabel="Ya, hentikan rekaman"
          danger
          busy={busy}
          onCancel={() => setConfirm(null)}
          onConfirm={() => act('stop')}
        >
          <p>Rekaman semua kamera berhenti sekarang dan sesi yang berjalan ikut berakhir. Shift tidak bisa dilanjutkan.</p>
        </ConfirmDialog>
      )}
      {confirm === 'cancel' && (
        <ConfirmDialog
          title={`Batalkan shift "${shift.label}"?`}
          confirmLabel="Ya, batalkan"
          danger
          busy={busy}
          onCancel={() => setConfirm(null)}
          onConfirm={() => act('cancel')}
        >
          <p>Shift belum merekam apa pun. Partisipannya bisa dipakai shift lain.</p>
        </ConfirmDialog>
      )}
    </section>
  )
}
