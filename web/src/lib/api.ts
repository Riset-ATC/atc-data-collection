// Klien API minimal. Semua request lewat path relatif (/api/...) sehingga
// bekerja sama di dev (proxy Vite) maupun produksi (Caddy, satu origin).

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message)
  }
}

// FastAPI mengirim error sebagai {detail: string} atau {detail: [{msg, loc}, ...]} (validasi).
function errorMessage(status: number, statusText: string, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((d: { msg?: string; loc?: unknown[] }) => {
        const field = Array.isArray(d.loc) ? d.loc.filter((x) => x !== 'body').join('.') : ''
        return field ? `${field}: ${d.msg}` : (d.msg ?? '')
      })
      .join('; ')
  }
  return `${status} ${statusText}`
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let parsed: unknown = null
    try {
      parsed = await res.json()
    } catch {
      // respons bukan JSON
    }
    throw new ApiError(res.status, errorMessage(res.status, res.statusText, parsed))
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>('GET', path)
}

export function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return request<T>('POST', path, body ?? {})
}

export function apiPut<T>(path: string, body: unknown): Promise<T> {
  return request<T>('PUT', path, body)
}

export interface DatabaseStatus {
  status: 'ok' | 'needs_migration' | 'error'
  current?: string | null
  head?: string | null
  detail?: string
}

export interface Health {
  status: string
  version: string
  server_time_utc: string
  database: DatabaseStatus
}

export interface UiConfig {
  stations: string[]
  display_tz: string
  /** Durasi sesi acuan (menit): Monitor memberi tanda bila sesi sudah sepanjang ini. */
  session_min: number
  /** Batas pengaman shift (jam), ATC_SHIFT_MAX_HOURS. */
  shift_max_hours: number
  test_mode: boolean
  /** KSS dipakai lagi (ATC_QUESTIONNAIRE_KSS); bawaan false sejak 30/11. */
  questionnaire_kss: boolean
  /** Target encoder kamera dari /etc/atc/cameras.env (redesign 4/12). */
  camera_target?: { bitrate_kbps: number | null; fps: number }
  /** Pengukur FPS (ffprobe) aktif di server. */
  fps_probe?: boolean
}

/** Riwayat CPU/RAM/FPS (1 jam, memori server) untuk grafik halaman Sistem. */
export interface MetricsHistory {
  interval_s: number
  window_s: number
  paths: string[]
  points: { t: number; cpu: number | null; ram: number | null; fps: Record<string, number | null> }[]
}

export interface ServerTime {
  t1: number
  t2: number
}

export interface Me {
  username: string
  role: string
}

export interface Station {
  name: string
  label: string
}

export interface Subject {
  subject_id: string
  note: string | null
  created_at: string
}

export type ShiftStatus = 'prepared' | 'recording' | 'stopping' | 'finalized' | 'cancelled' | 'error'

export interface Assignment {
  seq: number
  station: string
  station_label: string
  subject_id: string
  subject_note: string | null
  starts_at: string | null
  ends_at: string | null
}

export interface Shift {
  shift_id: string
  label: string
  note: string | null
  status: ShiftStatus
  test_mode: boolean
  /** Durasi sesi acuan (menit); tidak ada pergantian otomatis. */
  session_duration_min: number
  /** Jumlah sesi yang sudah dibuat (1 saat dibuat, +1 tiap Ganti sesi). */
  sessions_per_shift: number
  /** Batas pengaman shift (menit); null pada shift model lama. */
  max_duration_min: number | null
  created_at: string
  start_requested_at: string | null
  first_segment_at: string | null
  swap_at: string | null
  auto_stop_at: string | null
  stop_requested_at: string | null
  finalized_at: string | null
  stop_reason: string | null
  error_message: string | null
  recording_dir: string | null
  /** Sesi yang sedang berjalan; null bila belum mulai/sudah berhenti. */
  current_seq: number | null
  current_session_started_at: string | null
  assignments: Assignment[]
}

export interface ShiftEvent {
  id: number
  shift_id: string | null
  station: string | null
  type: string
  source: string
  server_ts: string
  client_ts: string | null
  payload: Record<string, unknown> | null
}

export interface Segment {
  station: string
  file_path: string
  status: 'writing' | 'complete'
  file_start_at: string | null
  created_at: string
  completed_at: string | null
  duration_s: number | null
  size_bytes: number | null
}

export interface StreamStatus {
  known: boolean
  available: boolean
  available_since?: string | null
  online?: boolean
  tracks?: { codec: string | null; width: number | null; height: number | null }[]
  inbound_bytes?: number | null
  inbound_frames_in_error?: number | null
  readers?: number
  /** FPS nyata (ffprobe, redesign 4/12); null bila belum terukur/dimatikan. */
  fps?: number | null
  fps_measured_at?: string | null
}

