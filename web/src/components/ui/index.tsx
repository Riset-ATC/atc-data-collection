// Komponen dasar dashboard (redesign 4/12), gaya shadcn tanpa dependensi besar: Tailwind + token di styles.css.
// Aturan: status selalu warna + bentuk + kata; aksi utama biru-batu; bahaya merah outline; target ≥ 36 px.
import type { ButtonHTMLAttributes, ReactNode, SelectHTMLAttributes, InputHTMLAttributes, LabelHTMLAttributes } from 'react'

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(' ')
}

type Variant = 'primary' | 'secondary' | 'danger' | 'destructive' | 'ghost'
type Size = 'sm' | 'md' | 'lg' | 'icon'

const VARIANT: Record<Variant, string> = {
  primary: 'bg-action text-white border border-action hover:bg-action-hover',
  secondary: 'bg-surface text-ink border border-line-strong hover:bg-sunken',
  danger: 'bg-surface text-bad border border-bad hover:bg-bad-soft',
  // Hanya untuk tombol konfirmasi terakhir di dialog (Hentikan/Batalkan).
  destructive: 'bg-bad text-white border border-bad hover:brightness-95',
  ghost: 'bg-transparent text-action border border-transparent hover:bg-action-soft',
}
const SIZE: Record<Size, string> = {
  sm: 'h-9 px-3 text-sm',
  md: 'h-10 px-4 text-[15px]',
  lg: 'h-12 px-5 text-base',
  /** Tombol ikon saja (40×40); wajib aria-label. */
  icon: 'size-10 p-0',
}

export function buttonClass(variant: Variant = 'secondary', size: Size = 'md', extra?: string): string {
  return cx(
    'inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] font-semibold whitespace-nowrap',
    'transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45 no-underline',
    VARIANT[variant],
    SIZE[size],
    extra,
  )
}

export function Button({
  variant = 'secondary',
  size = 'md',
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }) {
  return <button type="button" className={buttonClass(variant, size, className)} {...rest} />
}

