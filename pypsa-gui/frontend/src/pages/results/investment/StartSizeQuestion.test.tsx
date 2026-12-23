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

const row = (asset: string, answer: 'there' | 'bought' | null = null) => ({ asset, size: '10 MW', answer, note: `Note on ${asset}.` })
const show = (rows: unknown[]) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <StartSizeQuestion report={{ sections: { project: { status: 'ok', payload: {
      counterfactual: { present: true, start_sizes: rows } } } } } as unknown as InvestmentCaseReportPayload} />
  </QueryClientProvider>)

beforeEach(() => {
  api.getFinance.mockResolvedValue({ digest: 'd1', status: 'ok',
    finance: { financial_close: '2029-01-01', start_size_by_asset: { pv: 'there' } } } as never)
  api.putFinance.mockImplementation(async finance => {
    api.getFinance.mockResolvedValue({ digest: 'd2', status: 'ok', finance } as never)
    return {} as never
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('the start size question (E1-14)', () => {
  it('saves the answer beside the other finance inputs and states it in place of the question', async () => {
    show([row('fuel_cell'), row('pump')])
    fireEvent.click(await screen.findByRole('button', { name: 'The project buys it: fuel_cell' }))
    expect(await screen.findByText(/^“fuel_cell”, 10 MW: bought by the project\. Run the case again\./)).toBeTruthy()
    expect(api.putFinance).toHaveBeenCalledWith(
      { financial_close: '2029-01-01', start_size_by_asset: { pv: 'there', fuel_cell: 'bought' } }, 'd1')
    // The other asset is still a question.
    expect(screen.queryByText(/Note on fuel_cell/)).toBeNull()
    expect(screen.getByTestId('ic-start-size-question').textContent).toMatch(/Note on pump/)
  })
  it('knows a stored answer after a reload, until the case has run with it', async () => {
    show([row('pv')])
    expect(await screen.findByText(/^“pv”, 10 MW: already on the site\. Run the case again\./)).toBeTruthy()
    expect(screen.queryByTestId('ic-start-size-question')).toBeNull()
    cleanup()
    show([row('pv', 'there')])
    expect(await screen.findByText(/^Note on pv\./)).toBeTruthy()
    expect(screen.queryByText(/Run the case again/)).toBeNull()
  })
  it('states an answer changed after the run instead of the one the case was made with', async () => {
    show([row('pv', 'bought')])
    expect(await screen.findByText(/^“pv”, 10 MW: already on the site\. Run the case again\./)).toBeTruthy()
  })
  it('still asks when the stored answers cannot be read', async () => {
    api.getFinance.mockRejectedValue(new Error('down'))
    show([row('pv')])
    expect((await screen.findByTestId('ic-start-size-question')).textContent).toMatch(/Note on pv/)
  })
  it('says why an answer was not saved', async () => {
    api.putFinance.mockRejectedValue(new SolverInFlightError('busy'))
    show([row('fuel_cell')])
    fireEvent.click(await screen.findByRole('button', { name: 'Already there: fuel_cell' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/^Not saved: a solve is running/))
    expect(screen.getByTestId('ic-start-size-question').textContent).toMatch(/Note on fuel_cell/)
  })
  it.each(['there', 'bought'] as const)('keeps a given answer (%s) muted, with a way to change it', async answer => {
    show([row('fuel_cell', answer)])
    fireEvent.click(await screen.findByRole('button', { name: 'Change the answer: fuel_cell' }))
    expect(screen.queryByTestId('ic-start-size-question')).toBeNull()
    expect(screen.getByRole('button', { name: 'The project buys it: fuel_cell' }).getAttribute('aria-pressed')).toBe(String(answer === 'bought'))
  })
  it('lists five and points to the finance inputs for the rest; nothing without a start size', async () => {
    const { unmount } = show(['a', 'b', 'c', 'd', 'e', 'f', 'g'].map(a => row(a)))
    expect(await screen.findAllByText(/^Note on/)).toHaveLength(5)
    expect(screen.getByRole('button', { name: 'and 2 more in the finance inputs' })).toBeTruthy()
    unmount()
    expect(show([]).container.textContent).toBe('')
  })
})
