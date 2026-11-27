import type { ReactElement } from 'react'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi } from 'vitest'
import { HelloPage } from '../hello'

vi.mock('../../api/client', () => ({
  fetchHealth: vi.fn().mockResolvedValue({ status: 'ok', message: 'hi there' }),
}))

function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

describe('HelloPage', () => {
  it('shows loading then the backend message', async () => {
    renderWithClient(<HelloPage />)
    expect(screen.getByText('Checking backend…')).toBeInTheDocument()
    expect(await screen.findByTestId('health-message')).toHaveTextContent(
      'hi there (ok)',
    )
  })
})
