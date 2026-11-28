import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import type { StationStatus, TabletRow } from '../lib/api'
import { formatBytes, formatDateTime, formatElapsed } from '../lib/format'
import LiveView from './LiveView'
import QuestionnaireSummary from './QuestionnaireSummary'

type CardState = 'no-camera' | 'ready' | 'recording' | 'disconnected-recording' | 'unknown'

// Live view yang diputar per meja (28/11). 4 stream 720p sekaligus membuat browser tersendat, jadi
// bawaannya hanya kamera wajah. Pilihan disimpan per meja di browser ini. Rekaman tidak terpengaruh.
type ViewChoice = 'wajah' | 'atas' | 'keduanya'
const VIEW_LABEL: Record<ViewChoice, string> = { wajah: 'Wajah', atas: 'Atas', keduanya: 'Keduanya' }

function useViewChoice(station: string): [ViewChoice, (v: ViewChoice) => void] {
  const key = `atc.liveview.${station}`
  const [choice, setChoice] = useState<ViewChoice>(() => {
    const saved = localStorage.getItem(key)
    return saved === 'atas' || saved === 'keduanya' ? saved : 'wajah'
  })
  const set = (v: ViewChoice) => {
    localStorage.setItem(key, v)
    setChoice(v)
  }
  return [choice, set]
}

const STATE_LABEL: Record<CardState, string> = {
  'no-camera': 'Kamera tidak terhubung',
  ready: 'Siap',
  recording: 'Merekam',
  'disconnected-recording': 'Terputus saat merekam',
  unknown: 'Status MediaMTX tidak diketahui',
}

function cardState(s: StationStatus): CardState {
  const recording = s.recording !== null
  if (s.stream === null) return 'unknown'
  if (!s.stream.available) return recording ? 'disconnected-recording' : 'no-camera'
  return recording ? 'recording' : 'ready'
}

/** Bitrate masuk (kbps) dari selisih inbound_bytes antar-polling. */
function useBitrate(bytes: number | null | undefined): number | null {
  const prev = useRef<{ bytes: number; t: number } | null>(null)
  const [kbps, setKbps] = useState<number | null>(null)
  useEffect(() => {
    if (bytes == null) {
      prev.current = null
      setKbps(null)
      return
    }
    const t = performance.now()
    if (prev.current && bytes >= prev.current.bytes && t > prev.current.t) {
      setKbps(((bytes - prev.current.bytes) * 8) / (t - prev.current.t)) // bit/ms = kbit/s
    }
    prev.current = { bytes, t }
  }, [bytes])
  return kbps
}

interface Props {
  station: StationStatus
  /** Tablet meja ini + KSS/SP-7 penghuninya (K3); null bila belum dimuat. */
  tablet: TabletRow | null
  serverNow: number
  timeZone: string
}

