import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import EyeLabelStrip from '../../components/EyeLabelStrip'
import ShiftControls from '../../components/ShiftControls'
import StationCard, { type CameraKind } from '../../components/StationCard'
import { buttonClass, Card, Field, Notice, PageHeader, Segmented, Select } from '../../components/ui'
import { apiGet, errorText, type CameraStatus, type LabelingOverview, type LabelingStation, type Shift, type StationStatus, type SystemStatus } from '../../lib/api'
import { useRevealLabels } from '../../lib/labeling'
import { useServerClock } from '../../lib/useServerClock'
import { useAdmin } from './AdminLayout'

const POLL_MS = 2000
const SYSTEM_POLL_MS = 30_000
const LABEL_POLL_MS = 3000

type ViewChoice = 'wajah' | 'atas' | 'keduanya'
const VIEW_OPTIONS: { value: ViewChoice; label: string }[] = [
  { value: 'wajah', label: 'Wajah' },
  { value: 'atas', label: 'Atas' },
  { value: 'keduanya', label: 'Keduanya' },
]

// Live view per meja; bawaan kamera wajah karena 4 stream sekaligus bisa membuat browser tersendat
function useViewChoice(station: string): [ViewChoice, (v: ViewChoice) => void] {
  const key = `atc.liveview.${station}`
  const [choice, setChoice] = useState<ViewChoice>(() => {
    const saved = localStorage.getItem(key)
    return saved === 'atas' || saved === 'keduanya' ? saved : 'wajah'
  })
  return [
    choice,
    (v) => {
      localStorage.setItem(key, v)
      setChoice(v)
    },
  ]
}

// Label awal bersifat tambahan: gagal memuatnya tidak boleh mengganggu kendali rekaman
function useLabeling(): LabelingStation[] {
  const [stations, setStations] = useState<LabelingStation[]>([])
  useEffect(() => {
    const load = () =>
      apiGet<LabelingOverview>('/api/admin/labeling/overview')
        .then((o) => setStations(o.stations))
        .catch(() => setStations([]))
    load()
    const poll = setInterval(load, LABEL_POLL_MS)
    return () => clearInterval(poll)
  }, [])
  return stations
}

function DeskColumn({ station, cameras, onCamerasChanged, labels, reveal }: {
  station: StationStatus
  cameras: CameraStatus | null
  onCamerasChanged: (c: CameraStatus) => void
  labels: LabelingStation | undefined
  reveal: boolean
}) {
  const { uiConfig } = useAdmin()
  const [view, setView] = useViewChoice(station.name)
  const kinds: CameraKind[] = !station.top ? ['wajah'] : view === 'keduanya' ? ['wajah', 'atas'] : [view]
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <header className="flex items-center justify-between gap-3">
        <h2 className="font-display text-2xl font-semibold">{station.label}</h2>
        {station.top && <Segmented label={`Kamera yang ditampilkan ${station.label}`} value={view} options={VIEW_OPTIONS} onChange={setView} />}
      </header>
      {kinds.map((k, i) => (
        <StationCard
          key={k}
          station={station}
          camera={k}
          cameras={cameras}
          uiConfig={uiConfig}
          onCamerasChanged={onCamerasChanged}
          // Sekali per meja, di bawah kamera pertama yang ditampilkan
          below={i === 0 && labels ? <EyeLabelStrip station={labels} reveal={reveal} tz={uiConfig.display_tz} /> : undefined}
        />
      ))}
    </div>
  )
}

