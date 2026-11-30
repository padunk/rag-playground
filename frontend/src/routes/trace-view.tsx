import type { AskTrace } from '../api/ask'

export function TraceView({ trace }: { trace: AskTrace }) {
  return (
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
                [{rank + 1}] · {h.file_name} · chunk {h.chunk_index} · matched query{' '}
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
  )
}
