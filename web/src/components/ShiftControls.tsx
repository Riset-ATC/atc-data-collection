import { useState } from 'react'
import { Link } from 'react-router'
import { apiPost, type Shift } from '../lib/api'
import { formatCountdown, formatElapsed, SHIFT_STATUS_LABEL } from '../lib/format'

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

// Kepala shift (arsitektur §16): status, Mulai/Hentikan/Batalkan, Ganti sesi (sesi fleksibel 24/11),
// durasi sesi berjalan, dan hitung mundur batas shift. Semua aksi lewat API; tampilan mengikuti state server.
export default function ShiftControls({ shift, serverNow, onChanged, linkToDetail, startBlockedReason }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function act(action: Action, confirmText?: string, body?: unknown) {
    if (confirmText && !window.confirm(confirmText)) return
    setBusy(true)
    setError(null)
    try {
      await apiPost<Shift>(`/api/admin/shifts/${shift.shift_id}/${action}`, body)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
      await onChanged()
    }
  }

  const seq = shift.current_seq
  const running = seq == null ? [] : shift.assignments.filter((a) => a.seq === seq)
  const sessionStart = shift.current_session_started_at
  const sessionMs = sessionStart ? serverNow - new Date(sessionStart).getTime() : 0
  const longSession = sessionStart != null && sessionMs >= shift.session_duration_min * 60_000
  const canChange = shift.status === 'recording' && Boolean(shift.first_segment_at) && seq != null && running.length === 2

  function changeSession() {
    if (seq == null) return
    // Kedua operator bertukar meja: subjek meja A pindah ke meja B dan sebaliknya.
    const lines = running.map((a) => {
      const other = running.find((b) => b.station !== a.station)!
      return `${a.station_label}: ${subjectName(a)} → ${subjectName(other)}`
    })
    const text =
      `Ganti ke sesi ${seq + 1}? Kedua operator bertukar meja:\n\n${lines.join('\n')}\n\n` +
      `Sesi ${seq} berakhir dan sesi ${seq + 1} dimulai sekarang (jam server). Rekaman tetap berjalan, ` +
      `dan tablet tiap meja langsung menampilkan baseline KSS/SP-7 untuk operator barunya.`
    void act('next-session', text, { expected_seq: seq })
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
          <>
            <button
              onClick={changeSession}
              disabled={busy || !canChange}
              title={canChange ? undefined : 'Tunggu sesi 1 benar-benar mulai (segmen pertama)'}
            >
              {busy ? 'Memproses…' : seq != null ? `Ganti sesi (→ sesi ${seq + 1})` : 'Ganti sesi'}
            </button>
            <button
              className="danger"
              onClick={() => act('stop', `Hentikan rekaman shift "${shift.label}" sekarang? Sesi yang berjalan ikut berakhir.`)}
              disabled={busy}
            >
              Hentikan shift
            </button>
          </>
        )}
      </div>
      {shift.status === 'prepared' && startBlockedReason && <p className="warn small">{startBlockedReason}</p>}

      {shift.status === 'recording' && (
        <div className="countdown">
          {!shift.first_segment_at ? (
            <span className="warn">Menunggu segmen pertama dari MediaMTX… sesi 1 dan timer belum berjalan.</span>
          ) : (
            <>
              {seq != null && (
                <span>
                  <strong>Sesi {seq}</strong> berjalan{' '}
                  <strong className={`mono${longSession ? ' warn' : ''}`}>{formatElapsed(sessionStart, serverNow)}</strong>
                </span>
              )}
              <span>
                Auto-stop (batas shift{shift.max_duration_min ? ` ${formatHours(shift.max_duration_min)}` : ''}) dalam{' '}
                <strong className="mono">{formatCountdown(shift.auto_stop_at, serverNow)}</strong>
              </span>
            </>
          )}
        </div>
      )}

      {shift.status === 'recording' && longSession && (
        <p className="warn small">
          Sesi {seq} sudah berjalan ≥ {shift.session_duration_min} menit. Tekan <strong>Ganti sesi</strong> saat kedua
          operator bertukar meja (tidak ada pergantian otomatis).
        </p>
      )}

      {shift.status === 'stopping' && <p className="warn">Menunggu segmen terakhir kedua meja dan menulis manifest…</p>}
      {shift.error_message && <p className="error">{shift.error_message}</p>}
      {error && <p className="error">{error}</p>}
    </>
  )
}

function formatHours(minutes: number): string {
  return minutes % 60 === 0 ? `${minutes / 60} jam` : `${minutes} menit`
}
