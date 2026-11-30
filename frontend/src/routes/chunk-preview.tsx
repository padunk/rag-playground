import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { buildIndex, getIndex, listFiles, previewChunks } from '../api/client'
import {
  DEFAULT_SEPARATORS_TEXT,
  buildSegments,
  makeSlicer,
  parseSeparators,
  validateKnobs,
} from './chunk-utils'

const MAX_RENDERED_CHUNKS = 100
const DEBOUNCE_MS = 250

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms)
    return () => clearTimeout(id)
  }, [value, ms])
  return debounced
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : 'Preview failed.'
}

export function ChunkPreviewPanel() {
  const files = useQuery({ queryKey: ['files'], queryFn: listFiles })
  const [picked, setPicked] = useState<string>('')
  const [splitter, setSplitter] = useState('recursive_character')
  const [chunkSize, setChunkSize] = useState(1000)
  const [overlap, setOverlap] = useState(200)
  const [separatorsText, setSeparatorsText] = useState(DEFAULT_SEPARATORS_TEXT)

  const fileId = picked || files.data?.[0]?.id || ''

  const live = useMemo(
    () => ({
      splitter,
      chunk_size: chunkSize,
      overlap,
      separators: parseSeparators(separatorsText),
    }),
    [splitter, chunkSize, overlap, separatorsText],
  )
  const params = useDebounced(live, DEBOUNCE_MS)
  // Validate the same debounced values that are sent, so a stale (invalid) request never fires.
  const knobError = validateKnobs(params.chunk_size, params.overlap)
  const liveError = validateKnobs(chunkSize, overlap)

  const queryClient = useQueryClient()
  const indexStatus = useQuery({ queryKey: ['index'], queryFn: getIndex })
  const indexMutation = useMutation({
    mutationFn: () => buildIndex(live),
    onSuccess: (result) => queryClient.setQueryData(['index'], result),
  })
  const indexed = indexMutation.data ?? indexStatus.data

  const preview = useQuery({
    queryKey: ['chunk-preview', fileId, params],
    queryFn: () => previewChunks(fileId, params),
    enabled: fileId !== '' && knobError === null,
    placeholderData: (prev) => prev,
  })

  if (files.isSuccess && files.data.length === 0) {
    return null
  }
  if (!files.data) return null

  const data = preview.data
  const shown = data?.chunks.slice(0, MAX_RENDERED_CHUNKS) ?? []
  const segments = data ? buildSegments(shown) : []
  const slice = data ? makeSlicer(data.text) : () => ''
  const chunkStarts = new Set(shown.map((c) => c.start))

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">Chunk preview</h2>
      <p className="mt-1 text-sm text-slate-500">
        Tune the splitter and see exactly where each chunk starts and ends. Embedding happens only when you press Embed & index.
      </p>

      <div className="mt-4 grid grid-cols-2 gap-4 text-sm">
        <label className="col-span-2 flex flex-col gap-1">
          <span className="font-medium">Document</span>
          <select
            value={fileId}
            onChange={(e) => setPicked(e.target.value)}
            className="rounded-md border border-slate-300 px-2 py-1"
          >
            {files.data.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </select>
        </label>
        <label className="col-span-2 flex flex-col gap-1">
          <span className="font-medium">Splitter</span>
          <select
            value={splitter}
            onChange={(e) => setSplitter(e.target.value)}
            className="rounded-md border border-slate-300 px-2 py-1"
          >
            <option value="recursive_character">Recursive character</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="font-medium">Chunk size (characters)</span>
          <input
            type="number"
            min={1}
            value={chunkSize}
            onChange={(e) => setChunkSize(e.target.valueAsNumber)}
            className="rounded-md border border-slate-300 px-2 py-1"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="font-medium">Overlap (characters)</span>
          <input
            type="number"
            min={0}
            value={overlap}
            onChange={(e) => setOverlap(e.target.valueAsNumber)}
            className="rounded-md border border-slate-300 px-2 py-1"
          />
        </label>
        <label className="col-span-2 flex flex-col gap-1">
          <span className="font-medium">Separators (one per line, tried in order; \n and \t allowed)</span>
          <textarea
            rows={4}
            value={separatorsText}
            onChange={(e) => setSeparatorsText(e.target.value)}
            className="rounded-md border border-slate-300 px-2 py-1 font-mono"
          />
        </label>
      </div>

      <div className="mt-4 flex items-center gap-3 text-sm">
        <button
          type="button"
          onClick={() => indexMutation.mutate()}
          disabled={liveError !== null || indexMutation.isPending}
          className="rounded-md bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-50"
        >
          {indexMutation.isPending ? 'Embedding…' : 'Embed & index'}
        </button>
        {indexMutation.isPending && (
          <span role="status" className="text-slate-500">
            Embedding all chunks locally on CPU. The first run downloads the model, so it can take a minute.
          </span>
        )}
        {!indexMutation.isPending && indexed && (indexed.vector_count > 0 || indexMutation.isSuccess) && (
          <span data-testid="index-count" className="text-emerald-700">
            {indexed.vector_count} vectors indexed ({indexed.model})
          </span>
        )}
      </div>
      {indexMutation.isError && (
        <p role="alert" className="mt-2 text-sm text-red-600">
          {errorMessage(indexMutation.error)}
        </p>
      )}

      {liveError && (
        <p role="alert" className="mt-3 text-sm text-red-600">
          {liveError}
        </p>
      )}
      {preview.isError && !knobError && !liveError && (
        <p role="alert" className="mt-3 text-sm text-red-600">
          {errorMessage(preview.error)}
        </p>
      )}

      {data && (
        <div className="mt-4">
          <p data-testid="chunk-stats" className="text-sm text-slate-700">
            {data.chunk_count} chunks · min {data.min_size} · avg {data.avg_size} · max{' '}
            {data.max_size} characters
          </p>
          {data.chunk_count === 0 && (
            <p className="mt-2 text-sm text-slate-500">This document has no text to chunk.</p>
          )}
          {data.chunk_count > MAX_RENDERED_CHUNKS && (
            <p className="mt-1 text-xs text-slate-500">
              Showing the first {MAX_RENDERED_CHUNKS} chunks.
            </p>
          )}
          <div
            data-testid="chunk-document"
            className="mt-3 max-h-96 overflow-auto rounded-md border border-slate-200 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap"
          >
            {segments.map((seg) => {
              const overlapping = seg.chunks.length > 1
              const first = seg.chunks[0]
              const startsChunk = chunkStarts.has(seg.start)
              const tone = overlapping
                ? 'bg-amber-200'
                : first % 2 === 0
                  ? 'bg-sky-100'
                  : 'bg-emerald-100'
              return (
                <span
                  key={`${seg.start}-${seg.end}`}
                  data-testid="chunk-segment"
                  data-chunks={seg.chunks.join(',')}
                  data-overlap={overlapping}
                  className={`${tone} ${startsChunk ? 'border-l-2 border-slate-700' : ''}`}
                >
                  {slice(seg.start, seg.end)}
                </span>
              )
            })}
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Alternating blue/green are distinct chunks; amber is text shared by two chunks (overlap).
          </p>
        </div>
      )}
    </section>
  )
}
