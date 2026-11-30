import type { ReactElement } from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ChunkPreviewPanel } from '../chunk-preview'
import { buildSegments, parseSeparators, validateKnobs } from '../chunk-utils'
import { buildIndex, getIndex, listFiles, previewChunks } from '../../api/client'

vi.mock('../../api/client', () => ({
  listFiles: vi.fn(),
  previewChunks: vi.fn(),
  getIndex: vi.fn(),
  buildIndex: vi.fn(),
}))

const listMock = vi.mocked(listFiles)
const previewMock = vi.mocked(previewChunks)
const getIndexMock = vi.mocked(getIndex)
const buildIndexMock = vi.mocked(buildIndex)

const TEXT = 'aaaa bbbb cccc dddd'

function fakePreview(_id: string, p: { chunk_size?: number; overlap?: number }) {
  const size = p.chunk_size ?? 1000
  const chunks =
    size >= TEXT.length
      ? [{ index: 0, start: 0, end: TEXT.length, size: TEXT.length }]
      : [
          { index: 0, start: 0, end: 10, size: 10 },
          { index: 1, start: 8, end: TEXT.length, size: TEXT.length - 8 },
        ]
  return Promise.resolve({
    file_id: 'f1',
    text: TEXT,
    chunk_count: chunks.length,
    min_size: 10,
    max_size: 11,
    avg_size: 10.5,
    chunks,
  })
}

function renderPanel(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

beforeEach(() => {
  listMock.mockReset()
  previewMock.mockReset()
  getIndexMock.mockReset()
  buildIndexMock.mockReset()
  getIndexMock.mockResolvedValue({ vector_count: 0, file_count: 1, model: 'bge' })
  listMock.mockResolvedValue([{ id: 'f1', name: 'doc.txt', ext: 'txt', size: 19, chars: 19 }])
  previewMock.mockImplementation(fakePreview as never)
})

describe('ChunkPreviewPanel', () => {
  it('renders nothing when the session has no files', async () => {
    listMock.mockResolvedValue([])
    const { container } = renderPanel(<ChunkPreviewPanel />)
    await waitFor(() => expect(listMock).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('shows chunk stats and the document text', async () => {
    renderPanel(<ChunkPreviewPanel />)
    expect(await screen.findByTestId('chunk-stats')).toHaveTextContent('1 chunks')
    expect(screen.getByTestId('chunk-document')).toHaveTextContent(TEXT)
  })

  it('re-renders chunk boundaries when a knob changes', async () => {
    renderPanel(<ChunkPreviewPanel />)
    await screen.findByTestId('chunk-stats')
    fireEvent.change(screen.getByLabelText(/chunk size/i), { target: { value: '10' } })
    fireEvent.change(screen.getByLabelText(/overlap/i), { target: { value: '2' } })
    await waitFor(() => expect(screen.getByTestId('chunk-stats')).toHaveTextContent('2 chunks'))
    expect(previewMock).toHaveBeenLastCalledWith(
      'f1',
      expect.objectContaining({ chunk_size: 10, overlap: 2 }),
    )
    const overlaps = screen
      .getAllByTestId('chunk-segment')
      .filter((s) => s.getAttribute('data-overlap') === 'true')
    expect(overlaps).toHaveLength(1)
    expect(overlaps[0]).toHaveTextContent(TEXT.slice(8, 10).trim())
  })

  it('does not call the API for invalid knobs and shows the reason', async () => {
    renderPanel(<ChunkPreviewPanel />)
    await screen.findByTestId('chunk-stats')
    previewMock.mockClear()
    fireEvent.change(screen.getByLabelText(/overlap/i), { target: { value: '5000' } })
    expect(await screen.findByRole('alert')).toHaveTextContent(/smaller than chunk size/i)
    await new Promise((r) => setTimeout(r, 400))
    expect(previewMock).not.toHaveBeenCalled()
  })

  it('surfaces a backend error', async () => {
    previewMock.mockRejectedValue(new Error('boom'))
    renderPanel(<ChunkPreviewPanel />)
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  })
})

describe('chunk utils', () => {
  it('validates knobs', () => {
    expect(validateKnobs(100, 10)).toBeNull()
    expect(validateKnobs(0, 0)).toMatch(/at least 1/)
    expect(validateKnobs(10, 10)).toMatch(/smaller/)
    expect(validateKnobs(10, -1)).toMatch(/0 or more/)
    expect(validateKnobs(NaN, 0)).not.toBeNull()
  })

  it('parses separators with escapes and drops trailing blanks', () => {
    expect(parseSeparators('\\n\\n\n\\n\n \n')).toEqual(['\n\n', '\n', ' '])
    expect(parseSeparators('a\n\n')).toEqual(['a'])
  })

  it('builds segments marking overlaps', () => {
    const segs = buildSegments([
      { index: 0, start: 0, end: 10 },
      { index: 1, start: 8, end: 20 },
    ])
    expect(segs).toEqual([
      { start: 0, end: 8, chunks: [0] },
      { start: 8, end: 10, chunks: [0, 1] },
      { start: 10, end: 20, chunks: [1] },
    ])
  })
})

describe('embed and index', () => {
  it('indexes with current knobs and shows the vector count', async () => {
    buildIndexMock.mockResolvedValue({ vector_count: 7, file_count: 1, model: 'bge' })
    renderPanel(<ChunkPreviewPanel />)
    const btn = await screen.findByRole('button', { name: 'Embed & index' })
    fireEvent.click(btn)
    expect(await screen.findByTestId('index-count')).toHaveTextContent('7 vectors indexed')
    expect(buildIndexMock).toHaveBeenCalledWith(
      expect.objectContaining({ chunk_size: 1000, overlap: 200 }),
    )
  })

  it('shows an error when indexing fails', async () => {
    buildIndexMock.mockRejectedValue(new Error('boom'))
    renderPanel(<ChunkPreviewPanel />)
    fireEvent.click(await screen.findByRole('button', { name: 'Embed & index' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  })
})
