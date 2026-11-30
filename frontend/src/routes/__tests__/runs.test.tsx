import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Run, RunSummary } from '../../api/client'
import { getIndex, getRun, listRuns, retrieveChunks, scoreRun } from '../../api/client'
import { RunsPanel } from '../runs-panel'
import { RetrievalPanel } from '../retrieval'
import { diffConfig, hitOverlap } from '../run-diff'

vi.mock('../../api/client', () => ({
  getIndex: vi.fn(),
  retrieveChunks: vi.fn(),
  listRuns: vi.fn(),
  getRun: vi.fn(),
  scoreRun: vi.fn(),
}))

const hit = (id: string, score: number) => ({
  chunk_id: id,
  file_id: 'f',
  file_name: 'doc.txt',
  chunk_index: Number(id.split(':')[1]),
  start: 0,
  end: 3,
  text: `text ${id}`,
  score,
  matched_queries: [0],
})

function makeRun(id: string, over: { chunk?: number; k?: number; model?: string; answer?: string | null; hits?: string[] } = {}): Run {
  return {
    id,
    created_at: '2026-11-30T10:00:00.000+00:00',
    config: {
      query: `question ${id}`,
      k: over.k ?? 4,
      multi_query: true,
      translator: 'multi_query_rules',
      index: {
        chunking: { splitter: 'recursive_character', chunk_size: over.chunk ?? 500, overlap: 50, separators: ['\n'] },
        embedder: 'bge',
      },
      llm: over.model ? { provider: 'openai_compatible', model: over.model, base_url: null } : null,
    },
    trace: { queries: ['q'], hits: (over.hits ?? ['f:0']).map((h, i) => hit(h, 0.9 - i / 10)) },
    answer: over.answer === undefined ? null : over.answer,
    status: over.answer ? 'answered' : 'retrieved',
    error: null,
    scores: null,
  } as Run
}

const summary = (r: Run): RunSummary => ({
  id: r.id,
  created_at: r.created_at,
  query: r.config.query,
  status: r.status,
  answer_preview: r.answer,
  hit_count: r.trace.hits.length,
  model: r.config.llm?.model ?? null,
  scores: r.scores ?? null,
})

const A = makeRun('a', { chunk: 500, model: 'gpt-a', answer: 'Answer from A', hits: ['f:0', 'f:1'] })
const B = makeRun('b', { chunk: 1000, model: 'gpt-a', answer: 'Answer from B', hits: ['f:1', 'f:2'] })

const listMock = vi.mocked(listRuns)
const getRunMock = vi.mocked(getRun)

