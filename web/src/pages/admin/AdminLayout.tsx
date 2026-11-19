import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { NavLink, Outlet, useOutletContext } from 'react-router'
import { ApiError, apiGet, apiPost, type Me, type UiConfig } from '../../lib/api'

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
    <div className="page narrow">
      <header className="header">
        <h1>ATC Video Collection</h1>
        <span className="muted">Masuk peneliti</span>
      </header>
      <form className="card form" onSubmit={submit}>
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

// Semua halaman /admin wajib login (C4–C5). State login dibaca dari server (/api/auth/me).
export default function AdminLayout() {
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
    <div className="page">
      <header className="header">
        <h1>ATC Video Collection</h1>
        <nav className="nav">
          <NavLink to="/admin" end>
            Monitor
          </NavLink>
          <NavLink to="/admin/shift">Shift</NavLink>
          <NavLink to="/admin/subjek">Subjek</NavLink>
        </nav>
        <span className="spacer" />
        <span className="muted small">{me.username}</span>
        <button className="link" onClick={logout}>
          Keluar
        </button>
      </header>
      <Outlet context={context} />
    </div>
  )
}