export interface StationStatus {
  name: string
  label: string
  current: {
    shift_id: string
    shift_label: string
    shift_status: ShiftStatus
    seq: number | null
    subject_id: string | null
    subject_note: string | null
  } | null
  recording: {
    shift_id: string
    first_segment_at: string | null
    segments: number
    writing: number
    completed_bytes: number
    last_segment_at: string | null
  } | null
  last_stream_event: StreamEvent | null
  stream: StreamStatus | null
  stream_error: string | null
  /** Kamera atas meja ini (28/11; opsional); null bila ATC_TOP_CAMERAS=false. */
  top: {
    path: string
    recording: StationStatus['recording']
    last_stream_event: StreamEvent | null
    stream: StreamStatus | null
  } | null
}

export interface StreamEvent {
  type: 'stream_available' | 'stream_unavailable'
  at: string
}

export interface SystemStatus {
  version: string
  server_time_utc: string
  database?: DatabaseStatus
  test_mode?: boolean
  disk: { recordings_dir: string; total_gb: number; free_gb: number; min_free_gb: number; enough: boolean }
}

// ---- Kuesioner KSS/SP-7 & PVT (K1–K3) -------------------------------------------

export type AssessmentStatus = 'DUE' | 'DEFERRED' | 'IN_PROGRESS' | 'SUBMITTED' | 'MISSED' | 'INCOMPLETE'

export interface Assessment {
  assessment_id: string
  kind: 'BASELINE' | 'PERIODIC'
  slot_index: number
  status: AssessmentStatus
  status_reason: string | null
  scheduled_at_utc: string | null
  available_at_utc: string | null
  started_at_utc: string | null
  submitted_at_utc: string | null
  deferred_at_utc: string | null
  deferred_reason: string | null
  reminder_count: number
  kss_score: number | null
  sp7_score: number | null
  submitted_after_session_end: boolean
}

/** Panel satu peserta sesi (sessionStatus → participants[] branch kuesioner). */
export interface ParticipantPanel {
  session_participant_id: string
  session_id: string
  seq: number
  station: string
  station_label: string
  subject_id: string
  subject_note: string | null
  session_status: 'DRAFT' | 'ACTIVE' | 'CLOSED'
  session_started_at_utc: string | null
  session_ended_at_utc: string | null
  online: boolean
  last_seen_at_utc: string | null
  baseline_status: AssessmentStatus | 'NOT_AVAILABLE'
  baseline_submitted_at_utc: string | null
  schedule_state: 'WAITING_SESSION' | 'WAITING_BASELINE' | 'SCHEDULED' | 'CLOSED'
  schedule_anchor_at_utc: string | null
  next_due_at_utc: string | null
  current: Assessment | null
  counts: Partial<Record<AssessmentStatus, number>>
  recent: Assessment[]
}

export interface PvtPhaseStatus {
  /** DITERIMA (ada COMPLETED) / status percobaan terakhir / BELUM ADA DATA */
  state: string
  attempts: number
  pvt_run_id?: string
  validation_status?: string
  flags?: string[]
  median_rt_ms?: number | null
  lapses?: number | null
  performance_score?: number | null
}

export interface SubjectPvt {
  subject_id: string
  subject_note: string | null
  PRE: PvtPhaseStatus
  POST: PvtPhaseStatus
}

export interface ShiftQuestionnaire {
  server_time_utc: string
  shift_id: string
  test_mode: boolean
  protocol: { period_ms: number; reminder_interval_ms: number; close_grace_ms: number; defer_reminder_ms: number }
  participants: ParticipantPanel[]
  pvt: SubjectPvt[]
  csv_tables: string[]
  summary_tables: string[]
}

export interface TabletRow {
  station: string
  label: string
  has_link: boolean
  link_expired: boolean
  link_created_at: string | null
  link_expires_at: string | null
  last_seen_at: string | null
  online: boolean
  occupant: { shift_id: string; seq: number; subject_id: string } | null
  questionnaire: ParticipantPanel | null
}

export interface PvtAccess {
  code: string | null
  created_at_utc: string | null
  expires_at_utc: string | null
  expired: boolean
  devices: number
  devices_online: number
}

// ---- Kamera per meja (C9) -------------------------------------------------------

export interface CameraDevice {
  path: string
  video_node: string
  name: string
  usb_port: string
}

export interface CameraStatus {
  supported: boolean
  devices: CameraDevice[]
  /** Satu baris per kamera; `station` = path MediaMTX (meja1 = wajah, meja1_atas = atas). */
  stations: {
    station: string
    label: string
    station_name: string
    camera: 'wajah' | 'atas'
    device: string | null
    device_detected: boolean
  }[]
  locked_by_shift: string | null
}
