import { useState } from 'react'
import { Link } from 'react-router'
import { apiPost, type Shift } from '../lib/api'
import { formatCountdown, formatElapsed, SHIFT_STATUS_LABEL } from '../lib/format'
import ConfirmDialog from './ConfirmDialog'

interface Props {
  shift: Shift
  serverNow: number
  /** Dipanggil setelah aksi (berhasil atau gagal) agar state dibaca ulang dari server. */
  onChanged: () => void | Promise<void>
  /** Tampilkan tautan ke halaman detail shift (dipakai di Monitor). */
  linkToDetail?: boolean
  /** Alasan tombol Mulai dinonaktifkan (prasyarat di Monitor), bila ada. */
  startBlockedReason?: string | null
}

type Action = 'start' | 'stop' | 'cancel' | 'next-session'

function subjectName(a: Shift['assignments'][number]): string {
  return a.subject_note || a.subject_id
}

function formatHours(minutes: number): string {
  return minutes % 60 === 0 ? `${minutes / 60} jam` : `${minutes} menit`
}

// Kepala shift (arsitektur §16; redesign 30/11): status, angka utama (sesi, durasi sesi, batas shift),
// Mulai/Hentikan/Batalkan, Ganti sesi (sesi fleksibel 24/11). Aksi berisiko memakai ConfirmDialog.
// Semua aksi lewat API yang sama; tampilan mengikuti state server.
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
      setError(err instanceof Error ? err.message : String(err))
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

  const title = linkToDetail ? <Link to={`/admin/shift/${shift.shift_id}`}>{shift.label}</Link> : shift.label

  return (
    <section className={`shiftbar shiftbar-${shift.status}`}>
      <div className="shiftbar-main">
        <span className={`status status-${shift.status}`}>
          {recording && <span className="dot rec" aria-hidden="true" />}
          {SHIFT_STATUS_LABEL[shift.status] ?? shift.status}
          {shift.test_mode && <span className="tag">Mode uji</span>}
        </span>
        <h1>{title}</h1>
        <p className="sub">
          <span className="mono">{shift.shift_id}</span>
          {recording && shift.auto_stop_at && (
            <>
              {' · '}berhenti otomatis{shift.max_duration_min ? ` setelah ${formatHours(shift.max_duration_min)}` : ''}
            </>
          )}
          {shift.status === 'prepared' && planned.length > 0 && (
            <> · {planned.map((a) => `${a.station_label}: ${subjectName(a)}`).join(' · ')}</>
          )}
        </p>
      </div>

      {recording && (
        <dl className="shiftbar-nums">
          <div>
            <dt>Sesi</dt>
            <dd className="mono">{seq ?? '—'}</dd>
          </div>
          <div>
            <dt>Sesi berjalan</dt>
            <dd className={`mono${longSession ? ' warn' : ''}`}>{shift.first_segment_at ? formatElapsed(sessionStart, serverNow) : '—'}</dd>
          </div>
          <div>
            <dt>Berhenti otomatis</dt>
            <dd className="mono">{shift.first_segment_at ? formatCountdown(shift.auto_stop_at, serverNow) : '—'}</dd>
          </div>
        </dl>
      )}

      <div className="shiftbar-actions">
        {shift.status === 'prepared' && (
          <>
            <button onClick={() => act('start')} disabled={busy || Boolean(startBlockedReason)} title={startBlockedReason ?? undefined}>
              {busy ? 'Memproses…' : 'Mulai shift'}
            </button>
            <button className="danger" onClick={() => setConfirm('cancel')} disabled={busy}>
              Batalkan
            </button>
          </>
        )}
        {recording && (
          <>
            <button
              onClick={() => setConfirm('next-session')}
              disabled={busy || !canChange}
              title={canChange ? undefined : 'Tunggu sesi 1 benar-benar mulai (segmen pertama)'}
            >
              {seq != null ? `Ganti ke sesi ${seq + 1}` : 'Ganti sesi'}
            </button>
            <button className="danger" onClick={() => setConfirm('stop')} disabled={busy}>
              Hentikan shift
            </button>
          </>
        )}
      </div>

      <div className="shiftbar-notes">
        {shift.status === 'prepared' && startBlockedReason && <p className="warn">{startBlockedReason}</p>}
        {recording && !shift.first_segment_at && (
          <p className="warn">Menunggu segmen pertama dari MediaMTX… sesi 1 dan timer belum berjalan.</p>
        )}
        {recording && longSession && (
          <p className="warn">
            Sesi {seq} sudah berjalan ≥ {shift.session_duration_min} menit. Tekan <strong>Ganti sesi</strong> saat kedua
            operator bertukar meja (tidak ada pergantian otomatis).
          </p>
        )}
        {shift.status === 'stopping' && <p className="warn">Menunggu segmen terakhir kedua meja dan menulis manifest…</p>}
        {shift.error_message && <p className="error">{shift.error_message}</p>}
        {error && <p className="error">{error}</p>}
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
          <p>
            Sesi {seq} berakhir sekarang (jam server). Rekaman dipotong di titik ini dan tablet tiap meja langsung menampilkan
            kuesioner awal (baseline) untuk operator barunya.
          </p>
          <div className="swap">
            {running.map((a) => {
              const other = running.find((b) => b.station !== a.station)!
              return (
                <div key={a.station}>
                  <span className="swap-desk">{a.station_label}</span>
                  <span className="swap-from">{subjectName(a)}</span>
                  <span className="swap-arrow" aria-hidden="true">→</span>
                  <span className="swap-to">{subjectName(other)}</span>
                </div>
              )
            })}
          </div>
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
          <p>Rekaman semua kamera berhenti sekarang dan sesi yang berjalan ikut berakhir. Shift tidak bisa dilanjutkan lagi.</p>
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
          <p>Shift belum merekam apa pun. Subjeknya bisa dipakai shift lain.</p>
        </ConfirmDialog>
      )}
    </section>
  )
}
