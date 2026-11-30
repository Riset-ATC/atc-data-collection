import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { NavLink, Outlet, useLocation, useOutletContext } from 'react-router'
import { ApiError, apiGet, apiPost, type Me, type Shift, type UiConfig } from '../../lib/api'
import { formatClock, useServerClock } from '../../lib/useServerClock'

export interface AdminContext {
  me: Me
  uiConfig: UiConfig
}

export function useAdmin(): AdminContext {
  return useOutletContext<AdminContext>()
}

function LoginForm({ onLoggedIn }: { onLoggedIn: (me: Me) => void }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onLoggedIn(await apiPost<Me>('/api/auth/login', { username, password }))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <div className="login-brand">
        <span className="mono">Riset ATC</span>
        <b>Data collection</b>
        <p>Pengambilan data video, kuesioner SP-7, dan PVT untuk riset kelelahan controller.</p>
      </div>
      <form className="login-form" onSubmit={submit}>
        <h1>Masuk peneliti</h1>
        <label>
          Username
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required />
        </label>
        <label>
          Sandi
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy}>
          {busy ? 'Memproses…' : 'Masuk'}
        </button>
      </form>
    </div>
  )
}

// Indikator REC global di header (§16): terlihat dari halaman mana pun.
function RecIndicator() {
  const [recording, setRecording] = useState<Shift | null>(null)
  useEffect(() => {
    let cancelled = false
    const poll = () =>
      apiGet<Shift[]>('/api/admin/shifts?status=recording')
        .then((r) => !cancelled && setRecording(r[0] ?? null))
        .catch(() => {})
    poll()
    const timer = setInterval(poll, 5000)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [])
  if (!recording) return null
  return (
    <span className="nav-rec" title={`${recording.label} (${recording.shift_id})`}>
      REC
    </span>
  )
}

// Jam server di sidebar (terlihat dari halaman mana pun).
function SideClock({ timeZone }: { timeZone: string }) {
  const { serverNow } = useServerClock()
  return <dd className="mono">{formatClock(serverNow, timeZone)}</dd>
}

// Semua halaman /admin wajib login (C4–C5). State login dibaca dari server (/api/auth/me).
export default function AdminLayout() {
  const { pathname } = useLocation()
  const pageTitle = titleFor(pathname)
  const [me, setMe] = useState<Me | null>(null)
  const [checked, setChecked] = useState(false)
  const [uiConfig, setUiConfig] = useState<UiConfig | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadMe = useCallback(async () => {
    try {
      setMe(await apiGet<Me>('/api/auth/me'))
      setError(null)
    } catch (err) {
      setMe(null)
      if (!(err instanceof ApiError && err.status === 401)) {
        setError(err instanceof Error ? err.message : String(err))
      }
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

  async function logout() {
    await apiPost('/api/auth/logout')
    setMe(null)
  }

  if (!checked || !uiConfig) {
    return <p className="page muted">{error ? `Tidak dapat terhubung ke server: ${error}` : 'Memuat…'}</p>
  }
  if (!me) {
    return (
      <>
        {error && <p className="page error">{error}</p>}
        <LoginForm onLoggedIn={setMe} />
      </>
    )
  }

  const context: AdminContext = { me, uiConfig }
  return (
    <div className="app">
      <aside className="side">
        <div className="side-logo">
          <span className="mono">Riset ATC</span>
          <b>Data collection</b>
        </div>
        <nav className="side-nav">
          <NavLink to="/admin" end>
            Monitor <RecIndicator />
          </NavLink>
          <NavLink to="/admin/shift">Shift</NavLink>
          <NavLink to="/admin/subjek">Subjek</NavLink>
          <NavLink to="/admin/tablet">Tablet &amp; PVT</NavLink>
          <NavLink to="/admin/sistem">Sistem</NavLink>
        </nav>
        <dl className="side-readouts">
          <div>
            <dt>Jam server</dt>
            <SideClock timeZone={uiConfig.display_tz} />
          </div>
        </dl>
        <div className="side-account">
          <span>{me.username}</span>
          <button className="link" onClick={logout}>
            Keluar
          </button>
        </div>
      </aside>
      <main className="main">
        {pageTitle && <h1 className="page-title">{pageTitle}</h1>}
        <Outlet context={context} />
      </main>
    </div>
  )
}

// Judul halaman di area utama (Monitor punya kepala sendiri).
function titleFor(pathname: string): string | null {
  if (pathname.startsWith('/admin/shift/')) return 'Detail shift'
  if (pathname.startsWith('/admin/shift')) return 'Shift'
  if (pathname.startsWith('/admin/subjek')) return 'Subjek'
  if (pathname.startsWith('/admin/tablet')) return 'Tablet & PVT'
  if (pathname.startsWith('/admin/sistem')) return 'Sistem'
  return null
}
