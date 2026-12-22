// dc-expert 02/08: the "Left out" line is the backend's sentence, shown wherever the figures it
// qualifies are, once per page: the FMECA (Guided and Expert), the COPT chips, the FMEA tab.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LeftOutLine, { type LeftOut } from './LeftOutLine'
import FmecaSection from './FmecaSection'
import FmeaTab from './FmeaTab'
import { CoptChips, type CoptPayload } from './adequacy'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

vi.mock('../../api/displayedResults', async (orig) =>
  (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi,
    getFmeca: vi.fn(), getFmeaModes: vi.fn(), getWorksheet: vi.fn(), getStressScenarios: vi.fn(),
    getStressProfilePacks: vi.fn(), getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn(),
    getCommonCause: vi.fn(), getMaintenance: vi.fn() } }
})
vi.mock('./StressScenarioEditor', () => ({ default: () => null }))

const unit = (name: string) => ({ name, component: 'generators', study_size: 1, unit: 'MW' })
const CHANGED: LeftOut = {
  state: 'out_of_date', units: [unit('genset_new')],
  text: 'Left out: Genset new (36.5 MW). The last study sized it, but the network has changed since. Run the study again to include it.',
}
const UNKNOWN: LeftOut = {
  ...CHANGED, state: 'unknown',
  text: 'Left out: Genset new (36.5 MW). The last study sized it, but it could not be checked whether the network has changed since. Run the study again to include it.',
}
// Words the frontend could not have put together from the units.
const MANY: LeftOut = {
  state: 'out_of_date', units: ['a', 'b', 'c', 'd', 'e', 'f', 'g'].map(unit),
  text: 'Full sentence from the backend.', short_text: 'Short sentence from the backend.',
}
const MISSING = 'The study\'s own failure modes are not stored with it.'

const FMECA = { rows: [], spofs: [], voll_eur_per_mwh: 5000, truncated: false, max_cut_order: 3, sweep_reference: 'none' }
const MODE = {
  mode_id: 'generator:g:forced_outage', name: 'g', failure_class: 'A', component_class: 'Generator',
  occurrence_per_year: 0.5, occurrence_basis: 'FOR', severity_eur: 1, criticality_eur_per_year: 1,
  delta_eue_mwh: 0.1, in_metric_scope: true, engine: 'copt', fidelity: 'analytic_convolution',
}
const COPT: CoptPayload = {
  engine: 'copt', fidelity: 'analytic_convolution',
  metrics: { lole_hours: 1, eue_mwh: 2, lolp_max: 0.1, time_basis: 'hours_per_year' },
  per_mode: [], fleet: { units: 5, must_take: 0, delta_mw: 1 }, voll_eur_per_mwh: 5000,
}

