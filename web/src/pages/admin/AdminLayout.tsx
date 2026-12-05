import { Activity, ClipboardList, Eye, EyeOff, LogOut, Menu, Server, Users, Video, CalendarClock } from 'lucide-react'
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation, useOutletContext } from 'react-router'
import towerUrl from '../../components/icon/tower.png'
import { Button, cx } from '../../components/ui'
import { ApiError, apiGet, apiPost, type Me, type Shift, type StationStatus, type SystemStatus, type UiConfig } from '../../lib/api'
import { formatClock, useServerClock } from '../../lib/useServerClock'

export interface AdminContext {
  me: Me
  uiConfig: UiConfig
}

export function useAdmin(): AdminContext {
  return useOutletContext<AdminContext>()
}

const SIDEBAR_KEY = 'atc.sidebar.open'

// ---- Login ------------------------------------------------------------------------

const SWEEP_MS = 520
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/**
 * Login 45:55 (Figma 6/12). Masuk: panel biru menyapu ke kanan menutup layar, lalu dashboard tampil.
 * Keluar (sweepIn): halaman login dibuka dengan panel biru penuh lalu menyapu ke kiri kembali ke 45%.
 */
function LoginPage({ onLoggedIn, error: initialError, sweepIn = false }: { onLoggedIn: (me: Me) => void; error: string | null; sweepIn?: boolean }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [error, setError] = useState<string | null>(initialError)
  const [busy, setBusy] = useState(false)
  const [full, setFull] = useState(sweepIn && !reducedMotion())

  useEffect(() => {
    if (!full || busy) return
    const id = requestAnimationFrame(() => requestAnimationFrame(() => setFull(false)))
    return () => cancelAnimationFrame(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const me = await apiPost<Me>('/api/auth/login', { username, password })
      const wide = window.matchMedia('(min-width: 1024px)').matches
      if (reducedMotion() || !wide) return onLoggedIn(me)
      setFull(true)
      setTimeout(() => onLoggedIn(me), SWEEP_MS)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setBusy(false)
    }
  }

  return (
    <div className="relative min-h-screen overflow-hidden bg-surface">
      <aside
        style={{ width: full ? '100%' : '45%', transition: `width ${SWEEP_MS}ms cubic-bezier(0.65, 0, 0.35, 1)` }}
        className="absolute inset-y-0 left-0 z-20 hidden flex-col justify-center overflow-hidden bg-panel lg:flex"
      >
        <div className="w-[min(45vw,720px)] px-[5.5vw]">
          <h1 className="font-display text-[36px] font-semibold leading-[1.1] xl:text-[44px] tracking-[-0.02em] text-white">
            ATC
            <br />
            Data Collection
          </h1>
          <p className="mt-6 text-lg leading-relaxed text-white">
            Platform pengumpulan data multimodal untuk penelitian kelelahan dan beban kerja pada operator Air Traffic Controller (ATC).
          </p>
        </div>
      </aside>
      <main className="relative flex min-h-screen items-center overflow-hidden px-6 py-12 sm:px-14 lg:ml-[45%] lg:px-[6vw]">
        {/* Sisi kanan gambar dipotong 9% (ada potongan lingkaran di tepinya), lalu digeser agar tetap menempel tepi layar. */}
        <img src={towerUrl} alt="" className="pointer-events-none absolute bottom-0 right-0 h-[72%] translate-x-[9.5%] select-none [clip-path:inset(0_9%_0_0)]" />
        <form onSubmit={submit} className="relative w-full max-w-[600px] animate-enter">
          <p className="mb-2 font-display text-sm font-semibold text-muted lg:hidden">ATC Data Collection</p>
          <h2 className="font-display text-[36px] font-semibold leading-tight">Login</h2>
          <div className="mt-8 flex flex-col gap-5">
            <label className="flex flex-col gap-2 text-[15px] font-semibold">
              Username
              <input
                className="h-12 rounded-[var(--radius-control)] border border-line-strong bg-surface px-4 text-base font-normal"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />
            </label>
            <label className="flex flex-col gap-2 text-[15px] font-semibold">
              Password
              <span className="relative">
                <input
                  className="h-12 w-full rounded-[var(--radius-control)] border border-line-strong bg-surface px-4 pr-12 text-base font-normal"
                  type={show ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShow(!show)}
                  aria-label={show ? 'Sembunyikan password' : 'Tampilkan password'}
                  className="absolute right-1 top-1 grid size-10 place-items-center rounded-[6px] text-ink hover:bg-sunken"
                >
                  {show ? <Eye size={20} strokeWidth={1.75} /> : <EyeOff size={20} strokeWidth={1.75} />}
                </button>
              </span>
            </label>
          </div>
          {error && <p role="alert" className="mt-4 text-sm font-medium text-bad">{error}</p>}
          <Button type="submit" variant="primary" size="lg" className="mt-8 h-12 w-full text-base" disabled={busy}>
            {busy ? 'Memproses…' : 'Login'}
          </Button>
        </form>
      </main>
    </div>
  )
}

// ---- Status global di top bar -------------------------------------------------------

function useGlobalStatus() {
  const [recording, setRecording] = useState<Shift | null>(null)
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [mtx, setMtx] = useState<'ok' | 'down' | null>(null)

  useEffect(() => {
    let alive = true
    const fast = () => {
      apiGet<Shift[]>('/api/admin/shifts?status=recording')
        .then((r) => alive && setRecording(r[0] ?? null))
        .catch(() => {})
      apiGet<StationStatus[]>('/api/admin/stations')
        .then((s) => alive && setMtx(s.some((x) => x.stream_error) ? 'down' : 'ok'))
        .catch(() => alive && setMtx(null))
    }
    const slow = () => apiGet<SystemStatus>('/api/admin/system').then((s) => alive && setSystem(s)).catch(() => {})
    fast()
    slow()
    const t1 = setInterval(fast, 5000)
    const t2 = setInterval(slow, 30_000)
    return () => {
      alive = false
      clearInterval(t1)
      clearInterval(t2)
    }
  }, [])
  return { recording, system, mtx }
}

function Readout({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-0.5 text-center leading-tight">
      <span className="text-[12px] font-medium text-white/70">{label}</span>
      <span className="tabular text-[16px] font-semibold text-white">{children}</span>
    </div>
  )
}

function TopBar({ uiConfig, open, onToggle }: { uiConfig: UiConfig; open: boolean; onToggle: () => void }) {
  const { serverNow } = useServerClock()
  const { recording, system, mtx } = useGlobalStatus()
  return (
    <header className="sticky top-0 z-30 flex h-16 items-center gap-4 bg-chrome px-4 text-white lg:px-6">
      <div className={cx('flex items-center gap-3 transition-[width] duration-200', open ? 'lg:w-[224px]' : '')}>
        <button
          type="button"
          onClick={onToggle}
          aria-label={open ? 'Tutup menu' : 'Buka menu'}
          aria-expanded={open}
          className="grid size-10 place-items-center rounded-[var(--radius-control)] hover:bg-white/10"
        >
          <Menu size={22} strokeWidth={1.75} />
        </button>
        <span className="font-display text-[15px] font-semibold whitespace-nowrap">ATC Data Collection</span>
      </div>
      {recording && (
        <span
          className="flex items-center gap-2 rounded-full bg-white px-3 py-1 font-display text-[15px] font-semibold text-bad"
          title={`${recording.label} sedang merekam`}
        >
          <span aria-hidden="true" className="size-2.5 rounded-full bg-bad" />
          REC
        </span>
      )}
      <div className="ml-auto hidden items-center gap-10 md:flex">
        <Readout label="Jam Server">{formatClock(serverNow, uiConfig.display_tz)}</Readout>
        <Readout label="Disk Kosong">
          {system ? <span className={system.disk.enough ? '' : 'text-[#ffb4a8]'}>{system.disk.free_gb.toFixed(1)} GB</span> : '—'}
        </Readout>
        <Readout label="MediaMTX">
          {mtx === null ? (
            '—'
          ) : mtx === 'ok' ? (
            <span className="inline-flex items-center gap-1.5 text-[#8ee0b0]">
              <span aria-hidden="true" className="size-2 rounded-full bg-current" />
              Terhubung
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 text-[#ffb4a8]">
              <span aria-hidden="true" className="size-2 rotate-45 bg-current" />
              Terputus
            </span>
          )}
        </Readout>
      </div>
    </header>
  )
}

// ---- Sidebar ------------------------------------------------------------------------

const NAV: { group: string; items: { to: string; label: string; icon: typeof Video; end?: boolean }[] }[] = [
  {
    group: 'Monitor',
    items: [
      { to: '/admin', label: 'Rekaman', icon: Video, end: true },
      { to: '/admin/aktivitas', label: 'Aktivitas', icon: Activity },
      { to: '/admin/sistem', label: 'Sistem', icon: Server },
    ],
  },
  {
    group: 'Manajemen',
    items: [
      { to: '/admin/shift', label: 'Atur Shift', icon: CalendarClock },
      { to: '/admin/partisipan', label: 'Partisipan', icon: Users },
      { to: '/admin/kuesioner-pvt', label: 'Kuisioner dan PVT', icon: ClipboardList },
    ],
  },
]

function Sidebar({ me, onLogout, onNavigate }: { me: Me; onLogout: () => void; onNavigate: () => void }) {
  return (
    <nav aria-label="Menu utama" className="flex h-full flex-col gap-6 px-3 py-5">
      {NAV.map((g) => (
        <div key={g.group}>
          <p className="px-3 pb-2 text-[13px] font-medium text-muted">{g.group}</p>
          <ul className="flex flex-col gap-1">
            {g.items.map((it) => (
              <li key={it.to}>
                <NavLink
                  to={it.to}
                  end={it.end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cx(
                      'flex h-11 items-center gap-3 rounded-[var(--radius-control)] px-3 text-[15px] font-semibold no-underline transition-colors',
                      isActive ? 'bg-action text-white' : 'text-ink hover:bg-sunken',
                    )
                  }
                >
                  <it.icon size={19} strokeWidth={1.75} aria-hidden="true" />
                  {it.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <div className="mt-auto flex items-center justify-between rounded-[var(--radius-control)] bg-sunken px-3 py-2">
        <span className="font-semibold">{me.username}</span>
        <button
          type="button"
          onClick={onLogout}
          aria-label="Keluar"
          title="Keluar"
          className="grid size-10 place-items-center rounded-[var(--radius-control)] text-ink hover:bg-sunken"
        >
          <LogOut size={20} strokeWidth={1.75} />
        </button>
      </div>
    </nav>
  )
}

// ---- Layout -------------------------------------------------------------------------

// Semua halaman /admin wajib login (C4–C5). State login dibaca dari server (/api/auth/me).
export default function AdminLayout() {
  const { pathname } = useLocation()
  const [me, setMe] = useState<Me | null>(null)
  const [checked, setChecked] = useState(false)
  const [uiConfig, setUiConfig] = useState<UiConfig | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(() => localStorage.getItem(SIDEBAR_KEY) !== 'false')
  const [overlay, setOverlay] = useState(false) // layar < 1024 px: sidebar sebagai overlay

  const loadMe = useCallback(async () => {
    try {
      setMe(await apiGet<Me>('/api/auth/me'))
      setError(null)
    } catch (err) {
      setMe(null)
      if (!(err instanceof ApiError && err.status === 401)) setError(err instanceof Error ? err.message : String(err))
    } finally {
      setChecked(true)
    }
  }, [])

  useEffect(() => {
    loadMe()
    apiGet<UiConfig>('/api/ui-config')
      .then(setUiConfig)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)))
  }, [loadMe])

  const toggle = () => {
    if (window.matchMedia('(max-width: 1023px)').matches) return setOverlay(!overlay)
    localStorage.setItem(SIDEBAR_KEY, String(!open))
    setOpen(!open)
  }

  const [loggedOut, setLoggedOut] = useState(false)

  async function logout() {
    await apiPost('/api/auth/logout')
    setLoggedOut(true)
    setMe(null)
  }

  if (!checked || !uiConfig) {
    return <p className="p-8 text-muted">{error ? `Tidak dapat terhubung ke server: ${error}` : 'Memuat…'}</p>
  }
  if (!me) return <LoginPage onLoggedIn={setMe} error={error} sweepIn={loggedOut} />

  const context: AdminContext = { me, uiConfig }
  return (
    <div className="min-h-screen animate-enter">
      <TopBar uiConfig={uiConfig} open={open} onToggle={toggle} />
      <div className="flex min-h-[calc(100vh-4rem)]">
        {/* desktop: sidebar dalam alur halaman, bisa dilipat */}
        <aside
          className={cx('hidden shrink-0 self-stretch bg-surface transition-[width] duration-200 lg:block', open ? 'w-[248px]' : 'w-0')}
          aria-hidden={!open}
        >
          {open && (
            <div className="sticky top-16 h-[calc(100vh-4rem)] overflow-y-auto">
              <Sidebar me={me} onLogout={logout} onNavigate={() => {}} />
            </div>
          )}
        </aside>
        {/* layar kecil: overlay */}
        {overlay && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <button className="absolute inset-0 bg-ink/40 animate-fade" aria-label="Tutup menu" onClick={() => setOverlay(false)} />
            <aside className="relative h-full w-[272px] bg-surface shadow-xl animate-enter">
              <Sidebar me={me} onLogout={logout} onNavigate={() => setOverlay(false)} />
            </aside>
          </div>
        )}
        <main className="min-w-0 flex-1 px-5 py-7 lg:px-9">
          <div key={pathname} className="mx-auto max-w-[1480px] animate-enter">
            <Outlet context={context} />
          </div>
        </main>
      </div>
    </div>
  )
}
