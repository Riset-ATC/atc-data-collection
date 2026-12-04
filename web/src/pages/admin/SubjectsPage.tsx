import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Button, Card, cx, Field, Input, Notice, PageHeader, tableClass } from '../../components/ui'
import { apiGet, apiPost, type Subject } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { useAdmin } from './AdminLayout'

// Partisipan anonim (arsitektur §16). subject_id dibuat sistem; nama asli TIDAK disimpan di sini.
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
      <PageHeader title="Partisipan" sub="ID dibuat sistem. Jangan tulis nama asli; catat pemetaan nama ↔ ID di luar sistem." />
      <div className="flex flex-col gap-6">
        <Card title="Tambah partisipan">
          <form className="flex flex-wrap items-end gap-3" onSubmit={submit}>
            <Field label="Catatan (opsional): inisial atau alias" className="min-w-[240px] flex-1 sm:max-w-md">
              <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={80} />
            </Field>
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? 'Membuat…' : 'Buat ID partisipan'}
            </Button>
          </form>
          {created && (
            <div className="mt-4">
              <Notice tone="ok">
                Dibuat: <code>{created.subject_id}</code>
                {created.note ? ` (${created.note})` : ''}.
              </Notice>
            </div>
          )}
          {error && (
            <div className="mt-4">
              <Notice tone="bad">{error}</Notice>
            </div>
          )}
        </Card>

        <Card title="Daftar partisipan" bodyClassName="px-0 pb-2" actions={subjects && <span className="text-sm text-muted">{subjects.length} orang</span>}>
          {!subjects && !error && <p className="px-5 text-muted">Memuat…</p>}
          {subjects && subjects.length === 0 && <p className="px-5 pb-3 text-muted">Belum ada partisipan.</p>}
          {subjects && subjects.length > 0 && (
            <div className="overflow-x-auto">
              <table className={tableClass.table}>
                <thead>
                  <tr>
                    <th className={cx(tableClass.th, 'pl-5')}>ID</th>
                    <th className={tableClass.th}>Catatan</th>
                    <th className={tableClass.th}>Dibuat ({uiConfig.display_tz})</th>
                  </tr>
                </thead>
                <tbody>
                  {subjects.map((s) => (
                    <tr key={s.subject_id}>
                      <td className={cx(tableClass.td, 'pl-5')}>
                        <code>{s.subject_id}</code>
                      </td>
                      <td className={tableClass.td}>{s.note ?? <span className="text-muted">—</span>}</td>
                      <td className={cx(tableClass.td, 'tabular')}>{formatDateTime(s.created_at, uiConfig.display_tz)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  )
}
