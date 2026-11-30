import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { getIndex, retrieveChunks } from '../api/client'

export function RetrievalPanel() {
  const index = useQuery({ queryKey: ['index'], queryFn: getIndex })
  const [query, setQuery] = useState('')
  const [k, setK] = useState(4)
  const [multiQuery, setMultiQuery] = useState(true)

  const retrieval = useMutation({
    mutationFn: () => retrieveChunks({ query: query.trim(), k, multi_query: multiQuery }),
  })

  if (!index.data || index.data.vector_count === 0) return null

  const kValid = Number.isInteger(k) && k >= 1 && k <= 50
  const canRun = query.trim() !== '' && kValid && !retrieval.isPending
  const trace = retrieval.data

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">Retrieval</h2>
      <p className="mt-1 text-sm text-slate-500">
        Ask a question and see exactly which chunks the retriever finds. No answer is generated.
      </p>

      <form
        className="mt-4 flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (canRun) retrieval.mutate()
        }}
      >
        <label className="flex flex-col gap-1">
          <span className="font-medium">Question</span>
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="rounded-md border border-slate-300 px-2 py-1"
          />
        </label>
        <div className="flex items-end gap-4">
          <label className="flex flex-col gap-1">
            <span className="font-medium">Top-k</span>
            <input
              type="number"
              min={1}
              max={50}
              value={Number.isNaN(k) ? '' : k}
              onChange={(e) => setK(e.target.valueAsNumber)}
              className="w-20 rounded-md border border-slate-300 px-2 py-1"
            />
          </label>
          <label className="flex items-center gap-2 pb-1">
            <input
              type="checkbox"
              checked={multiQuery}
              onChange={(e) => setMultiQuery(e.target.checked)}
            />
            <span>Multi-query translation</span>
          </label>
          <button
            type="submit"
            disabled={!canRun}
            className="ml-auto rounded-md bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-50"
          >
            {retrieval.isPending ? 'Retrieving…' : 'Retrieve'}
          </button>
        </div>
        {!kValid && (
          <p role="alert" className="text-red-600">
            Top-k must be a whole number from 1 to 50.
          </p>
        )}
      </form>

      {retrieval.isError && (
        <p role="alert" className="mt-3 text-sm text-red-600">
          {retrieval.error instanceof Error ? retrieval.error.message : 'Retrieval failed.'}
        </p>
      )}

      {trace && (
        <div className="mt-4" data-testid="retrieval-trace">
          <h3 className="text-sm font-semibold">
            Queries used ({trace.queries.length}
            {trace.multi_query ? ', multi-query' : ', original only'})
          </h3>
          <ol className="mt-1 list-decimal pl-5 text-sm text-slate-700">
            {trace.queries.map((q, i) => (
              <li key={i} data-testid="trace-query">
                {q}
              </li>
            ))}
          </ol>
          <h3 className="mt-4 text-sm font-semibold">Retrieved chunks ({trace.hits.length})</h3>
          {trace.hits.length === 0 && (
            <p className="mt-1 text-sm text-slate-500">No chunks were retrieved.</p>
          )}
          <ul className="mt-2 flex flex-col gap-2">
            {trace.hits.map((h, rank) => (
              <li
                key={h.chunk_id}
                data-testid="trace-hit"
                className="rounded-md border border-slate-200 p-3 text-sm"
              >
                <div className="flex justify-between text-xs text-slate-500">
                  <span>
                    #{rank + 1} · {h.file_name} · chunk {h.chunk_index} · matched query{' '}
                    {h.matched_queries.map((i) => i + 1).join(', ')}
                  </span>
                  <span data-testid="trace-score" className="font-mono text-slate-800">
                    {h.score.toFixed(3)}
                  </span>
                </div>
                <p className="mt-1 font-mono text-xs whitespace-pre-wrap">{h.text}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
