// Expert audit 03 and 18: the Stress & FMEA summary's likely range and freshness.
import { CORRECTED_REASON } from '../../utils/correctedStudy'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { REPORT, review } from '../hubDesign/testFixtures'
import { RamSummary } from './RamSummary'

vi.mock('../../api/simulation', async orig => {
  const actual = await orig<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn() } }
})

const STAGED = {
  ...REPORT,
  sections: { ...REPORT.sections, certification: { status: 'ok', payload: {
    verdict: 'fail', lole_h_per_year: 47.4, lole_ci: [606.6, 1101.0], horizon_years: 18, target_lole_h: 3 } } },
}

function renderSummary() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><RamSummary spofCount={0} /></QueryClientProvider>)
}
const study = (edited: boolean | null) => vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
  { status: 'done', archetype: 'weak_flexible', report: STAGED, edited_since_study: edited } as never)

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null as never)
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(review())
  study(false)
})
afterEach(cleanup)

describe('RamSummary', () => {
  it('gives the likely range per year, not over the whole horizon', async () => {
    renderSummary()
    await waitFor(() => expect(screen.getByRole('img').getAttribute('aria-label'))
      .toMatch(/likely between 33\.7 h\/yr and 61\.2 h\/yr/))
  })

  it('says that the goal hangs on the gas supply, not that failure data is missing', async () => {
    const base = review()
    vi.mocked(resultsApi.getEhReview).mockResolvedValue({ ...base, summary: { ...(base as { summary: object }).summary,
      verdict: 'inconclusive', no_failure_data: 'Reached, if the gas supply is firm (assumed, not answered).', no_failure_data_holds: true,
      no_failure_data_cause: 'gas_supply_line', reached_if: 'Reached, if the gas supply is firm' } } as never)
    renderSummary()
    expect(await screen.findByText('Reached, if the gas supply is firm')).toBeTruthy()
    expect(screen.queryByTestId('hub-results-reliability-no-data')).toBeNull()
  })

  it('after a solve with no edit, says from the earlier solve, not out of date', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ stale: true }))
    renderSummary()
    await screen.findByText('From the earlier solve')
    expect(screen.getByTestId('ram-summary').textContent).not.toContain('Out of date')
  })

  // Each cause on its own: an edit, and a stale review whose edit state the server could not tell.
  it.each([
    ['after an edit', false, true],
    ['when the review is stale and the edit state is unknown', true, null],
  ])('says out of date %s', async (_, stale, edited) => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ stale }))
    study(edited)
    renderSummary()
    await waitFor(() => expect(screen.getByTestId('ram-summary').textContent).toContain('Out of date'))
    expect(screen.queryByText('From the earlier solve')).toBeNull()
    expect(screen.queryByTestId('ram-summary-corrected')).toBeNull()
  })

  it('names an app update that corrected the calculation', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
      { status: 'done', archetype: 'weak_flexible', report: STAGED, edited_since_study: false, corrected_since_study: true } as never)
    renderSummary()
    expect((await screen.findByTestId('ram-summary-corrected')).textContent).toBe(CORRECTED_REASON)
    expect(screen.getByTestId('ram-summary').textContent).toContain('Out of date')
  })
})
