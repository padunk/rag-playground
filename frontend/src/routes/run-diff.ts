import type { Run } from '../api/client'

export interface ConfigRow {
  label: string
  a: string
  b: string
  changed: boolean
}

const show = (v: unknown): string => {
  if (v === null || v === undefined) return '—'
  if (Array.isArray(v)) return JSON.stringify(v)
  return String(v)
}

/** Flatten the knobs of a run into labelled values. Missing sections show as '—'. */
export function configEntries(run: Run): [string, string][] {
  const c = run.config
  const ix = c.index
  const llm = c.llm
  return [
    ['Question', show(c.query)],
    ['Splitter', show(ix?.chunking.splitter)],
    ['Chunk size', show(ix?.chunking.chunk_size)],
    ['Overlap', show(ix?.chunking.overlap)],
    ['Separators', show(ix?.chunking.separators)],
    ['Embedder', show(ix?.embedder)],
    ['Top-k', show(c.k)],
    ['Multi-query', show(c.multi_query)],
    ['Query translator', show(c.translator)],
    ['LLM provider', show(llm?.provider)],
    ['LLM model', show(llm?.model)],
    ['Base URL', show(llm?.base_url)],
  ]
}

export function diffConfig(a: Run, b: Run): ConfigRow[] {
  const ea = configEntries(a)
  const eb = new Map(configEntries(b))
  return ea.map(([label, av]) => {
    const bv = eb.get(label) ?? '—'
    return { label, a: av, b: bv, changed: av !== bv }
  })
}

/** Hits present in one run's retrieval but not the other (by chunk id). */
export function hitOverlap(a: Run, b: Run) {
  const ia = new Set(a.trace.hits.map((h) => h.chunk_id))
  const ib = new Set(b.trace.hits.map((h) => h.chunk_id))
  return {
    shared: [...ia].filter((id) => ib.has(id)).length,
    onlyA: [...ia].filter((id) => !ib.has(id)).length,
    onlyB: [...ib].filter((id) => !ia.has(id)).length,
  }
}
