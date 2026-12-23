import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost, errorText } from '../lib/api'
import { formatBytes, formatDateTime } from '../lib/format'
import { Button, Card, Notice } from './ui'

// Unggah rekaman shift (video, manifest, Excel) ke folder Google Drive lewat rclone di server (22/12).

interface DriveJob {
  state: 'running' | 'done' | 'failed' | 'cancelled'
  phase: 'video' | 'excel'
  folder: string
  started_at: string
  finished_at: string | null
  total_files: number
  planned_bytes: number
  bytes: number
  total_bytes: number
  transfers: number
  total_transfers: number
  checks: number
  speed: number
  eta: number | null
  errors: number
  messages: string[]
  uploaded_files: number
  skipped_files: number
  uploaded_bytes: number
}

interface DriveStatus {
  configured: boolean
  reason: string | null
  folder_url: string | null
  job: DriveJob | null
  last: { type: string; at: string; payload: Record<string, unknown> | null; interrupted: boolean } | null
}

const LAST_TEXT: Record<string, string> = {
  drive_upload_finished: 'Upload terakhir selesai',
  drive_upload_failed: 'Upload terakhir gagal',
  drive_upload_cancelled: 'Upload terakhir dibatalkan',
  drive_upload_started: 'Upload terakhir terputus (server/API dimulai ulang)',
}

function duration(seconds: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return '—'
  const s = Math.round(seconds)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  return h > 0 ? `${h} j ${m} mnt` : m > 0 ? `${m} mnt ${s % 60} dtk` : `${s} dtk`
}

export default function DriveUploadCard({ shiftId, recording, hasFiles, tz }: {
  shiftId: string
  recording: boolean
  hasFiles: boolean
  tz: string
}) {
  const [status, setStatus] = useState<DriveStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setStatus(await apiGet<DriveStatus>(`/api/admin/shifts/${shiftId}/drive-upload`))
      setError(null)
    } catch (err) {
      setError(errorText(err))
    }
  }, [shiftId])

  const running = status?.job?.state === 'running'
  useEffect(() => {
    void load()
    const t = setInterval(load, running ? 2000 : 15000)
    return () => clearInterval(t)
  }, [load, running])

  async function act(path: string) {
    setBusy(true)
    try {
      setStatus(await apiPost<DriveStatus>(`/api/admin/shifts/${shiftId}/${path}`))
      setError(null)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  const job = status?.job ?? null
  const pct = job && job.total_bytes > 0 ? Math.min(100, (100 * job.bytes) / job.total_bytes) : 0
  const blocked = !status?.configured
    ? status?.reason ?? 'Memuat…'
    : recording
      ? 'Shift masih merekam: unggah setelah shift selesai'
      : !hasFiles
        ? 'Shift ini belum punya file rekaman'
        : null

  return (
    <Card
      title="Google Drive"
      actions={
        status?.folder_url ? (
          <a className="text-[13px] font-medium text-action hover:underline" href={status.folder_url} target="_blank" rel="noreferrer">
            Buka folder Drive
          </a>
        ) : undefined
      }
    >
      <p className="mb-3 text-sm text-muted">
        Mengunggah semua video shift (struktur Sesi/Meja), manifest, dan Excel ke folder Drive, di subfolder bernama folder
        rekaman shift. Berjalan di server, jadi halaman ini boleh ditutup. Bila terputus, tekan lagi: file yang sudah terunggah
        dilewati.
      </p>
      {status && !status.configured && <Notice tone="warn">Upload Drive belum siap: {status.reason}</Notice>}
      {error && <Notice tone="bad">{error}</Notice>}

      {running && job ? (
        <div className="flex flex-col gap-2">
          <div className="h-2 overflow-hidden rounded-full bg-sunken" role="progressbar" aria-valuenow={Math.round(pct)}>
            <div className="h-full bg-action transition-[width]" style={{ width: `${pct}%` }} />
          </div>
          <p className="tabular text-sm">
            {job.phase === 'excel' ? 'Mengunggah Excel' : 'Mengunggah video'}: {formatBytes(job.bytes)} dari{' '}
            {formatBytes(job.total_bytes || job.planned_bytes)} · {job.transfers}/{job.total_transfers || job.total_files} file ·{' '}
            {formatBytes(job.speed)}/dtk · sisa {duration(job.eta)}
            {job.checks > 0 && ` · ${job.checks} file sudah ada (dilewati)`}
          </p>
          {job.messages.length > 0 && <p className="text-[13px] text-warn">{job.messages[job.messages.length - 1]}</p>}
          <div>
            <Button size="sm" variant="danger" disabled={busy} onClick={() => act('drive-upload/cancel')}>
              Batalkan upload
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {job && (
            <p className={job.state === 'done' ? 'text-sm text-ok' : 'text-sm text-bad'}>
              {job.state === 'done'
                ? `Selesai ${formatDateTime(job.finished_at, tz)}: ${job.uploaded_files} file diunggah (${formatBytes(job.uploaded_bytes)})${job.skipped_files ? `, ${job.skipped_files} sudah ada` : ''}.`
                : job.state === 'cancelled'
                  ? 'Upload dibatalkan.'
                  : `Gagal: ${job.messages[job.messages.length - 1] ?? 'lihat log server'}`}
            </p>
          )}
          {!job && status?.last && (
            <p className="text-sm text-muted">
              {LAST_TEXT[status.last.interrupted ? 'drive_upload_started' : status.last.type] ?? status.last.type}:{' '}
              {formatDateTime(status.last.at, tz)}
            </p>
          )}
          <div>
            <Button size="sm" disabled={busy || Boolean(blocked)} title={blocked ?? undefined} onClick={() => act('drive-upload')}>
              {job || status?.last ? 'Unggah lagi ke Google Drive' : 'Unggah ke Google Drive'}
            </Button>
          </div>
        </div>
      )}
    </Card>
  )
}
