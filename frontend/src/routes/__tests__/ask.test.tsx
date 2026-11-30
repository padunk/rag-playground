import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Chunk, Effect, Stream } from 'effect'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { RetrievalPanel } from '../retrieval'
import { getIndex } from '../../api/client'
import { askEvents, sseFrames } from '../../api/ask'
import { idleAsk, reduceAsk } from '../ask-state'

vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client')
  return { ...actual, getIndex: vi.fn(), retrieveChunks: vi.fn() }
})

const trace = {
  queries: ['q'],
  k: 1,
  multi_query: false,
  translator: 'none',
  hits: [
    {
      chunk_id: 'f:0',
      file_id: 'f',
      file_name: 'doc.txt',
      chunk_index: 0,
      start: 0,
      end: 4,
      text: 'text',
      score: 0.8,
      matched_queries: [0],
    },
  ],
}

const frame = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`

function sseResponse(frames: string[], opts: { status?: number } = {}) {
  const enc = new TextEncoder()
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const f of frames) c.enqueue(enc.encode(f))
      c.close()
    },
  })
  return new Response(body, {
    status: opts.status ?? 200,
    headers: { 'content-type': 'text/event-stream' },
  })
}

const params = {
  query: 'q',
  k: 1,
  multi_query: false,
  provider: 'openai_compatible' as const,
  model: 'm',
  api_key: 'sk-test',
  base_url: null,
}

beforeEach(() => {
  localStorage.clear()
  vi.mocked(getIndex).mockResolvedValue({ vector_count: 2, file_count: 1, model: 'bge' })
})
afterEach(() => vi.unstubAllGlobals())

describe('reduceAsk', () => {
  it('accumulates trace, tokens and completion', () => {
    let s = reduceAsk(idleAsk, { event: 'trace', data: trace })
    s = reduceAsk(s, { event: 'token', data: { text: 'Hel' } })
    s = reduceAsk(s, { event: 'token', data: { text: 'lo' } })
    s = reduceAsk(s, { event: 'done', data: {} })
    expect(s).toMatchObject({ status: 'done', answer: 'Hello', trace })
  })
  it('records errors', () => {
    const s = reduceAsk(idleAsk, { event: 'error', data: { code: 'bad_key', message: 'nope' } })
    expect(s).toMatchObject({ status: 'error', error: { code: 'bad_key', message: 'nope' } })
  })
})

describe('sseFrames / askEvents', () => {
  it('folds lines into frames, including multi-line data', async () => {
    const lines = Stream.fromIterable(['event: a', 'data: 1', 'data: 2', '', ': comment', 'data: x', ''])
    const out = await Effect.runPromise(Stream.runCollect(sseFrames(lines)))
    expect(Chunk.toReadonlyArray(out)).toEqual([
      { event: 'a', data: '1\n2' },
      { event: 'message', data: 'x' },
    ])
  })

  it('decodes a full two-phase stream split across arbitrary chunk boundaries', async () => {
    const whole = frame('trace', trace) + frame('token', { text: 'Hi' }) + frame('done', {})
    const pieces = [whole.slice(0, 17), whole.slice(17, 60), whole.slice(60)]
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse(pieces)))
    const events = await Effect.runPromise(Stream.runCollect(askEvents(params)))
    expect(Chunk.toReadonlyArray(events).map((e) => e.event)).toEqual(['trace', 'token', 'done'])
  })

  it('fails on an event that does not match the schema', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse([frame('token', { nope: 1 })])))
    await expect(Effect.runPromise(Stream.runCollect(askEvents(params)))).rejects.toThrow()
  })

  it('surfaces an HTTP error body message', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ code: 'bad_base_url', message: 'Base URL must use https.' }), { status: 422 }),
      ),
    )
    await expect(Effect.runPromise(Stream.runCollect(askEvents(params)))).rejects.toThrow(
      'Base URL must use https.',
    )
  })
})

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <RetrievalPanel />
    </QueryClientProvider>,
  )
}

async function fillAndAsk() {
  fireEvent.change(await screen.findByLabelText('Question'), { target: { value: 'what?' } })
  fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'gpt-x' } })
  fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-test' } })
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
}

describe('Ask UI', () => {
  it('requires a model and key before Ask is enabled', async () => {
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Question'), { target: { value: 'q' } })
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  })

  it('streams the answer below the trace and sends the key in the body', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        sseResponse([
          frame('trace', trace),
          frame('token', { text: 'It is ' }),
          frame('token', { text: '42 [1]' }),
          frame('done', {}),
        ]),
      )
    vi.stubGlobal('fetch', fetchMock)
    renderPanel()
    await fillAndAsk()
    expect(await screen.findByTestId('trace-hit')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('answer-text')).toHaveTextContent('It is 42 [1]'))
    expect(screen.queryByTestId('answer-error')).toBeNull()
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/ask')
    expect(JSON.parse(init.body)).toMatchObject({ model: 'gpt-x', api_key: 'sk-test', query: 'what?' })
  })

  it('shows a provider error from the stream, keeping the trace', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        sseResponse([
          frame('trace', trace),
          frame('error', { code: 'bad_key', message: 'The provider rejected the API key.' }),
        ]),
      ),
    )
    renderPanel()
    await fillAndAsk()
    expect(await screen.findByTestId('answer-error')).toHaveTextContent('rejected the API key')
    expect(screen.getByTestId('trace-hit')).toBeInTheDocument()
  })

  it('reports a connection that closes before done', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse([frame('trace', trace), frame('token', { text: 'par' })])))
    renderPanel()
    await fillAndAsk()
    expect(await screen.findByTestId('answer-error')).toHaveTextContent('connection closed')
  })

  it('persists settings in this browser and can forget the key', async () => {
    renderPanel()
    fireEvent.change(await screen.findByLabelText('API key'), { target: { value: 'sk-keep' } })
    await waitFor(() => expect(localStorage.getItem('rag-playground.llm')).toContain('sk-keep'))
    fireEvent.click(screen.getByRole('button', { name: 'Forget my key' }))
    await waitFor(() => expect(localStorage.getItem('rag-playground.llm')).not.toContain('sk-keep'))
    expect(screen.getByLabelText('API key')).toHaveValue('')
  })
})