// Rekaman: status, ringkasan shift dan aksi, lalu kamera per meja. State dibaca dari server tiap 2 detik.
export default function MonitorPage() {
  const { serverNow } = useServerClock()
  const labeling = useLabeling()
  const [reveal, setReveal] = useRevealLabels()
  const [stations, setStations] = useState<StationStatus[] | null>(null)
  const [active, setActive] = useState<Shift | null>(null)
  const [prepared, setPrepared] = useState<Shift[]>([])
  const [chosenId, setChosenId] = useState<string>('')
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [cameras, setCameras] = useState<CameraStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const [st, rec, stopping, prep] = await Promise.all([
        apiGet<StationStatus[]>('/api/admin/stations'),
        apiGet<Shift[]>('/api/admin/shifts?status=recording'),
        apiGet<Shift[]>('/api/admin/shifts?status=stopping'),
        apiGet<Shift[]>('/api/admin/shifts?status=prepared'),
      ])
      setStations(st)
      setActive(rec[0] ?? stopping[0] ?? null)
      // Shift yang disiapkan paling awal = urutan pemakaian yang wajar (shift 1, lalu shift 2).
      setPrepared([...prep].reverse())
      setError(null)
    } catch (err) {
      setError(errorText(err))
    }
  }, [])

  const loadSlow = useCallback(async () => {
    apiGet<SystemStatus>('/api/admin/system').then(setSystem).catch(() => {})
    apiGet<CameraStatus>('/api/admin/cameras').then(setCameras).catch(() => {})
  }, [])

  useEffect(() => {
    load()
    loadSlow()
    const poll = setInterval(load, POLL_MS)
    const pollSlow = setInterval(loadSlow, SYSTEM_POLL_MS)
    return () => {
      clearInterval(poll)
      clearInterval(pollSlow)
    }
  }, [load, loadSlow])

  // Status kunci kamera mengikuti shift: muat ulang saat shift mulai/berhenti.
  useEffect(() => {
    apiGet<CameraStatus>('/api/admin/cameras').then(setCameras).catch(() => {})
  }, [active?.shift_id, active?.status])

  const chosen = prepared.find((s) => s.shift_id === chosenId) ?? prepared[0] ?? null

  // Prasyarat tombol Mulai; server tetap memeriksa ulang
  const startBlockedReason = useMemo(() => {
    if (!stations) return 'Memuat status meja…'
    const mtxError = stations.find((s) => s.stream_error)?.stream_error
    if (mtxError) return `MediaMTX tidak bisa dihubungi: ${mtxError}`
    const notReady = stations.filter((s) => !s.stream?.available).map((s) => s.label)
    if (notReady.length) return 'Tidak semua kamera wajah siap. Periksa koneksi sebelum mulai.'
    if (system && !system.disk.enough) return `Sisa disk ${system.disk.free_gb} GB di bawah ambang ${system.disk.min_free_gb} GB`
    return null
  }, [stations, system])

  const status = active?.status === 'recording' ? (
    <span className="flex items-center gap-2 font-display text-xl font-semibold text-bad">
      <span aria-hidden="true" className="size-4 rounded-full bg-bad" />
      Sedang merekam…
    </span>
  ) : active?.status === 'stopping' ? (
    <span className="font-semibold text-warn">Menghentikan rekaman…</span>
  ) : chosen ? (
    <span>Siap merekam</span>
  ) : (
    <span>Belum ada shift yang disiapkan</span>
  )

  return (
    <>
      <PageHeader
        title="Rekaman"
        sub={status}
        actions={
          labeling.some((s) => s.worker) && (
            <Segmented
              label="Label awal"
              value={reveal ? 'show' : 'hide'}
              onChange={(v) => setReveal(v === 'show')}
              options={[
                { value: 'hide', label: 'Label disembunyikan' },
                { value: 'show', label: 'Tampilkan label' },
              ]}
            />
          )
        }
      />
      {error && (
        <div className="mb-4">
          <Notice tone="bad">Tidak dapat memuat status dari server: {error}</Notice>
        </div>
      )}

      {active ? (
        <ShiftControls shift={active} serverNow={serverNow} onChanged={load} linkToDetail />
      ) : chosen ? (
        <div className="flex flex-col gap-3">
          {prepared.length > 1 && (
            <div className="max-w-sm">
              <Field label="Shift berikutnya">
                <Select value={chosen.shift_id} onChange={(e) => setChosenId(e.target.value)}>
                  {prepared.map((s) => (
                    <option key={s.shift_id} value={s.shift_id}>
                      {s.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          )}
          <ShiftControls shift={chosen} serverNow={serverNow} onChanged={load} linkToDetail startBlockedReason={startBlockedReason} />
        </div>
      ) : (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <h2 className="text-lg font-semibold">Belum ada shift yang disiapkan</h2>
            <Link to="/admin/shift" className={buttonClass('primary')}>
              Atur shift
            </Link>
          </div>
        </Card>
      )}

      <div className="mt-8 grid gap-6 xl:grid-cols-2">
        {stations?.map((s) => (
          <DeskColumn
            key={s.name}
            station={s}
            cameras={cameras}
            onCamerasChanged={setCameras}
            labels={labeling.find((l) => l.station === s.name)}
            reveal={reveal}
          />
        ))}
      </div>
    </>
  )
}
