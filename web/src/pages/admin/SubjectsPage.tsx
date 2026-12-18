import { useCallback, useEffect, useState, type FormEvent } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { Pencil, Trash2 } from 'lucide-react'
import { Button, Card, cx, Field, Input, Notice, PageHeader, tableClass } from '../../components/ui'
import ConfirmDialog from '../../components/ConfirmDialog'
import { apiDelete, apiGet, apiPost, apiPut, errorText, type Subject } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { useAdmin } from './AdminLayout'

// Partisipan: subject_id dibuat sistem, nama atau alias disimpan sebagai catatan
export default function SubjectsPage() {
  const { uiConfig } = useAdmin()
  const [subjects, setSubjects] = useState<Subject[] | null>(null)
  const [note, setNote] = useState('')
  const [created, setCreated] = useState<Subject | null>(null)
  const [editing, setEditing] = useState<Subject | null>(null)
  const [editingNote, setEditingNote] = useState('')
  const [deleting, setDeleting] = useState<Subject | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setSubjects(await apiGet<Subject[]>('/api/admin/subjects'))
      setError(null)
    } catch (err) {
      setError(errorText(err))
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
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  async function updateSubject(e: FormEvent) {
    e.preventDefault()
    if (!editing) return
    setBusy(true)
    setActionError(null)
    try {
      await apiPut<Subject>(`/api/admin/subjects/${editing.subject_id}`, {
        note: editingNote.trim() || null,
      })
      await load()
      setEditing(null)
    } catch (err) {
      setActionError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  async function deleteSubject() {
    if (!deleting) return
    setBusy(true)
    setActionError(null)
    try {
      await apiDelete(`/api/admin/subjects/${deleting.subject_id}`)
      await load()
      setDeleting(null)
    } catch (err) {
      setActionError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader title="Partisipan" />
      <div className="flex flex-col gap-6">
        <Card title="Tambah partisipan">
          <form className="flex flex-wrap items-end gap-3" onSubmit={submit}>
            <Field label="Catatan (opsional)" className="min-w-[240px] flex-1 sm:max-w-md">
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
                    <th className={cx(tableClass.th, 'pr-5')}>Aksi</th>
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
                      <td className={cx(tableClass.td, 'pr-5')}>
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            onClick={() => {
                              setActionError(null)
                              setEditingNote(s.note ?? '')
                              setEditing(s)
                            }}
                            aria-label={`Edit partisipan ${s.subject_id}`}
                          >
                            <Pencil size={15} strokeWidth={1.75} />
                            Edit
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() => {
                              setActionError(null)
                              setDeleting(s)
                            }}
                            aria-label={`Hapus partisipan ${s.subject_id}`}
                          >
                            <Trash2 size={15} strokeWidth={1.75} />
                            Hapus
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
      {editing && (
        <Dialog.Root open onOpenChange={(open) => !open && !busy && setEditing(null)}>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-40 bg-ink/40 animate-fade" />
            <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[min(480px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-[var(--radius-card)] border border-line bg-surface p-6 shadow-[0_20px_60px_rgba(48,52,58,0.25)] animate-enter">
              <Dialog.Title className="font-display text-xl font-semibold">Edit partisipan</Dialog.Title>
              <Dialog.Description className="mt-2 text-sm text-muted">
                ID partisipan tidak berubah; hanya catatannya yang diperbarui.
              </Dialog.Description>
              <form className="mt-5 flex flex-col gap-4" onSubmit={updateSubject}>
                <Field label="ID partisipan">
                  <Input value={editing.subject_id} readOnly />
                </Field>
                <Field label="Catatan (opsional)">
                  <Input value={editingNote} onChange={(e) => setEditingNote(e.target.value)} maxLength={80} />
                </Field>
                {actionError && <Notice tone="bad">{actionError}</Notice>}
                <div className="flex justify-end gap-3">
                  <Button onClick={() => setEditing(null)} disabled={busy}>Batal</Button>
                  <Button type="submit" variant="primary" disabled={busy}>
                    {busy ? 'Menyimpan…' : 'Simpan perubahan'}
                  </Button>
                </div>
              </form>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      )}
      {deleting && (
        <ConfirmDialog
          title={`Hapus partisipan ${deleting.subject_id}?`}
          confirmLabel="Hapus partisipan"
          danger
          busy={busy}
          onConfirm={deleteSubject}
          onCancel={() => setDeleting(null)}
        >
          <p>Penghapusan hanya bisa dilakukan jika partisipan belum pernah dipakai pada shift, PVT, atau pelabelan.</p>
          {actionError && <Notice tone="bad">{actionError}</Notice>}
        </ConfirmDialog>
      )}
    </>
  )
}
