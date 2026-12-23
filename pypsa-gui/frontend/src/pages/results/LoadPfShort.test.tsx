import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import LoadPfShort from './LoadPfShort'

vi.mock('../../api/simulation', async orig => ({ ...await orig<object>(), resultsApi: { getAcPfStatus: vi.fn() } }))
afterEach(cleanup)

const show = (source: 'lopf' | 'ac_pf', load_pf_assumed: string | null, load_pf_outdated = false, uiMode: 'guided' | 'expert' = 'expert') => {
  vi.mocked(resultsApi.getAcPfStatus).mockReset().mockResolvedValue({ available: true, load_pf_assumed, load_pf_outdated })
  useUIStore.setState({ resultSource: source, uiMode })
  render(<QueryClientProvider client={new QueryClient()}><LoadPfShort /></QueryClientProvider>)
}

it('goes with the figures of the AC power flow', async () => {
  show('ac_pf', 'Assumes a power factor for 3 of 5 loads.')
  expect((await screen.findByTestId('load-pf-short')).textContent).toBe('AC power flow: Assumes a power factor for 3 of 5 loads.')
})

it('is absent when nothing is assumed, and beside the figures of the solve', async () => {
  show('ac_pf', null)
  await waitFor(() => expect(resultsApi.getAcPfStatus).toHaveBeenCalled())
  expect(screen.queryByTestId('load-pf-short')).toBeNull()
  cleanup()
  show('lopf', 'Assumes a power factor for 3 of 5 loads.')
  expect(resultsApi.getAcPfStatus).not.toHaveBeenCalled()
})

it('says that the flow is out of date, and in Guided what to do', async () => {
  show('ac_pf', null, true)
  expect((await screen.findByTestId('load-pf-short')).textContent).toBe('AC power flow: out of date. The Load Flow page says why.')
  cleanup()
  show('ac_pf', 'Assumes a power factor for 1 of 1 load.', true, 'guided')
  expect((await screen.findByTestId('load-pf-short')).textContent).toBe('AC power flow: out of date. Run again.')
})
