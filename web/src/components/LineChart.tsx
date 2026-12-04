import { useEffect, useMemo, useRef, useState } from 'react'

// Grafik garis SVG ringan untuk halaman Sistem (redesign 4/12, mengikuti skill dataviz):
// satu sumbu y, garis 2px, grid hairline, crosshair + tooltip saat hover, legenda (≥2 seri) berisi nilai
// terakhir sebagai label yang terlihat (dua warna seri di bawah 3:1 terhadap latar → wajib ada label teks).

export interface Series {
  key: string
  label: string
  color: string
  values: (number | null)[]
}

interface Props {
  times: number[] // epoch detik, urut naik
  /** Lebar jendela waktu (detik); sumbu x selalu [akhir − jendela, akhir]. */
  windowS: number
  /** Selisih antar-titik lebih dari ini (detik) = data terputus, garis tidak disambung. */
  gapS?: number
  series: Series[]
  yMax: number
  unit: string
  timeZone: string
  height?: number
  /** Isi area di bawah garis (hanya untuk satu seri). */
  area?: boolean
  ariaLabel: string
}

const PAD = { top: 12, right: 16, bottom: 28, left: 40 }

function hhmm(epochS: number, tz: string): string {
  return new Intl.DateTimeFormat('id-ID', { timeZone: tz, hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(epochS * 1000))
}

function fmt(v: number | null, unit: string): string {
  return v == null ? '—' : `${Math.round(v * 10) / 10}${unit}`
}

/** Batas atas & langkah tick yang bulat (1/2/2.5/5 × 10^n), 4–5 garis grid. */
function niceScale(max: number): { top: number; step: number } {
  const raw = Math.max(max, 1) / 4
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((st) => st >= raw) ?? raw
  return { top: Math.ceil(max / step) * step, step }
}

export default function LineChart({ times, windowS, gapS, series, yMax: yMaxIn, unit, timeZone, height = 180, area, ariaLabel }: Props) {
  const wrap = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(600)
  const [hover, setHover] = useState<number | null>(null)

  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(240, e.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const n = times.length
  const innerW = width - PAD.left - PAD.right
  const innerH = height - PAD.top - PAD.bottom
  const end = n ? times[n - 1] : Date.now() / 1000
  const start = end - windowS
  const xt = (t: number) => PAD.left + ((t - start) / windowS) * innerW
  const x = (i: number) => xt(times[i])
  const { top: yMax, step } = niceScale(yMaxIn)
  const y = (v: number) => PAD.top + innerH - (Math.min(v, yMax) / yMax) * innerH
  const ticks = Array.from({ length: Math.round(yMax / step) + 1 }, (_, i) => Math.round(i * step * 100) / 100)
  // Label waktu tiap 15 menit, rata ke jam dinding.
  const QUARTER = 900
  const xTicks: number[] = []
  for (let t = Math.ceil(start / QUARTER) * QUARTER; t <= end; t += QUARTER) xTicks.push(t)

  const paths = useMemo(
    () =>
      series.map((s) => {
        let d = ''
        let pen = false
        s.values.forEach((v, i) => {
          if (v == null || times[i] < start) {
            pen = false
            return
          }
          if (gapS && i > 0 && times[i] - times[i - 1] > gapS) pen = false
          d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
          pen = true
        })
        return d
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [series, times, width, height, yMax, windowS, gapS],
  )

  function onMove(e: React.PointerEvent<SVGSVGElement>) {
    if (n === 0) return
    const rect = e.currentTarget.getBoundingClientRect()
    const t = start + ((e.clientX - rect.left - PAD.left) / innerW) * windowS
    let best = 0
    for (let i = 1; i < n; i++) if (Math.abs(times[i] - t) < Math.abs(times[best] - t)) best = i
    setHover(best)
  }

  const last = (s: Series) => [...s.values].reverse().find((v) => v != null) ?? null

  return (
    <div ref={wrap} className="relative w-full">
      {series.length > 1 && (
        <ul className="mb-2 flex flex-wrap gap-x-5 gap-y-1 text-[13px]" aria-label="Legenda">
          {series.map((s) => (
            <li key={s.key} className="flex items-center gap-2">
              <span aria-hidden="true" className="h-[3px] w-4 rounded-full" style={{ background: s.color }} />
              <span>{s.label}</span>
              <span className="tabular font-semibold">{fmt(last(s), unit)}</span>
            </li>
          ))}
        </ul>
      )}
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={ariaLabel}
        className="block touch-none select-none"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--color-line)" strokeWidth="1" />
            <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end" className="fill-muted text-[11px] tabular">
              {t}
            </text>
          </g>
        ))}
        {xTicks.map((t) => (
          <text key={t} x={xt(t)} y={height - 8} textAnchor="middle" className="fill-muted text-[11px] tabular">
            {hhmm(t, timeZone)}
          </text>
        ))}
        {area &&
          series.length === 1 &&
          paths[0] &&
          series[0].values.some((v) => v != null) && (
            <path
              d={`${paths[0]}L${x(n - 1)},${y(0)}L${x(series[0].values.findIndex((v, i) => v != null && times[i] >= start))},${y(0)}Z`}
              fill={series[0].color}
              opacity="0.12"
            />
          )}
        {series.map((s, k) => (
          <path key={s.key} d={paths[k]} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        ))}
        {hover != null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + innerH} stroke="var(--color-muted)" strokeWidth="1" />
            {series.map((s) =>
              s.values[hover] != null ? (
                <circle key={s.key} cx={x(hover)} cy={y(s.values[hover]!)} r="4" fill={s.color} stroke="var(--color-surface)" strokeWidth="2" />
              ) : null,
            )}
          </g>
        )}
        {!series.some((s) => s.values.some((v) => v != null)) && (
          <text x={width / 2} y={height / 2} textAnchor="middle" className="fill-muted text-[13px]">
            Belum ada data
          </text>
        )}
      </svg>
      {hover != null && (
        <div
          className="pointer-events-none absolute top-8 z-10 whitespace-nowrap rounded-[8px] border border-line bg-surface px-3 py-2 text-[13px] shadow-[0_6px_20px_rgba(48,52,58,0.15)]"
          // Di separuh kanan, tooltip pindah ke kiri crosshair agar tidak menutupi garis terbaru.
          style={x(hover) > width / 2 ? { right: width - x(hover) + 12 } : { left: x(hover) + 12 }}
        >
          <p className="tabular mb-1 font-semibold">{hhmm(times[hover], timeZone)}</p>
          {series.map((s) => (
            <p key={s.key} className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-1.5">
                <span aria-hidden="true" className="size-2 rounded-full" style={{ background: s.color }} />
                {s.label}
              </span>
              <span className="tabular font-semibold">{fmt(s.values[hover], unit)}</span>
            </p>
          ))}
        </div>
      )}
    </div>
  )
}