// Kartu meja (arsitektur §16): live view, status kamera/rekaman, subjek saat ini, durasi, segmen,
// serta tablet & KSS/SP-7 meja itu (K3).
// Live view hanya untuk memantau; putus-sambungnya tidak memengaruhi rekaman di server.
export default function StationCard({ station, tablet, serverNow, timeZone }: Props) {
  const state = cardState(station)
  const kbps = useBitrate(station.stream?.inbound_bytes)
  const track = station.stream?.tracks?.[0]
  const cur = station.current
  const rec = station.recording
  const top = station.top
  const [view, setView] = useViewChoice(station.name)
  const showFace = !top || view !== 'atas'
  const showTop = !!top && view !== 'wajah'
  const topMissing = top != null && top.stream != null && !top.stream.available

  return (
    <section className={`card station station-${state}`}>
      <div className="row">
        <h2>{station.label}</h2>
        <span className="mono small muted">{station.name}</span>
        <span className="spacer" />
        <span className={`state-badge state-${state}`}>
          {state === 'recording' && '● '}
          {STATE_LABEL[state]}
        </span>
      </div>

      {top && (
        <div className="view-picker" role="group" aria-label="Live view yang diputar">
          {(Object.keys(VIEW_LABEL) as ViewChoice[]).map((v) => (
            <button key={v} type="button" className={view === v ? 'active' : ''} aria-pressed={view === v}
              onClick={() => setView(v)}>
              {VIEW_LABEL[v]}
            </button>
          ))}
          <span className="muted small">hanya tampilan; semua kamera tetap merekam</span>
        </div>
      )}
      <div className="station-views">
        {showFace && <LiveView path={station.name} title={`Wajah (${station.name})`} />}
        {showTop && top && <LiveView path={top.path} title={`Atas (${top.path})`} mic={false} />}
      </div>

      {state === 'disconnected-recording' && (
        <p className="error">
          Kamera terputus saat merekam
          {station.last_stream_event?.type === 'stream_unavailable' &&
            ` sejak ${formatDateTime(station.last_stream_event.at, timeZone)}`}
          . Rekaman meja ini berhenti sampai kamera kembali; jeda tercatat di event log.
        </p>
      )}
      {top && topMissing && (
        <p className="warn small">
          Kamera atas belum tersambung
          {rec && top.last_stream_event?.type === 'stream_unavailable' &&
            ` (terputus sejak ${formatDateTime(top.last_stream_event.at, timeZone)})`}
          . Opsional: rekaman kamera wajah tetap berjalan, kamera atas ikut merekam begitu tersambung.
        </p>
      )}
      {station.stream_error && <p className="error small">{station.stream_error}</p>}

      <dl className="kv">
        <dt>Subjek</dt>
        <dd>
          {cur?.subject_id ? (
            <>
              <strong>{cur.subject_note || cur.subject_id}</strong>{' '}
              {cur.subject_note && <span className="mono small muted">{cur.subject_id}</span>}{' '}
              <span className="muted">(sesi {cur.seq})</span>
            </>
          ) : (
            <span className="muted">—</span>
          )}
        </dd>
        <dt>Durasi rekam</dt>
        <dd className="mono">{rec ? formatElapsed(rec.first_segment_at, serverNow) : '—'}</dd>
        <dt>Segmen</dt>
        <dd>
          {rec ? (
            <>
              Wajah: {rec.segments} file ({rec.writing} sedang ditulis), selesai {formatBytes(rec.completed_bytes)}
              {top?.recording && (
                <div>
                  Atas: {top.recording.segments} file ({top.recording.writing} sedang ditulis), selesai{' '}
                  {formatBytes(top.recording.completed_bytes)}
                </div>
              )}
            </>
          ) : (
            '—'
          )}
        </dd>
        <dt>Stream</dt>
        <dd>
          {track ? `${track.codec ?? '?'} ${track.width ?? '?'}×${track.height ?? '?'}` : '—'}
          {kbps != null && <span className="muted"> · {kbps.toFixed(0)} kbps</span>}
          {station.stream?.inbound_frames_in_error ? (
            <span className="warn"> · {station.stream.inbound_frames_in_error} frame error</span>
          ) : null}
        </dd>
        <dt>FPS</dt>
        <dd className="muted small">diukur dari file segmen dengan ffprobe (C10)</dd>
        <dt>Tablet</dt>
        <dd>
          {!tablet ? (
            '—'
          ) : !tablet.has_link ? (
            <Link to="/admin/tablet" className="warn">
              {tablet.link_expired ? 'Tautan kedaluwarsa' : 'Belum ada tautan'}
            </Link>
          ) : tablet.online ? (
            <span className="ok">Online</span>
          ) : (
            <span className="warn">
              Offline{tablet.last_seen_at ? ` sejak ${formatDateTime(tablet.last_seen_at, timeZone)}` : ' (belum pernah dibuka)'}
            </span>
          )}
        </dd>
        <dt>KSS/SP-7</dt>
        <dd>
          {tablet?.questionnaire ? (
            <QuestionnaireSummary p={tablet.questionnaire} serverNow={serverNow} timeZone={timeZone} />
          ) : (
            <span className="muted">Tidak ada sesi</span>
          )}
        </dd>
      </dl>
    </section>
  )
}
