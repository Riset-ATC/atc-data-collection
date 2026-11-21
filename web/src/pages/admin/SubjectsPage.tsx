import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { apiGet, apiPost, type Subject } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { useAdmin } from './AdminLayout'

// Subjek anonim (arsitektur §16). subject_id dibuat sistem; nama asli TIDAK disimpan di sini.
export default function SubjectsPage() {
  const { uiConfig } = useAdmin()
  const [subjects, setSubjects] = useState<Subject[] | null>(null)
  const [note, setNote] = useState('')
  const [created, setCreated] = useState<Subject | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setSubjects(await apiGet<Subject[]>('/api/admin/subjects'))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const subject = await apiPost<Subject>('/api/admin/subjects', { note: note.trim() || null })
      setCreated(subject)
      setNote('')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <section className="card">
        <h2>Buat subjek</h2>
        <form className="form inline" onSubmit={submit}>
          <label>
            Catatan (opsional, tanpa nama asli — mis. inisial/alias)
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={80} />
          </label>
          <button type="submit" disabled={busy}>
            {busy ? 'Membuat…' : 'Buat subject_id'}
          </button>
        </form>
        {created && (
          <p className="ok">
            Subjek dibuat: <span className="mono">{created.subject_id}</span>. Catat pemetaan nama ↔ subject_id di luar
            sistem ini.
          </p>
        )}
        {error && <p className="error">{error}</p>}
      </section>

      <section className="card">
        <h2>Daftar subjek</h2>
        {!subjects && !error && <p className="muted">Memuat…</p>}
        {subjects && subjects.length === 0 && <p className="muted">Belum ada subjek.</p>}
        {subjects && subjects.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>subject_id</th>
                <th>Catatan</th>
                <th>Dibuat ({uiConfig.display_tz})</th>
              </tr>
            </thead>
            <tbody>
              {subjects.map((s) => (
                <tr key={s.subject_id}>
                  <td className="mono">{s.subject_id}</td>
                  <td>{s.note ?? <span className="muted">—</span>}</td>
                  <td>{formatDateTime(s.created_at, uiConfig.display_tz)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}
