import { useState } from 'react'
import { Link } from 'react-router'
import { apiPost, type Shift } from '../lib/api'
import { formatCountdown, SHIFT_STATUS_LABEL } from '../lib/format'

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

// Kepala shift (arsitektur §16): status, Mulai/Hentikan/Batalkan, hitung mundur,
// dan masa pergantian operator. Semua aksi lewat API; tampilan mengikuti state server.
export default function ShiftControls({ shift, serverNow, onChanged, linkToDetail, startBlockedReason }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function act(action: 'start' | 'stop' | 'cancel' | 'handover-done', confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return
    setBusy(true)
    setError(null)
    try {
      await apiPost<Shift>(`/api/admin/shifts/${shift.shift_id}/${action}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
      await onChanged()
    }
  }

  return (
    <>
      <div className="row">
        <h2>
          {linkToDetail ? <Link to={`/admin/shift/${shift.shift_id}`}>{shift.label}</Link> : shift.label}
        </h2>
        <span className="mono small muted">{shift.shift_id}</span>
        <span className={`status status-${shift.status}`}>{SHIFT_STATUS_LABEL[shift.status] ?? shift.status}</span>
        {shift.test_mode && <span className="tag">MODE UJI</span>}
        <span className="spacer" />
        {shift.status === 'prepared' && (
          <>
            <button
              onClick={() => act('start')}
              disabled={busy || Boolean(startBlockedReason)}
              title={startBlockedReason ?? undefined}
            >
              {busy ? 'Memproses…' : 'Mulai shift'}
            </button>
            <button
              className="danger"
              onClick={() => act('cancel', `Batalkan shift "${shift.label}"? Subjeknya bisa dipakai shift lain.`)}
              disabled={busy}
            >
              Batalkan
            </button>
          </>
        )}
        {shift.status === 'recording' && (
          <button
            className="danger"
            onClick={() => act('stop', `Hentikan rekaman shift "${shift.label}" sekarang, sebelum jadwal auto-stop?`)}
            disabled={busy}
          >
            Hentikan shift
          </button>
        )}
      </div>
      {shift.status === 'prepared' && startBlockedReason && <p className="warn small">{startBlockedReason}</p>}

      {shift.status === 'recording' && (
        <div className="countdown">
          {!shift.first_segment_at ? (
            <span className="warn">Menunggu segmen pertama dari MediaMTX… timer belum berjalan.</span>
          ) : (
            <>
              {shift.phase === 'session_1' && (
                <>
                  <span>Sesi 1 dari {shift.sessions_per_shift}</span>
                  <span>
                    Sesi 1 berakhir dalam <strong className="mono">{formatCountdown(shift.swap_at, serverNow)}</strong>
                  </span>
                </>
              )}
              {shift.phase === 'session_2' && <span>Sesi 2 dari {shift.sessions_per_shift}</span>}
              <span>
                Auto-stop{shift.phase !== 'session_2' && ' (perkiraan)'} dalam{' '}
                <strong className="mono">{formatCountdown(shift.auto_stop_at, serverNow)}</strong>
              </span>
            </>
          )}
        </div>
      )}

      {shift.status === 'recording' && shift.phase === 'handover' && (
        <div className="handover">
          <div>
            <strong>Masa pergantian operator.</strong> Sesi 1 sudah berakhir; rekaman tetap berjalan. Tekan tombol ini
            saat operator sesi 2 sudah duduk di mejanya. Bila tidak ditekan, sesi 2 dimulai otomatis dalam{' '}
            <strong className="mono">{formatCountdown(shift.handover_deadline_at, serverNow)}</strong>.
          </div>
          <button onClick={() => act('handover-done')} disabled={busy}>
            Pergantian selesai
          </button>
        </div>
      )}

      {shift.status === 'stopping' && <p className="warn">Menunggu segmen terakhir kedua meja dan menulis manifest…</p>}
      {shift.error_message && <p className="error">{shift.error_message}</p>}
      {error && <p className="error">{error}</p>}
    </>
  )
}
