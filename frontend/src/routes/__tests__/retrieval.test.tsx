import { render, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { RetrievalPanel } from '../retrieval'
import { getIndex, retrieveChunks } from '../../api/client'

vi.mock('../../api/client', () => ({ getIndex: vi.fn(), retrieveChunks: vi.fn() }))
const getIndexMock = vi.mocked(getIndex)
const retrieveMock = vi.mocked(retrieveChunks)

const hit = (i: number, score: number) => ({
  chunk_id: `f:${i}`,
  file_id: 'f',
  file_name: 'doc.txt',
  chunk_index: i,
  start: 0,
  end: 5,
  text: `chunk text ${i}`,
  score,
  matched_queries: [0, 1],
})

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <RetrievalPanel />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  getIndexMock.mockReset()
  retrieveMock.mockReset()
  getIndexMock.mockResolvedValue({ vector_count: 3, file_count: 1, model: 'bge' })
})

describe('RetrievalPanel', () => {
  it('is hidden until something is indexed', async () => {
    getIndexMock.mockResolvedValue({ vector_count: 0, file_count: 1, model: 'bge' })
    renderPanel()
    await vi.waitFor(() => expect(getIndexMock).toHaveBeenCalled())
    expect(screen.queryByText('Retrieval')).toBeNull()
  })

  it('sends knobs and renders queries, chunks and scores', async () => {
    retrieveMock.mockResolvedValue({
      queries: ['what is x', 'x'],
      k: 2,
      multi_query: true,
      translator: 'multi_query_rules',
      hits: [hit(0, 0.9123), hit(1, 0.5)],
    })
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Question'), { target: { value: ' what is x ' } })
    fireEvent.change(screen.getByLabelText('Top-k'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Retrieve' }))
    expect(await screen.findAllByTestId('trace-hit')).toHaveLength(2)
    expect(retrieveMock).toHaveBeenCalledWith({ query: 'what is x', k: 2, multi_query: true })
    expect(screen.getAllByTestId('trace-query').map((n) => n.textContent)).toEqual(['what is x', 'x'])
    expect(screen.getAllByTestId('trace-score').map((n) => n.textContent)).toEqual(['0.912', '0.500'])
  })

  it('passes multi_query=false and shows the empty state', async () => {
    retrieveMock.mockResolvedValue({
      queries: ['q'],
      k: 4,
      multi_query: false,
      translator: 'none',
      hits: [],
    })
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Question'), { target: { value: 'q' } })
    fireEvent.click(screen.getByLabelText('Multi-query translation'))
    fireEvent.click(screen.getByRole('button', { name: 'Retrieve' }))
    expect(await screen.findByText('No chunks were retrieved.')).toBeInTheDocument()
    expect(retrieveMock).toHaveBeenCalledWith({ query: 'q', k: 4, multi_query: false })
  })

  it('disables Retrieve for a blank question or invalid k', async () => {
    renderPanel()
    const btn = await screen.findByRole('button', { name: 'Retrieve' })
    expect(btn).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'q' } })
    expect(btn).toBeEnabled()
    fireEvent.change(screen.getByLabelText('Top-k'), { target: { value: '0' } })
    expect(btn).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent('Top-k')
  })

  it('shows API errors', async () => {
    retrieveMock.mockRejectedValue(new Error('boom'))
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Question'), { target: { value: 'q' } })
    fireEvent.click(screen.getByRole('button', { name: 'Retrieve' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  })
})