export function Card({ title, actions, children, className, bodyClassName }: {
  title?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
}) {
  return (
    <section className={cx('rounded-[var(--radius-card)] border border-line bg-surface', className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 px-5 pt-4">
          {title && <h2 className="text-base font-semibold">{title}</h2>}
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cx('px-5 pb-5', title || actions ? 'pt-3' : 'pt-5', bodyClassName)}>{children}</div>
    </section>
  )
}

export type Tone = 'ok' | 'warn' | 'bad' | 'neutral' | 'info'

const TONE: Record<Tone, string> = {
  ok: 'bg-ok-soft text-ok',
  warn: 'bg-warn-soft text-warn',
  bad: 'bg-bad-soft text-bad',
  neutral: 'bg-sunken text-muted border border-line',
  info: 'bg-action-soft text-action',
}

/** Penanda bentuk (redundan dengan warna): bulat = baik, persegi = perhatian, segitiga = masalah. */
export function Mark({ tone, className }: { tone: Tone; className?: string }) {
  if (tone === 'bad')
    return <span aria-hidden="true" className={cx('inline-block h-[9px] w-[10px] bg-current [clip-path:polygon(50%_0,100%_100%,0_100%)]', className)} />
  if (tone === 'warn') return <span aria-hidden="true" className={cx('inline-block size-2 rounded-[2px] bg-current', className)} />
  return <span aria-hidden="true" className={cx('inline-block size-2 rounded-full bg-current', className)} />
}

export function Pill({ tone = 'neutral', children, mark = true, className }: { tone?: Tone; children: ReactNode; mark?: boolean; className?: string }) {
  return (
    <span className={cx('inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[13px] font-medium whitespace-nowrap', TONE[tone], className)}>
      {mark && <Mark tone={tone} />}
      {children}
    </span>
  )
}

/** Teks status berwarna dengan penanda bentuk (untuk baris kv / top bar). */
export function StatusText({ tone, children }: { tone: Tone; children: ReactNode }) {
  const color = tone === 'ok' ? 'text-ok' : tone === 'bad' ? 'text-bad' : tone === 'warn' ? 'text-warn' : 'text-muted'
  return (
    <span className={cx('inline-flex items-center gap-1.5 font-semibold', color)}>
      <Mark tone={tone} />
      {children}
    </span>
  )
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T
  options: { value: T; label: string }[]
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-[var(--radius-control)] border border-line-strong bg-surface p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={cx(
            'h-8 rounded-[6px] px-3 text-sm transition-colors',
            value === o.value ? 'bg-action text-white font-semibold' : 'text-ink hover:bg-sunken',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

const FIELD = 'h-10 w-full rounded-[var(--radius-control)] border border-line-strong bg-surface px-3 text-[15px] disabled:bg-sunken disabled:text-muted'

export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={cx(FIELD, 'pr-8', props.className)} />
}

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={cx(FIELD, props.className)} />
}

export function Field({ label, hint, children, ...rest }: LabelHTMLAttributes<HTMLLabelElement> & { label: ReactNode; hint?: ReactNode }) {
  return (
    <label {...rest} className={cx('flex flex-col gap-1.5 text-sm font-medium', rest.className)}>
      {label}
      {children}
      {hint && <span className="text-[13px] font-normal text-muted">{hint}</span>}
    </label>
  )
}

/** Angka utama + label + satuan (kartu ringkasan & Monitoring Video). */
export function Metric({ label, value, unit, sub, className, valueClassName }: {
  label: ReactNode
  value: ReactNode
  unit?: ReactNode
  sub?: ReactNode
  className?: string
  valueClassName?: string
}) {
  return (
    <div className={cx('flex min-w-0 flex-col', className)}>
      <span className="text-sm text-muted">{label}</span>
      <span className={cx('tabular font-display text-2xl font-semibold leading-tight', valueClassName)}>
        {value}
        {unit && <span className="ml-1 font-sans text-sm font-normal text-muted">{unit}</span>}
      </span>
      {sub && <span className="tabular text-[13px] text-muted">{sub}</span>}
    </div>
  )
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="font-display text-[32px] font-semibold leading-tight tracking-[-0.01em]">{title}</h1>
        {sub && <div className="mt-1 text-[15px] text-muted">{sub}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
    </header>
  )
}

export function Notice({ tone = 'info', children }: { tone?: Tone; children: ReactNode }) {
  return (
    <div role={tone === 'bad' ? 'alert' : 'status'} className={cx('flex items-start gap-2 rounded-[var(--radius-control)] px-4 py-3 text-sm', TONE[tone])}>
      <Mark tone={tone} className="mt-[7px] shrink-0" />
      <div className="min-w-0">{children}</div>
    </div>
  )
}

export const tableClass = {
  table: 'w-full border-collapse text-sm',
  th: 'sticky top-0 z-[1] bg-surface px-3 py-2.5 text-left text-[13px] font-semibold text-muted border-b border-line',
  td: 'px-3 py-3 border-b border-line align-top',
}

const SHIFT_TONE: Record<string, Tone> = {
  prepared: 'info',
  recording: 'bad',
  stopping: 'warn',
  finalized: 'ok',
  cancelled: 'neutral',
  error: 'bad',
}
const SHIFT_LABEL: Record<string, string> = {
  prepared: 'Siap',
  recording: 'Merekam',
  stopping: 'Menghentikan',
  finalized: 'Selesai',
  cancelled: 'Dibatalkan',
  error: 'Error',
}

/** Status shift: merah hanya untuk "Merekam" (sama dengan REC di top bar) dan "Error" (segitiga). */
export function ShiftStatusPill({ status, testMode }: { status: string; testMode?: boolean }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {status === 'recording' ? (
        <Pill tone="bad" mark={false}>
          <span aria-hidden="true" className="inline-block size-2 rounded-full bg-current" />
          Merekam
        </Pill>
      ) : (
        <Pill tone={SHIFT_TONE[status] ?? 'neutral'}>{SHIFT_LABEL[status] ?? status}</Pill>
      )}
      {testMode && (
        <Pill tone="warn" mark={false}>
          Mode uji
        </Pill>
      )}
    </span>
  )
}