function wrap(ui: React.ReactElement, client?: QueryClient) {
  const qc = client ?? new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

beforeEach(() => {
  localStorage.clear()
  vi.mocked(getIndex).mockResolvedValue({ vector_count: 2, file_count: 1, model: 'bge' })
  vi.mocked(retrieveChunks).mockReset()
  listMock.mockReset()
  getRunMock.mockReset()
  getRunMock.mockImplementation(async (id) => (id === 'a' ? A : B))
})

describe('diffConfig / hitOverlap', () => {
  it('marks only the changed settings', () => {
    const rows = diffConfig(A, B)
    expect(rows.filter((r) => r.changed).map((r) => r.label)).toEqual(['Question', 'Chunk size'])
    const chunk = rows.find((r) => r.label === 'Chunk size')!
    expect([chunk.a, chunk.b]).toEqual(['500', '1000'])
  })
  it('shows missing sections as a dash', () => {
    const rows = diffConfig(makeRun('x'), makeRun('y', { model: 'm' }))
    expect(rows.find((r) => r.label === 'LLM model')).toMatchObject({ a: '—', b: 'm', changed: true })
  })
  it('counts shared and unique chunks', () => {
    expect(hitOverlap(A, B)).toEqual({ shared: 1, onlyA: 1, onlyB: 1 })
  })
})

describe('RunsPanel', () => {
  it('is hidden with no runs', async () => {
    listMock.mockResolvedValue([])
    wrap(<RunsPanel />)
    await waitFor(() => expect(listMock).toHaveBeenCalled())
    expect(screen.queryByText('Run history')).toBeNull()
  })

  it('lists runs in the order given and compares two side by side with deltas highlighted', async () => {
    listMock.mockResolvedValue([summary(B), summary(A)])
    wrap(<RunsPanel />)
    const items = await screen.findAllByTestId('run-item')
    expect(items.map((i) => within(i).getByText(/question/).textContent)).toEqual(['question b', 'question a'])
    expect(screen.getByText('Select two runs to compare.')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Select run: question a'))
    fireEvent.click(screen.getByLabelText('Select run: question b'))

    const compare = await screen.findByTestId('run-compare')
    expect(within(compare).getByTestId('delta-count')).toHaveTextContent('2 changed')
    const changed = within(compare).getAllByTestId('config-row').filter((r) => r.dataset.changed === 'true')
    expect(changed.map((r) => within(r).getAllByRole('cell')[0].textContent)).toEqual(['Question', 'Chunk size'])
    expect(within(screen.getByTestId('run-col-A')).getByTestId('run-answer-A')).toHaveTextContent('Answer from A')
    expect(within(screen.getByTestId('run-col-B')).getByTestId('run-answer-B')).toHaveTextContent('Answer from B')
    expect(screen.getByTestId('overlap')).toHaveTextContent('1 shared · 1 only in A · 1 only in B')
  })

  it('keeps at most two selected (a third replaces the oldest)', async () => {
    const C = makeRun('c', { answer: 'Answer from C' })
    getRunMock.mockImplementation(async (id) => ({ a: A, b: B, c: C })[id as 'a'])
    listMock.mockResolvedValue([summary(C), summary(B), summary(A)])
    wrap(<RunsPanel />)
    fireEvent.click(await screen.findByLabelText('Select run: question a'))
    fireEvent.click(screen.getByLabelText('Select run: question b'))
    fireEvent.click(screen.getByLabelText('Select run: question c'))
    expect(screen.getByLabelText('Select run: question a')).not.toBeChecked()
    // Remaining pair is (b, c) in pick order: column A shows b, column B shows c.
    expect(await screen.findByTestId('run-answer-A')).toHaveTextContent('Answer from B')
    expect(screen.getByTestId('run-answer-B')).toHaveTextContent('Answer from C')
  })

  it('shows a retrieval-only run without an answer', async () => {
    const R = makeRun('r')
    getRunMock.mockImplementation(async (id) => (id === 'a' ? A : R))
    listMock.mockResolvedValue([summary(R), summary(A)])
    wrap(<RunsPanel />)
    fireEvent.click(await screen.findByLabelText('Select run: question a'))
    fireEvent.click(screen.getByLabelText('Select run: question r'))
    expect(await screen.findByText('No answer (retrieval only).')).toBeInTheDocument()
  })

  it('reports a failure to load a selected run', async () => {
    getRunMock.mockRejectedValue(new Error('boom'))
    listMock.mockResolvedValue([summary(B), summary(A)])
    wrap(<RunsPanel />)
    fireEvent.click(await screen.findByLabelText('Select run: question a'))
    fireEvent.click(screen.getByLabelText('Select run: question b'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load')
  })
})

describe('history invalidation', () => {
  it('a new retrieval refreshes the run history', async () => {
    listMock.mockResolvedValueOnce([]).mockResolvedValue([summary(A)])
    vi.mocked(retrieveChunks).mockResolvedValue({
      run_id: 'a',
      queries: ['q'],
      k: 4,
      multi_query: true,
      translator: 'multi_query_rules',
      hits: [],
    } as never)
    wrap(
      <>
        <RetrievalPanel />
        <RunsPanel />
      </>,
    )
    fireEvent.change(await screen.findByLabelText('Question'), { target: { value: 'question a' } })
    expect(screen.queryByText('Run history')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Retrieve' }))
    expect(await screen.findByText('Run history')).toBeInTheDocument()
    expect(listMock).toHaveBeenCalledTimes(2)
  })
})

describe('Score this run', () => {
  const SCORES = { faithfulness: 0.5, context_relevance: 1, answer_relevance: 0.75 }
  const saveLlm = (over = {}) =>
    localStorage.setItem(
      'rag-playground.llm',
      JSON.stringify({ provider: 'openai_compatible', baseUrl: 'https://x/v1', model: 'm', apiKey: 'sk-k', ...over }),
    )

  it('shows cost-aware copy and refuses to call the API until a model and key are set', async () => {
    listMock.mockResolvedValue([summary(A)])
    wrap(<RunsPanel />)
    const btn = await screen.findByRole('button', { name: 'Score this run' })
    expect(screen.getByText(/extra LLM calls on your key/)).toBeInTheDocument()
    fireEvent.click(btn)
    expect(await screen.findByRole('alert')).toHaveTextContent('model and key')
    expect(scoreRun).not.toHaveBeenCalled()
  })

  it('does not offer scoring for retrieval-only runs', async () => {
    listMock.mockResolvedValue([summary(makeRun('r'))])
    wrap(<RunsPanel />)
    await screen.findByTestId('run-item')
    expect(screen.queryByRole('button', { name: 'Score this run' })).toBeNull()
  })

  it('scores only on click, sends the stored key, then shows the scores', async () => {
    saveLlm()
    listMock.mockResolvedValueOnce([summary(A)]).mockResolvedValue([{ ...summary(A), scores: SCORES }])
    vi.mocked(scoreRun).mockResolvedValue({ ...A, scores: SCORES })
    wrap(<RunsPanel />)
    const btn = await screen.findByRole('button', { name: 'Score this run' })
    expect(scoreRun).not.toHaveBeenCalled()
    fireEvent.click(btn)
    await waitFor(() =>
      expect(scoreRun).toHaveBeenCalledWith('a', {
        provider: 'openai_compatible',
        model: 'm',
        api_key: 'sk-k',
        base_url: 'https://x/v1',
      }),
    )
    const badges = await screen.findByTestId('scores')
    expect(badges).toHaveTextContent('Faithfulness: 0.50')
    expect(badges).toHaveTextContent('Answer relevance: 0.75')
    expect(screen.queryByRole('button', { name: 'Score this run' })).toBeNull()
  })

  it('shows a failure and lets the user retry', async () => {
    saveLlm()
    listMock.mockResolvedValue([summary(A)])
    vi.mocked(scoreRun).mockRejectedValueOnce(new Error('The provider rejected the API key.'))
    wrap(<RunsPanel />)
    fireEvent.click(await screen.findByRole('button', { name: 'Score this run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('rejected the API key')
    expect(screen.getByRole('button', { name: 'Score this run' })).toBeEnabled()
  })

  it('shows scores (or "Not scored") for each run in compare', async () => {
    const scored = { ...A, scores: SCORES }
    listMock.mockResolvedValue([summary(B), { ...summary(A), scores: SCORES }])
    getRunMock.mockImplementation(async (id) => (id === 'a' ? scored : B))
    wrap(<RunsPanel />)
    const items = await screen.findAllByTestId('run-item')
    fireEvent.click(within(items[0]).getByRole('checkbox'))
    fireEvent.click(within(items[1]).getByRole('checkbox'))
    const cmp = await screen.findByTestId('run-compare')
    expect(within(cmp).queryByTestId('judge-warning')).toBeNull()
    expect(within(cmp).getByTestId('run-col-A')).toHaveTextContent('Not scored')
    expect(within(within(cmp).getByTestId('run-col-B')).getByTestId('scores')).toHaveTextContent('Context relevance: 1.00')
  })

  it('shows the judge and warns when two scored runs had different judges', async () => {
    const j = (model: string) => ({ provider: 'openai_compatible', model, base_url: null })
    const sa = { ...A, scores: SCORES, judge: j('judge-1') }
    const sb = { ...B, scores: SCORES, judge: j('judge-2') }
    listMock.mockResolvedValue([
      { ...summary(B), scores: SCORES, judge: sb.judge },
      { ...summary(A), scores: SCORES, judge: sa.judge },
    ])
    getRunMock.mockImplementation(async (id) => (id === 'a' ? sa : sb))
    wrap(<RunsPanel />)
    const items = await screen.findAllByTestId('run-item')
    expect(within(items[0]).getByTestId('judge')).toHaveTextContent('judge: judge-2')
    fireEvent.click(within(items[0]).getByRole('checkbox'))
    fireEvent.click(within(items[1]).getByRole('checkbox'))
    expect(await screen.findByTestId('judge-warning')).toHaveTextContent('different judges')
  })

  it('says the judge is unknown (rather than different) when a run predates judge recording', async () => {
    const legacy = { ...A, scores: SCORES, judge: null }
    const fresh = { ...B, scores: SCORES, judge: { provider: 'openai_compatible', model: 'j', base_url: null } }
    listMock.mockResolvedValue([summary(B), summary(A)])
    getRunMock.mockImplementation(async (id) => (id === 'a' ? legacy : fresh))
    wrap(<RunsPanel />)
    const items = await screen.findAllByTestId('run-item')
    fireEvent.click(within(items[0]).getByRole('checkbox'))
    fireEvent.click(within(items[1]).getByRole('checkbox'))
    expect(await screen.findByTestId('judge-warning')).toHaveTextContent('judge is unknown')
  })
})
