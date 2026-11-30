import { useState, type ChangeEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { listFiles, uploadFile } from '../api/client'

const MAX_FILES = 10
const ACCEPT = '.pdf,.txt,.md'

type Attempt = {
  key: number
  name: string
  status: 'queued' | 'uploading' | 'accepted' | 'rejected'
  message?: string
}

function errorMessage(err: unknown): string {
  if (err && typeof err === 'object' && 'message' in err) {
    return String((err as { message: unknown }).message)
  }
  return 'Upload failed.'
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function UploadPanel() {
  const queryClient = useQueryClient()
  const files = useQuery({ queryKey: ['files'], queryFn: listFiles })
  const upload = useMutation({ mutationFn: uploadFile })
  const [attempts, setAttempts] = useState<Attempt[]>([])
  const [busy, setBusy] = useState(false)

  const count = files.data?.length ?? 0
  const full = count >= MAX_FILES

  function patch(key: number, change: Partial<Attempt>) {
    setAttempts((prev) => prev.map((a) => (a.key === key ? { ...a, ...change } : a)))
  }

  async function handlePick(e: ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(e.target.files ?? [])
    e.target.value = ''
    if (picked.length === 0) return

    setAttempts(picked.map((file, key) => ({ key, name: file.name, status: 'queued' })))
    setBusy(true)
    for (const [key, file] of picked.entries()) {
      patch(key, { status: 'uploading' })
      try {
        const rec = await upload.mutateAsync(file)
        patch(key, {
          status: 'accepted',
          message: `${rec.chars.toLocaleString()} characters extracted`,
        })
      } catch (err) {
        patch(key, { status: 'rejected', message: errorMessage(err) })
      }
      await queryClient.invalidateQueries({ queryKey: ['files'] })
    }
    setBusy(false)
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">Your documents</h2>
      <p className="mt-1 text-sm text-slate-500">
        PDF, TXT or MD · up to 5 MB each · {MAX_FILES} files per session
      </p>

      <label className="mt-4 block">
        <span className="sr-only">Choose files</span>
        <input
          type="file"
          accept={ACCEPT}
          multiple
          disabled={busy || full}
          onChange={handlePick}
          className="block w-full text-sm file:mr-4 file:rounded-md file:border-0 file:bg-slate-900 file:px-4 file:py-2 file:text-white disabled:opacity-50"
        />
      </label>
      {full && (
        <p className="mt-2 text-sm text-amber-700">
          This session is full ({MAX_FILES} files). Start a new session to upload more.
        </p>
      )}

      {attempts.length > 0 && (
        <ul className="mt-4 space-y-2" aria-label="Upload progress">
          {attempts.map((a) => (
            <li key={a.key} data-testid="upload-attempt" data-status={a.status} className="text-sm">
              <span className="font-medium">{a.name}</span>{' '}
              {a.status === 'queued' && <span className="text-slate-500">Queued</span>}
              {a.status === 'uploading' && <span className="text-slate-500">Uploading…</span>}
              {a.status === 'accepted' && (
                <span className="text-emerald-600">Accepted · {a.message}</span>
              )}
              {a.status === 'rejected' && (
                <span className="text-red-600">Rejected · {a.message}</span>
              )}
            </li>
          ))}
        </ul>
      )}

      <div className="mt-6">
        <h3 className="text-sm font-semibold text-slate-700">In this session</h3>
        {files.isLoading && <p className="mt-2 text-sm text-slate-500">Loading files…</p>}
        {files.isError && (
          <p className="mt-2 text-sm text-red-600">
            Could not load files: {errorMessage(files.error)}
          </p>
        )}
        {files.data && files.data.length === 0 && (
          <p className="mt-2 text-sm text-slate-500" data-testid="files-empty">
            No files yet. Upload a PDF, TXT or MD file to get started.
          </p>
        )}
        {files.data && files.data.length > 0 && (
          <ul className="mt-2 divide-y divide-slate-100" data-testid="files-list">
            {files.data.map((f) => (
              <li key={f.id} className="flex justify-between py-2 text-sm">
                <span>{f.name}</span>
                <span className="text-slate-500">
                  {formatBytes(f.size)} · {f.chars.toLocaleString()} chars
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
