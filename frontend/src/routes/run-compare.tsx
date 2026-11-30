import { useQueries } from '@tanstack/react-query'
import { getRun, type Run } from '../api/client'
import { diffConfig, hitOverlap } from './run-diff'
import { ScoreBadges, compareJudges } from './score-run'
import { TraceView } from './trace-view'

function RunColumn({ run, label }: { run: Run; label: string }) {
  return (
    <div className="min-w-0" data-testid={`run-col-${label}`}>
      <h4 className="text-sm font-semibold">
        Run {label} · <span className="font-normal text-slate-500">{run.status}</span>
      </h4>
      {run.scores ? <ScoreBadges scores={run.scores} judge={run.judge} /> : <p className="text-xs text-slate-500">Not scored.</p>}
      <TraceView trace={{ ...run.trace, k: run.config.k, multi_query: run.config.multi_query, translator: run.config.translator }} />
      <h3 className="mt-4 text-sm font-semibold">Answer</h3>
      {run.answer ? (
        <p data-testid={`run-answer-${label}`} className="mt-1 rounded-md bg-slate-50 p-3 text-sm whitespace-pre-wrap">
          {run.answer}
        </p>
      ) : (
        <p className="mt-1 text-sm text-slate-500">No answer (retrieval only).</p>
      )}
      {run.error && (
        <p role="alert" className="mt-2 text-sm text-red-600">
          {run.error.message}
        </p>
      )}
    </div>
  )
}

export function RunCompare({ idA, idB }: { idA: string; idB: string }) {
  const [qa, qb] = useQueries({
    queries: [idA, idB].map((id) => ({ queryKey: ['run', id], queryFn: () => getRun(id), staleTime: Infinity })),
  })
  if (qa.isError || qb.isError) {
    return (
      <p role="alert" className="mt-3 text-sm text-red-600">
        Could not load one of the selected runs.
      </p>
    )
  }
  if (!qa.data || !qb.data) return <p className="mt-3 text-sm text-slate-500">Loading runs…</p>
  const a = qa.data
  const b = qb.data
  const rows = diffConfig(a, b)
  const changed = rows.filter((r) => r.changed).length
  const overlap = hitOverlap(a, b)

  return (
    <div className="mt-4" data-testid="run-compare">
      <h3 className="text-sm font-semibold">
        Config{' '}
        <span className="font-normal text-slate-500" data-testid="delta-count">
          ({changed === 0 ? 'identical' : `${changed} changed`})
        </span>
      </h3>
      <table className="mt-2 w-full table-fixed border-collapse text-xs">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="w-1/4 py-1 pr-2">Setting</th>
            <th className="w-3/8 py-1 pr-2">Run A</th>
            <th className="w-3/8 py-1">Run B</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.label}
              data-testid="config-row"
              data-changed={r.changed}
              className={r.changed ? 'bg-amber-100 font-medium' : 'text-slate-600'}
            >
              <td className="py-1 pr-2">{r.label}</td>
              <td className="py-1 pr-2 font-mono break-words">{r.a}</td>
              <td className="py-1 font-mono break-words">{r.b}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {a.scores && b.scores && compareJudges(a.judge, b.judge) !== 'same' && (
        <p data-testid="judge-warning" role="note" className="mt-2 text-xs text-amber-700">
          {compareJudges(a.judge, b.judge) === 'different'
            ? 'These runs were scored by different judges, so their scores are not directly comparable.'
            : 'The judge is unknown for at least one of these runs, so their scores may not be comparable.'}
        </p>
      )}
      <p data-testid="overlap" className="mt-3 text-xs text-slate-600">
        Retrieved chunks: {overlap.shared} shared · {overlap.onlyA} only in A · {overlap.onlyB} only in B
      </p>
      <div className="mt-2 grid grid-cols-1 gap-6 md:grid-cols-2">
        <RunColumn run={a} label="A" />
        <RunColumn run={b} label="B" />
      </div>
    </div>
  )
}
