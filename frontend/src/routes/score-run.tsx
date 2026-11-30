import { useMutation, useQueryClient } from '@tanstack/react-query'
import { scoreRun } from '../api/client'
import { loadSettings } from './llm-settings'

export const SCORE_LABELS: Record<string, string> = {
  faithfulness: 'Faithfulness',
  context_relevance: 'Context relevance',
  answer_relevance: 'Answer relevance',
}

export interface Judge {
  provider: string
  model: string
  base_url?: string | null
}

/** 'same' | 'different' | 'unknown' (a run scored before judges were recorded). */
export function compareJudges(a?: Judge | null, b?: Judge | null): 'same' | 'different' | 'unknown' {
  if (!a || !b) return 'unknown'
  const norm = (u?: string | null) => (u ?? '').trim().replace(/\/+$/, '')
  return a.provider === b.provider && a.model === b.model && norm(a.base_url) === norm(b.base_url)
    ? 'same'
    : 'different'
}

export function ScoreBadges({
  scores,
  judge,
}: {
  scores: Record<string, number> | null | undefined
  judge?: Judge | null
}) {
  if (!scores) return null
  return (
    <span data-testid="scores" className="mt-1 flex flex-wrap gap-x-3 text-xs text-slate-700">
      {Object.entries(SCORE_LABELS).map(([key, label]) =>
        key in scores ? (
          <span key={key}>
            {label}: <b>{scores[key].toFixed(2)}</b>
          </span>
        ) : null,
      )}
      <span data-testid="judge" className="text-slate-500">
        judge: {judge ? judge.model : 'unknown'}
      </span>
    </span>
  )
}

/** Opt-in LLM-as-judge scoring (D15). Uses the provider and key from the LLM settings form. */
export function ScoreRunButton({ runId }: { runId: string }) {
  const queryClient = useQueryClient()
  const score = useMutation({
    mutationFn: () => {
      const s = loadSettings()
      if (s.model.trim() === '' || s.apiKey.trim() === '') {
        return Promise.reject(new Error('Enter your LLM model and key in the form above first.'))
      }
      return scoreRun(runId, {
        provider: s.provider,
        model: s.model.trim(),
        api_key: s.apiKey.trim(),
        base_url: s.provider === 'openai_compatible' ? s.baseUrl.trim() || null : null,
      })
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ['runs'] }),
        queryClient.invalidateQueries({ queryKey: ['run', runId] }),
      ]),
  })

  return (
    <span className="mt-1 flex flex-col items-start gap-1">
      <button
        type="button"
        disabled={score.isPending}
        onClick={() => score.mutate()}
        className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50 disabled:opacity-50"
      >
        {score.isPending ? 'Scoring…' : 'Score this run'}
      </button>
      <span className="text-xs text-slate-500">
        Uses about 4 extra LLM calls on your key (the judge is the provider you set above).
      </span>
      {score.isError && (
        <span role="alert" className="text-xs text-red-600">
          {score.error.message}
        </span>
      )}
    </span>
  )
}
