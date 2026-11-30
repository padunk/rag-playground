import type { ReactElement } from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { UploadPanel } from '../upload'
import { listFiles, uploadFile } from '../../api/client'

vi.mock('../../api/client', () => ({
  listFiles: vi.fn(),
  uploadFile: vi.fn(),
}))

const listMock = vi.mocked(listFiles)
const uploadMock = vi.mocked(uploadFile)

const record = (id: string, name: string, chars = 12) => ({
  id,
  name,
  ext: name.split('.').pop() as string,
  size: 2048,
  chars,
})

function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

function pick(files: File[]) {
  const input = screen.getByLabelText(/choose files/i, { selector: 'input' })
  fireEvent.change(input, { target: { files } })
}

beforeEach(() => {
  listMock.mockReset()
  uploadMock.mockReset()
})

describe('UploadPanel', () => {
  it('shows the empty state when the session has no files', async () => {
    listMock.mockResolvedValue([])
    renderWithClient(<UploadPanel />)
    expect(await screen.findByTestId('files-empty')).toHaveTextContent(
      'No files yet',
    )
  })

  it('shows a loading state while the file list is fetched', () => {
    listMock.mockReturnValue(new Promise(() => {}))
    renderWithClient(<UploadPanel />)
    expect(screen.getByText('Loading files…')).toBeInTheDocument()
  })

  it('lists files already in the session', async () => {
    listMock.mockResolvedValue([record('1', 'notes.md', 1234)])
    renderWithClient(<UploadPanel />)
    const list = await screen.findByTestId('files-list')
    expect(list).toHaveTextContent('notes.md')
    expect(list).toHaveTextContent('1,234 chars')
  })

  it('shows Uploading, then Accepted with the extracted character count', async () => {
    listMock.mockResolvedValue([])
    let finish!: (value: ReturnType<typeof record>) => void
    uploadMock.mockReturnValue(new Promise((resolve) => (finish = resolve)))
    renderWithClient(<UploadPanel />)
    await screen.findByTestId('files-empty')

    pick([new File(['hello'], 'a.txt', { type: 'text/plain' })])

    expect(await screen.findByText('Uploading…')).toBeInTheDocument()
    finish(record('1', 'a.txt', 5))
    expect(await screen.findByText(/Accepted · 5 characters extracted/)).toBeInTheDocument()
    expect(uploadMock).toHaveBeenCalledTimes(1)
  })

  it('surfaces the server rejection message for a rejected file', async () => {
    listMock.mockResolvedValue([])
    uploadMock.mockRejectedValue({
      _tag: 'UploadRejected',
      code: 'too_large',
      message: "'big.txt' is larger than 5 MB. Split it or upload a smaller file.",
    })
    renderWithClient(<UploadPanel />)
    await screen.findByTestId('files-empty')

    pick([new File(['x'], 'big.txt', { type: 'text/plain' })])

    expect(
      await screen.findByText(/Rejected · 'big\.txt' is larger than 5 MB/),
    ).toBeInTheDocument()
  })

  it('reports each file in a batch independently', async () => {
    listMock.mockResolvedValue([])
    uploadMock
      .mockResolvedValueOnce(record('1', 'ok.txt', 3))
      .mockRejectedValueOnce({ _tag: 'UploadRejected', code: 'unsupported_type', message: "'bad.exe' is not supported." })
    renderWithClient(<UploadPanel />)
    await screen.findByTestId('files-empty')

    pick([
      new File(['abc'], 'ok.txt', { type: 'text/plain' }),
      new File(['MZ'], 'bad.exe'),
    ])

    await waitFor(() => {
      const rows = screen.getAllByTestId('upload-attempt')
      expect(rows.map((r) => r.getAttribute('data-status'))).toEqual(['accepted', 'rejected'])
    })
  })

  it('disables the picker and explains when the session is full', async () => {
    listMock.mockResolvedValue(
      Array.from({ length: 10 }, (_, i) => record(String(i), `doc${i}.txt`)),
    )
    renderWithClient(<UploadPanel />)
    expect(
      await screen.findByText(/This session is full \(10 files\)/),
    ).toBeInTheDocument()
    expect(screen.getByLabelText(/choose files/i, { selector: 'input' })).toBeDisabled()
  })
})
