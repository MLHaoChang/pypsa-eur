// Bill's read: a 409 is a refusal, anything else a failure (ruling (al)).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { commercialApi } from '../../api/commercial'
import BillTab from './BillTab'

vi.mock('../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: () => false }))
vi.mock('./commercialResults', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./commercialResults')>()),
  useProjectCurrency: () => 'EUR', useTariffUnits: () => ({}),
}))
vi.mock('../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/commercial')>()
  return { ...actual, commercialApi: { ...actual.commercialApi, getBilling: vi.fn() } }
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('BillTab, a read that does not come back', () => {
  it.each([[409, 'Not available for this run'], [500, 'Read failed']])('%i reads "%s"', async (status, pill) => {
    vi.mocked(commercialApi.getBilling).mockRejectedValue(Object.assign(new Error('x'), { response: { status } }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><BillTab /></QueryClientProvider>)
    expect(await screen.findByText(pill)).toBeTruthy()
    expect(screen.getByText('The bill could not be read. Try again in a moment.')).toBeTruthy()
  })
})
