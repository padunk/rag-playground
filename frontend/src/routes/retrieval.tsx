import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getIndex, retrieveChunks } from '../api/client'
import { LlmSettingsForm } from './llm-settings-form'
import { loadSettings, saveSettings, type LlmSettings } from './llm-settings'
import { TraceView } from './trace-view'
import { useAsk } from './use-ask'

export function RetrievalPanel() {
  const index = useQuery({ queryKey: ['index'], queryFn: getIndex })
  const [query, setQuery] = useState('')
  const [k, setK] = useState(4)
  const [multiQuery, setMultiQuery] = useState(true)
  const [llm, setLlm] = useState<LlmSettings>(loadSettings)
  useEffect(() => saveSettings(llm), [llm])

  const queryClient = useQueryClient()
  const retrieval = useMutation({
    mutationFn: () => retrieveChunks({ query: query.trim(), k, multi_query: multiQuery }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['runs'] }),
  })
  const ask = useAsk()
  // Every finished query is a new Run; refresh history when the server announces it.
  useEffect(() => {
    if (ask.runId || ask.status === 'done' || ask.status === 'error') {
      void queryClient.invalidateQueries({ queryKey: ['runs'] })
    }
  }, [ask.runId, ask.status, queryClient])

  if (!index.data || index.data.vector_count === 0) return null

  const kValid = Number.isInteger(k) && k >= 1 && k <= 50
  const base = query.trim() !== '' && kValid
  const busy = retrieval.isPending || ask.status === 'streaming'
  const canRetrieve = base && !busy
  const canAsk = base && !busy && llm.model.trim() !== '' && llm.apiKey.trim() !== ''
  const trace = ask.trace ?? retrieval.data

  const runRetrieve = () => {
    ask.reset()
    retrieval.mutate()
  }
  const runAsk = () => {
    retrieval.reset()
    ask.start({
      query: query.trim(),
      k,
      multi_query: multiQuery,
      provider: llm.provider,
      model: llm.model.trim(),
      api_key: llm.apiKey.trim(),
      base_url: llm.provider === 'openai_compatible' ? llm.baseUrl.trim() || null : null,
    })
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">Retrieval &amp; answer</h2>
      <p className="mt-1 text-sm text-slate-500">
        Retrieve shows what the retriever finds. Ask also streams an answer from your LLM, grounded
        in those chunks, below the trace.
      </p>

      <form
        className="mt-4 flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (canAsk) runAsk()
          else if (canRetrieve) runRetrieve()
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
          <div className="ml-auto flex gap-2">
            <button
              type="button"
              onClick={runRetrieve}
              disabled={!canRetrieve}
              className="rounded-md border border-slate-300 px-3 py-1.5 font-medium disabled:opacity-50"
            >
              {retrieval.isPending ? 'Retrieving…' : 'Retrieve'}
            </button>
            <button
              type="button"
              onClick={runAsk}
              disabled={!canAsk}
              className="rounded-md bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-50"
            >
              {ask.status === 'streaming' ? 'Answering…' : 'Ask'}
            </button>
          </div>
        </div>
        {!kValid && (
          <p role="alert" className="text-red-600">
            Top-k must be a whole number from 1 to 50.
          </p>
        )}
      </form>

      <LlmSettingsForm value={llm} onChange={setLlm} />

      {retrieval.isError && (
        <p role="alert" className="mt-3 text-sm text-red-600">
          {retrieval.error instanceof Error ? retrieval.error.message : 'Retrieval failed.'}
        </p>
      )}

      {trace && <TraceView trace={trace} />}

      {ask.status !== 'idle' && (
        <div className="mt-4" data-testid="answer">
          <h3 className="text-sm font-semibold">Answer</h3>
          <p
            data-testid="answer-text"
            aria-live="polite"
            className="mt-1 rounded-md bg-slate-50 p-3 text-sm whitespace-pre-wrap"
          >
            {ask.answer}
            {ask.status === 'streaming' && <span className="animate-pulse">▍</span>}
          </p>
          {ask.error && (
            <p role="alert" data-testid="answer-error" className="mt-2 text-sm text-red-600">
              {ask.error.message}
            </p>
          )}
        </div>
      )}
    </section>
  )
}
