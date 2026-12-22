// template-e2e 24: while the last Energy Hub study is the newest FMEA source,
// /fmea_modes serves the study's rows (`source: "eh_study"`). The worksheet
// lists them in the report's order (class B, then class A, each ranked within
// its class), unsorted until the user clicks a column, and dates their source.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import FmeaTab from './FmeaTab'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'
import { EXPERT_STUDY_INTRO, EXPERT_STUDY_SOURCE, GUIDED_STUDY_SOURCE } from './fmeaSourceWords'
import { OUT_OF_DATE_REASON } from '../../components/ResultsOutOfDate'

// A5.2 S6a: the tab reads one bound view; it is built from the resultsApi mocks below.
vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getFmeaModes: vi.fn(), getWorksheet: vi.fn(), getStressScenarios: vi.fn(),
      getStressProfilePacks: vi.fn(),
    },
  }
})
vi.mock('./StressScenarioEditor', () => ({ default: () => <div data-testid="stress-editor-stub" /> }))

const ROW = (mode_id: string, name: string, failure_class: string, crit: number | null) => ({
  mode_id, name, failure_class, component_class: failure_class === 'A' ? 'Generator' : 'Link',
  occurrence_per_year: 0.5, occurrence_basis: 'FOR', severity_eur: crit,
  criticality_eur_per_year: crit, delta_eue_mwh: 0.1, in_metric_scope: true,
  engine: 'lp', fidelity: 'dispatch',
})
// A class-A row costlier than every class-B row: it must still list after them.
const STUDY = [
  ROW('link:critical_feeder:forced_outage', 'critical_feeder', 'B', 473_000),
  ROW('link:genset_1:forced_outage', 'genset_1', 'B', 0),
  ROW('gen:genset_new:forced_outage', 'genset_new', 'A', 900_000),
]

afterEach(() => cleanup())
beforeEach(() => {
  useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo' })
  vi.mocked(resultsApi.getWorksheet).mockReset()
    .mockResolvedValue({ version: 1, manual_rows: [], overlays: {} })
  vi.mocked(resultsApi.getStressScenarios).mockReset().mockResolvedValue({ scenarios: [] })
})

async function renderTab(payload: Record<string, unknown>) {
  vi.mocked(resultsApi.getFmeaModes).mockReset().mockResolvedValue(payload)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><FmeaTab /></QueryClientProvider>)
  await screen.findByText('genset_new')
  await act(async () => { await new Promise(r => setTimeout(r, 20)) })
}
const names = () => Array.from(screen.getByTestId('fmea-table').querySelectorAll('tbody tr'))
  .map(tr => (tr.querySelector('td')?.textContent ?? '').trim())

describe('FMEA worksheet with the study as its source', () => {
  it('lists the study rows in the report order, unsorted, and dates the source', async () => {
    await renderTab({ per_mode: STUDY, source: 'eh_study', study_finished_at: 1_790_000_000,
      voll_eur_per_mwh: null })
    expect(names()).toEqual(['critical_feeder', 'genset_1', 'genset_new'])
    const line = screen.getByTestId('fmea-source-line').textContent ?? ''
    expect(line.startsWith(EXPERT_STUDY_SOURCE)).toBe(true)
    expect(line).toMatch(/The study ran on .+\.$/)
    expect(screen.queryByTestId('fmea-study-stale')).toBeNull()
    // The live intro's "ranked by criticality" is not said of study rows.
    expect(screen.getByText(EXPERT_STUDY_INTRO)).toBeTruthy()
    expect(screen.queryByText(/ranked by criticality/)).toBeNull()
  })

  it('names an app update that corrected the outage rows, and rounded sizes (E4-01)', async () => {
    await renderTab({ per_mode: STUDY, source: 'eh_study', edited_since_study: false, voll_eur_per_mwh: null,
      outage_rows_corrected_text: 'An app update corrected them.', rounding_note: 'Sizes are rounded.' })
    const stale = screen.getByTestId('fmea-outage-rows-corrected')
    expect(stale.querySelector('[data-state="stale"]')).toBeTruthy()
    expect(stale.textContent).toContain('An app update corrected them. Run the study again to refresh.')
    expect(screen.getByTestId('fmea-rounding-note').textContent).toBe('Sizes are rounded.')
    cleanup()
    await renderTab({ per_mode: STUDY, source: 'eh_study', edited_since_study: false, voll_eur_per_mwh: null })
    expect(screen.queryByTestId('fmea-outage-rows-corrected')).toBeNull()
    expect(screen.queryByTestId('fmea-rounding-note')).toBeNull()
  })

  it('marks the study rows out of date once the network was edited since', async () => {
    await renderTab({ per_mode: STUDY, source: 'eh_study', edited_since_study: true,
      voll_eur_per_mwh: null })
    const stale = screen.getByTestId('fmea-study-stale')
    expect(stale.querySelector('[data-state="stale"]')).toBeTruthy()
    expect(stale.textContent).toContain(OUT_OF_DATE_REASON)
  })

  it('shows the Guided sentence in Guided', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    await renderTab({ per_mode: STUDY, source: 'eh_study', voll_eur_per_mwh: null })
    expect(screen.getByTestId('fmea-source-line').textContent).toBe(GUIDED_STUDY_SOURCE)
  })

  it('ranks live rows by criticality, with no source line', async () => {
    await renderTab({ per_mode: STUDY, source: 'live', voll_eur_per_mwh: 5000 })
    expect(names()).toEqual(['genset_new', 'critical_feeder', 'genset_1'])
    expect(screen.queryByTestId('fmea-source-line')).toBeNull()
    expect(screen.queryByTestId('fmea-study-stale')).toBeNull()
    expect(screen.getByText(/ranked by criticality/)).toBeTruthy()
  })

  it('says unpriced study rows need the study run again', async () => {
    await renderTab({ per_mode: STUDY.map(r => ({ ...r, severity_eur: null,
      criticality_eur_per_year: null })), source: 'eh_study', voll_eur_per_mwh: null })
    expect(screen.getByTestId('fmea-study-reprice').textContent).toMatch(/run the study again/)
  })
})