function show(ui: React.ReactElement, mode: 'guided' | 'expert' = 'expert') {
  useUIStore.setState({ uiMode: mode, currentProject: 'P' } as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

beforeEach(() => {
  for (const f of ['getEhStudy', 'getEhReview', 'getEhReferenceDesign', 'getFmeaModes'] as const) {
    vi.mocked(resultsApi[f]).mockReset().mockResolvedValue(null as never)
  }
  vi.mocked(resultsApi.getFmeca).mockReset().mockResolvedValue(FMECA as never)
  vi.mocked(resultsApi.getWorksheet).mockReset().mockResolvedValue({ version: 1, manual_rows: [], overlays: {} })
  vi.mocked(resultsApi.getStressScenarios).mockReset().mockResolvedValue({ scenarios: [] })
  vi.mocked(resultsApi.getCommonCause).mockReset().mockRejectedValue(new Error('not under test'))
  vi.mocked(resultsApi.getMaintenance).mockReset().mockRejectedValue(new Error('not under test'))
})
afterEach(cleanup)

describe('LeftOutLine', () => {
  it.each([CHANGED, UNKNOWN])('prints the backend sentence as it comes ($state)', leftOut => {
    show(<LeftOutLine leftOut={leftOut} testId="line" />)
    expect(screen.getByTestId('line').textContent).toBe(leftOut.text)
    expect(screen.queryByRole('button')).toBeNull()
  })

  it.each([undefined, null])('prints nothing when nothing is left out', leftOut => {
    const { container } = show(<LeftOutLine leftOut={leftOut} testId="line" />)
    expect(container.innerHTML).toBe('')
  })

  it('opens the short sentence into the full one', () => {
    show(<LeftOutLine leftOut={MANY} testId="line" />)
    expect(screen.getByTestId('line').textContent).toBe('Short sentence from the backend. Show all')
    fireEvent.click(screen.getByRole('button', { name: 'Show all' }))
    expect(screen.getByTestId('line').textContent).toBe('Full sentence from the backend.')
  })
})

describe('where the line shows', () => {
  it.each(['guided', 'expert'] as const)('on the FMECA in %s', async mode => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue({ ...FMECA, left_out: CHANGED } as never)
    show(<FmecaSection />, mode)
    expect((await screen.findByTestId('fmeca-left-out')).textContent).toBe(CHANGED.text)
  })

  it('under the COPT chips', () => {
    show(<CoptChips copt={{ ...COPT, left_out: CHANGED }} proxyEnsMwh={null} />)
    expect(screen.getByTestId('copt-left-out').textContent).toBe(CHANGED.text)
  })

  it.each(['guided', 'expert'] as const)('on the FMEA tab in %s, with the missing study rows', async mode => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
      per_mode: [MODE], source: 'live', voll_eur_per_mwh: 5000, left_out: CHANGED, study_rows_missing: MISSING })
    vi.mocked(resultsApi.getFmeca).mockResolvedValue({ ...FMECA, left_out: CHANGED } as never)
    show(<FmeaTab />, mode)
    expect((await screen.findByTestId('fmea-left-out')).textContent).toBe(CHANGED.text)
    expect(screen.getByTestId('fmea-study-rows-missing').textContent).toBe(MISSING)
    await screen.findByTestId('fmeca-guided')
    expect(screen.queryByTestId('fmeca-left-out')).toBeNull()
  })

  it.each(['live', 'eh_study'] as const)('a sweep of another run is named beside %s rows', async source => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({
      per_mode: [MODE], source, voll_eur_per_mwh: 5000, sweep_set_aside: 'Sweep set aside.' } as never)
    show(<FmeaTab />)
    expect((await screen.findByTestId('fmea-sweep-set-aside')).textContent).toBe('Sweep set aside.')
  })

  // The tab is a flex column taller than its frame: a scroll box in it shrinks to nothing unless it may not.
  it.each(['guided', 'expert'] as const)('the %s failure modes keep their height', async mode => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [MODE], source: 'live', voll_eur_per_mwh: 5000 })
    show(<FmeaTab />, mode)
    expect((await screen.findByTestId('fmea-table')).parentElement?.className).toContain('shrink-0')
  })

  it('on the FMECA under a study\'s FMEA rows, which leave nothing out', async () => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [MODE], source: 'eh_study', edited_since_study: true })
    vi.mocked(resultsApi.getFmeca).mockResolvedValue({ ...FMECA, left_out: CHANGED } as never)
    show(<FmeaTab />)
    expect((await screen.findByTestId('fmeca-left-out')).textContent).toBe(CHANGED.text)
    expect(screen.queryByTestId('fmea-left-out')).toBeNull()
  })

  it('nowhere when the payloads leave nothing out', async () => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [MODE], source: 'live', voll_eur_per_mwh: 5000 })
    show(<><FmeaTab /><CoptChips copt={COPT} proxyEnsMwh={null} /></>)
    await screen.findByText('g')
    await screen.findByTestId('fmeca-guided')
    expect(document.querySelector('[data-testid$="left-out"], [data-testid="fmea-study-rows-missing"]')).toBeNull()
  })
})
