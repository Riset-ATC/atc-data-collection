// Klien API. Path relatif, jadi sama di dev (proxy Vite) dan produksi (Caddy).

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

export function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    const parsed: unknown = await res.json().catch(() => null)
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

export function apiDelete<T = void>(path: string): Promise<T> {
  return request<T>('DELETE', path)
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
  /** Durasi sesi acuan (menit) */
  session_min: number
  /** Batas pengaman shift (jam), ATC_SHIFT_MAX_HOURS. */
  shift_max_hours: number
  test_mode: boolean
  /** Tablet menampilkan KSS selain SP-7 */
  questionnaire_kss: boolean
  /** Target encoder kamera */
  camera_target?: { bitrate_kbps: number | null; fps: number }
  /** Pengukur FPS (ffprobe) aktif di server. */
  fps_probe?: boolean
}

/** Riwayat CPU/RAM/FPS untuk grafik halaman Sistem */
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

interface Assignment {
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
  /** Durasi sesi acuan (menit) */
  session_duration_min: number
  /** Jumlah sesi yang sudah dibuat */
  sessions_per_shift: number
  /** Batas auto-stop (menit); null pada shift lama */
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
  /** FPS nyata; null bila belum terukur */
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
  /** null bila ATC_TOP_CAMERAS=false */
  top: {
    path: string
    recording: StationStatus['recording']
    last_stream_event: StreamEvent | null
    stream: StreamStatus | null
  } | null
}

interface StreamEvent {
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

// ---- Kuesioner dan PVT ------------------------------------------------------------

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

/** Status kuesioner satu peserta sesi */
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

// ---- Kamera per meja ---------------------------------------------------------------

interface CameraDevice {
  path: string
  video_node: string
  name: string
  usb_port: string
}

export interface CameraStatus {
  supported: boolean
  /** Alasan bila kamera tidak bisa dideteksi */
  reason: string | null
  devices: CameraDevice[]
  mics: { id: string; name: string }[]
  /** Satu baris per kamera; `station` = path MediaMTX (meja1 = wajah, meja1_atas = atas). */
  stations: {
    station: string
    label: string
    station_name: string
    camera: 'wajah' | 'atas'
    device: string | null
    device_detected: boolean
    /** null = otomatis, "off" = tanpa audio */
    mic: string | null
    mic_detected: boolean
    /** Mic yang dipakai bila otomatis (hanya diketahui di Windows) */
    mic_auto: string | null
  }[]
  locked_by_shift: string | null
}

// ---- Gimbal kamera (OBSBOT) -----------------------------------------------------------

interface GimbalRange {
  min: number
  max: number
  step: number
}

export interface GimbalCamera {
  path: string
  supported: boolean
  /** false: kamera tanpa gimbal, belum dipilih, tercabut, atau server bukan Linux (lihat `reason`) */
  available: boolean
  reason: string | null
  name: string | null
  position: { pan_deg: number; tilt_deg: number; zoom: number | null } | null
  limits: { pan: GimbalRange; tilt: GimbalRange; zoom: GimbalRange | null } | null
  preset: { pan_deg: number; tilt_deg: number; zoom: number | null; camera_name: string | null; saved_at: string } | null
  /** Konsol gerak terkunci selama shift merekam; simpan & kembalikan tetap boleh */
  locked_by_shift: string | null
}

// ---- Pelabelan mata (PERCLOS + SP-7) -------------------------------------------------

export interface LabelWindow {
  window_id: string
  window_end: string
  perclos: number | null
  valid_coverage: number
  window_quality_status: string
  unknown_detail: Record<string, number>
  eye_label_status: string
  sp7_score: number | null
  sp7_timestamp: string | null
  refined_label_status: string
}

export interface LabelingStation {
  station: string
  label: string
  /** null bila proses pelabelan tidak berjalan */
  worker: {
    state: 'idle' | 'waiting_stream' | 'processing'
    session: { elapsed_s: number; warmup: boolean; window_s: number; calibration_id: string | null } | null
    metrics: { effective_fps: number; inference_ms_mean: number | null; dropped_frames: number; errors: number }
  } | null
  session: { session_id: string; seq: number; subject_id: string; starts_at: string } | null
  latest_window: LabelWindow | null
  latest_refined: LabelWindow | null
}

export interface CalibrationInfo {
  calibration_id: string
  status: 'PENDING' | 'VALID' | 'INVALID'
  reason: string | null
  requested_phase: 'open' | 'closed' | null
  capture_starts_at: string | null
  capture_ends_at: string | null
  has_open: boolean
  ear_open: (number | null)[]
  ear_closed: (number | null)[]
}

export interface CalibrationTarget {
  station: string
  station_label: string
  subject_id: string
  subject_note: string | null
  latest: CalibrationInfo | null
  usable_calibration_id: string | null
  /** Subjek sedang duduk di meja ini (sesi berjalan, atau sesi 1 bila shift belum mulai). */
  seated_now: boolean
}

/** Cuplikan overlay wajah dari proses pelabelan (21/12). Koordinat titik 0..1 terhadap frame. */
export interface LiveFaceSnapshot {
  station: string
  updated_at: string
  captured_at: string
  subject_id: string | null
  subject_note: string | null
  ear_left: number | null
  ear_right: number | null
  yaw: number | null
  pitch: number | null
  eye_width_px: number | null
  state: 'OPEN' | 'CLOSED' | 'UNKNOWN'
  reason: string
  calibration: {
    calibration_id: string
    threshold_left: number
    threshold_right: number
    yaw_ref: number
    pitch_ref: number
  } | null
  limits: { max_yaw_deg: number; max_pitch_deg: number }
  window: { perclos: number | null; valid_coverage: number | null; window_quality_status: string; window_end: string } | null
  fps: number
  points: {
    face_oval: [number, number][]
    left_eye: [number, number][]
    right_eye: [number, number][]
    nose: [number, number]
  } | null
}

export interface LiveFaceResponse {
  station: string
  worker_running: boolean
  age_s: number | null
  snapshot: LiveFaceSnapshot | null
}

export interface LabelingOverview {
  server_time_utc: string
  config_error: string | null
  model_present: boolean
  config: {
    config_version: string
    calibration_scope: 'subject_station' | 'subject'
    calibration_max_age_h: number
    window_s: number
    stride_s: number
    min_valid_coverage: number
    perclos_threshold: number
    fatigue_sp7_min: number
    nonfatigue_sp7_max: number
    calibration_lead_s: number
  }
  stations: LabelingStation[]
  calibration_shifts: { shift_id: string; label: string; status: ShiftStatus; targets: CalibrationTarget[] }[]
}
