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
// Bentuk status (redundan dengan warna): bulat = baik, segitiga = masalah.
const STATE_DOT: Record<CardState, string> = {
  'no-camera': 'bad',
  ready: '',
  recording: 'rec',
  'disconnected-recording': 'bad',
  unknown: 'act',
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

// "Bay" meja (arsitektur §16; redesign 30/11): nomor meja, operator saat ini, live view, lalu empat baris status
// (kamera, tablet, KSS/SP-7, rekaman). Live view hanya untuk memantau; putus-sambungnya tidak memengaruhi rekaman.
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
  const no = /(\d+)\s*$/.exec(station.label)?.[1]?.padStart(2, '0') ?? station.name

  const tabletDd = !tablet ? (
    <dd>—</dd>
  ) : !tablet.has_link ? (
    <dd className="act">
      <span className="dot act" aria-hidden="true" />
      <Link to="/admin/tablet">{tablet.link_expired ? 'Tautan kedaluwarsa' : 'Belum ada tautan'}</Link>
    </dd>
  ) : tablet.online ? (
    <dd>
      <span className="dot" aria-hidden="true" />
      Terhubung
    </dd>
  ) : (
    <dd className="bad">
      <span className="dot bad" aria-hidden="true" />
      Terputus{tablet.last_seen_at ? ` sejak ${formatDateTime(tablet.last_seen_at, timeZone)}` : ' (belum pernah dibuka)'}
    </dd>
  )

  return (
    <section className={`bay bay-${state}`}>
      <header className="bay-head">
        <span className="bay-no mono">{no}</span>
        <span className="bay-who">
          <b>{cur?.subject_id ? cur.subject_note || cur.subject_id : 'Belum ada operator'}</b>
          <span>
            {station.label}
            {cur?.seq != null && ` · sesi ${cur.seq}`}
            {cur?.subject_note && <span className="mono"> · {cur.subject_id}</span>}
          </span>
        </span>
        {top && (
          <span className="seg" role="group" aria-label="Live view yang diputar">
            {(Object.keys(VIEW_LABEL) as ViewChoice[]).map((v) => (
              <button key={v} type="button" className={view === v ? 'on' : ''} aria-pressed={view === v} onClick={() => setView(v)}>
                {VIEW_LABEL[v]}
              </button>
            ))}
          </span>
        )}
      </header>

      <div className="bay-views">
        {showFace && <LiveView path={station.name} title="Wajah" />}
        {showTop && top && <LiveView path={top.path} title="Atas" mic={false} />}
      </div>

      {state === 'disconnected-recording' && (
        <p className="bay-alert bad">
          Kamera terputus saat merekam
          {station.last_stream_event?.type === 'stream_unavailable' &&
            ` sejak ${formatDateTime(station.last_stream_event.at, timeZone)}`}
          . Rekaman meja ini berhenti sampai kamera kembali; jeda tercatat di aktivitas.
        </p>
      )}
      {top && topMissing && (
        <p className="bay-alert act">
          Kamera atas belum tersambung
          {rec && top.last_stream_event?.type === 'stream_unavailable' &&
            ` (terputus sejak ${formatDateTime(top.last_stream_event.at, timeZone)})`}
          . Opsional: kamera wajah tetap merekam, kamera atas ikut merekam begitu tersambung.
        </p>
      )}
      {station.stream_error && <p className="bay-alert bad">{station.stream_error}</p>}

      <dl className="bay-rows">
        <div>
          <dt>Kamera</dt>
          <dd className={STATE_DOT[state] === 'bad' ? 'bad' : ''}>
            <span className={`dot ${STATE_DOT[state]}`} aria-hidden="true" />
            {STATE_LABEL[state]}
            {track && (
              <small>
                {track.width ?? '?'}×{track.height ?? '?'}
                {kbps != null && ` · ${(kbps / 1000).toFixed(1)} Mbps`}
              </small>
            )}
          </dd>
          {station.stream?.inbound_frames_in_error ? (
            <dd className="act small-line">{station.stream.inbound_frames_in_error} frame error</dd>
          ) : null}
        </div>
        <div>
          <dt>Tablet</dt>
          {tabletDd}
        </div>
        <div>
          <dt>Kuesioner SP-7</dt>
          <dd className="q">
            {tablet?.questionnaire ? (
              <QuestionnaireSummary p={tablet.questionnaire} serverNow={serverNow} timeZone={timeZone} />
            ) : (
              <span className="muted">Tidak ada sesi</span>
            )}
          </dd>
        </div>
        <div>
          <dt>Rekaman</dt>
          <dd>
            {rec ? (
              <>
                <span className="mono">{formatElapsed(rec.first_segment_at, serverNow)}</span>
                <small>
                  wajah {rec.segments} file · {formatBytes(rec.completed_bytes)}
                  {top?.recording && ` · atas ${top.recording.segments} file · ${formatBytes(top.recording.completed_bytes)}`}
                </small>
              </>
            ) : (
              <span className="muted">Tidak merekam</span>
            )}
          </dd>
        </div>
      </dl>
    </section>
  )
}
