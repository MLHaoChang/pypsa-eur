import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { financeApi, SolverInFlightError } from '../../../api/finance'
import type { InvestmentCaseReportPayload } from '../../../api/types'
import StartSizeQuestion from './StartSizeQuestion'

vi.mock('../../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi, getFinance: vi.fn(), putFinance: vi.fn() } }
})
const api = vi.mocked(financeApi)

const row = (asset: string, answer: 'there' | null = null) => ({ asset, size: '10 MW', answer, note: `Note on ${asset}.` })
const show = (rows: unknown[]) => render(
  <QueryClientProvider client={new QueryClient()}>
    <StartSizeQuestion report={{ sections: { project: { status: 'ok', payload: {
      counterfactual: { present: true, start_sizes: rows } } } } } as unknown as InvestmentCaseReportPayload} />
  </QueryClientProvider>)

beforeEach(() => {
  api.getFinance.mockResolvedValue({ digest: 'd1', status: 'ok',
    finance: { financial_close: '2029-01-01', start_size_by_asset: { pv: 'there' } } } as never)
  api.putFinance.mockResolvedValue({} as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('the start size question (E1-14)', () => {
  it('saves the answer beside the other finance inputs and asks for a new run', async () => {
    show([row('fuel_cell')])
    fireEvent.click(screen.getByRole('button', { name: 'The project buys it: fuel_cell' }))
    await screen.findByText('Saved. Run the case again.')
    expect(api.putFinance).toHaveBeenCalledWith(
      { financial_close: '2029-01-01', start_size_by_asset: { pv: 'there', fuel_cell: 'bought' } }, 'd1')
  })
  it('says why an answer was not saved', async () => {
    api.putFinance.mockRejectedValue(new SolverInFlightError('busy'))
    show([row('fuel_cell')])
    fireEvent.click(screen.getByRole('button', { name: 'Already there: fuel_cell' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/^Not saved: a solve is running/))
    expect(screen.queryByText('Saved. Run the case again.')).toBeNull()
  })
  it('keeps a given answer muted, with a way to change it', () => {
    show([row('fuel_cell', 'there')])
    expect(screen.queryByTestId('ic-start-size-question')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Change the answer: fuel_cell' }))
    expect(screen.getByRole('button', { name: 'The project buys it: fuel_cell' })).toBeTruthy()
  })
  it('lists five and points to the finance inputs for the rest; nothing without a start size', () => {
    const { unmount } = show(['a', 'b', 'c', 'd', 'e', 'f', 'g'].map(a => row(a)))
    expect(screen.getAllByText(/^Note on/)).toHaveLength(5)
    expect(screen.getByRole('button', { name: 'and 2 more in the finance inputs' })).toBeTruthy()
    unmount()
    expect(show([]).container.textContent).toBe('')
  })
})
