import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import type { StationStatus, TabletRow } from '../lib/api'
import { formatBytes, formatDateTime } from '../lib/format'
import LiveView from './LiveView'
import QuestionnaireSummary from './QuestionnaireSummary'

type CardState = 'no-camera' | 'ready' | 'recording' | 'disconnected-recording' | 'unknown'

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

function formatElapsed(fromIso: string | null, nowMs: number): string {
  if (!fromIso) return '—'
  const total = Math.max(0, Math.floor((nowMs - new Date(fromIso).getTime()) / 1000))
  const h = Math.floor(total / 3600)
  const m = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
  const sec = String(total % 60).padStart(2, '0')
  return `${h}:${m}:${sec}`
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

      <LiveView path={station.name} title={`${station.label} (${station.name})`} />

      {state === 'disconnected-recording' && (
        <p className="error">
          Kamera terputus saat merekam
          {station.last_stream_event?.type === 'stream_unavailable' &&
            ` sejak ${formatDateTime(station.last_stream_event.at, timeZone)}`}
          . Rekaman meja ini berhenti sampai kamera kembali; jeda tercatat di event log.
        </p>
      )}
      {station.stream_error && <p className="error small">{station.stream_error}</p>}

      <dl className="kv">
        <dt>Subjek</dt>
        <dd>
          {cur?.phase === 'handover' ? (
            <span className="warn">Masa pergantian operator</span>
          ) : cur?.subject_id ? (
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
              {rec.segments} file ({rec.writing} sedang ditulis), selesai {formatBytes(rec.completed_bytes)}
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
            <span className="muted">{cur?.phase === 'handover' ? 'Menunggu sesi 2' : 'Tidak ada sesi'}</span>
          )}
        </dd>
      </dl>
    </section>
  )
}
