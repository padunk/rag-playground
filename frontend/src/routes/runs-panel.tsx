import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { listRuns } from '../api/client'
import { RunCompare } from './run-compare'
import { ScoreBadges, ScoreRunButton } from './score-run'

export function RunsPanel() {
  const runs = useQuery({ queryKey: ['runs'], queryFn: listRuns })
  // Up to two selected run ids; picking a third drops the oldest pick.
  const [picked, setPicked] = useState<string[]>([])

  if (!runs.data || runs.data.length === 0) return null

  // Ignore picks for runs that no longer exist (e.g. evicted).
  const valid = picked.filter((id) => runs.data.some((r) => r.id === id))
  // Toggle against the valid picks so a stale id can't push a visible pick out of the window.
  const toggle = (id: string) =>
    setPicked(valid.includes(id) ? valid.filter((x) => x !== id) : [...valid, id].slice(-2))

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">Run history</h2>
      <p className="mt-1 text-sm text-slate-500">
        Every query is saved as an immutable run. Pick two to compare them side by side.
      </p>
      <ul className="mt-3 flex flex-col gap-2">
        {runs.data.map((r) => (
          <li key={r.id} data-testid="run-item" className="rounded-md border border-slate-200 p-2 text-sm">
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                aria-label={`Select run: ${r.query}`}
                checked={valid.includes(r.id)}
                onChange={() => toggle(r.id)}
                className="mt-1"
              />
              <span className="min-w-0 flex-1">
                <span className="block font-medium break-words">{r.query}</span>
                <span className="block text-xs text-slate-500">
                  {new Date(r.created_at).toLocaleTimeString()} · {r.status} · {r.hit_count} chunks
                  {r.model ? ` · ${r.model}` : ''}
                </span>
                {r.answer_preview && (
                  <span className="mt-1 block text-xs text-slate-600 break-words">{r.answer_preview}</span>
                )}
              </span>
            </label>
            <div className="ml-6">
              {r.scores ? (
                <ScoreBadges scores={r.scores} judge={r.judge} />
              ) : (
                r.status === 'answered' && <ScoreRunButton runId={r.id} />
              )}
            </div>
          </li>
        ))}
      </ul>
      {valid.length === 2 ? (
        <RunCompare idA={valid[0]} idB={valid[1]} />
      ) : (
        <p className="mt-3 text-xs text-slate-500">Select two runs to compare.</p>
      )}
    </section>
  )
}
