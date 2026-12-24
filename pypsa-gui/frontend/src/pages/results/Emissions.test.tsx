import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'
import { networkApi } from '../../api/network'
import type { Carrier } from '../../api/types'
import Emissions, { CO2_LIMIT_CAP, NOT_REPORTED } from './Emissions'
import { findKpiValue } from '../../test/kpi'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getEmissions: vi.fn() } }
})

// A5.2: the tab reads the bound view; the payload stays the mocked route's.
const BINDING = vi.hoisted(() => ({
  version: 1 as const, project_id: 'p-1', project_name: 'Demo', scope: 'current' as const,
  view: 'emissions', input_sha256: 'a'.repeat(64), data_sha256: 'b'.repeat(64),
}))
vi.mock('../../api/displayedResults', async () => {
  const { resultsApi: api } = await import('../../api/simulation')
  return { displayedResultsApi: { emissions: async () => {
    const data = await api.getEmissions()
    return data ? { status: 'ok', data, binding: BINDING } : null
  } } }
})

vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getCarriers: vi.fn() } }
})

beforeEach(() => {
  vi.mocked(resultsApi.getEmissions).mockReset()
  vi.mocked(networkApi.getCarriers).mockReset()
  useUIStore.setState({ currentProject: 'Demo' })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useUIStore.setState({ currentProject: null })
})

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <Emissions />
    </QueryClientProvider>,
  )
}

it('renders the distinctive total emissions KPI sourced from the mocked results API', async () => {
  // getEmissions' real return type (api/simulation.ts:260-306) requires
  // by_generator/cap/caps/is_multi_period/by_period beyond what the brief
  // supplied. The brief's literal `{ total_tCO2, by_carrier }` fails tsc
  // (missing required fields) AND would crash at runtime: with no
  // ResultsFilterProvider in this test, useResultsFilter() returns the
  // context default `selectedPeriod: null` (filterContext.tsx:23), so
  // Emissions.tsx's `view` memo takes the horizon branch, and the very next
  // memo unconditionally calls `emissions.caps.filter(...)`
  // (Emissions.tsx:77) — a missing `caps` throws
  // "Cannot read properties of undefined (reading 'filter')". The
  // unconditionally-rendered "By generator" section similarly calls
  // `view.by_generator.filter(...)` (Emissions.tsx:297), i.e.
  // `emissions.by_generator.filter(...)` on the horizon branch.
  // total_tCO2/by_carrier are the values under test (kept exactly as the
  // brief specified); the rest are inert defaults:
  //   - by_generator: [] keeps the "By generator" section hidden
  //     (Emissions.tsx:297 guard: `.filter(r => r.tCO2 > 0).length > 0`).
  //   - cap: { active: false } is never read by Emissions.tsx at all (only
  //     the plural `caps[]` is; grepped to confirm).
  //   - caps: [] keeps scopeCaps/allCaps empty, so the caps table and the
  //     two extra KPIs (shadow price / cap slack) stay hidden.
  //   - is_multi_period: false keeps the per-period section
  //     (Emissions.tsx:216) hidden.
  //   - by_period: [] is never reached: is_multi_period === false
  //     short-circuits the `&&` chain that would read it.
  vi.mocked(resultsApi.getEmissions).mockResolvedValue({
    total_tCO2: 424.24,
    by_carrier: [{ carrier: 'gas', tCO2: 424.24, share_pct: 100.0 }],
    by_generator: [],
    cap: { active: false },
    caps: [],
    is_multi_period: false,
    by_period: [],
  })
  // Emissions.tsx also queries networkApi.getCarriers (used solely to decide
  // whether a bare "0 tCO2" needs the false-zero explanation — see the
  // describe block below); total_tCO2 here is non-zero so that branch never
  // fires, and an empty carrier list is enough not to affect this assertion.
  vi.mocked(networkApi.getCarriers).mockResolvedValue([])

  renderPage()
  // total_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 }) rounds
  // 424.24 to "424.2" (Emissions.tsx:135).
  // KPI tiles round to the R1 standard (3 s.f.), so the tile shows 424 t CO₂.
  const match = await findKpiValue('424 t CO₂')
  expect(match).toBeTruthy()
})

// Regression coverage for the false-zero guard (C2): a bare "0 tCO2" must
// only be explained as "nobody told the model what this fuel emits" when
// that is actually true. Added after a review found this property — "a
// genuinely clean network must not be told its data is missing" — had no
// test. Follows the render/mock recipe in OverviewPanel.download.test.tsx.
describe('Emissions — the zero-emissions explanation', () => {
  const ZERO_EMISSIONS = {
    total_tCO2: 0,
    by_carrier: [],
    by_generator: [],
    cap: { active: false },
    caps: [],
    is_multi_period: false,
    by_period: [],
  }

  const EXPLANATION = /No carrier in this network has a CO₂ intensity/

  it('does NOT explain the zero when a carrier genuinely carries a CO2 intensity', async () => {
    // total_tCO2 is 0 here because nothing on this carrier was dispatched —
    // NOT because nobody told the model what it emits. Telling the user
    // their data is missing when it is present would send them chasing a
    // problem that doesn't exist.
    vi.mocked(resultsApi.getEmissions).mockResolvedValue(ZERO_EMISSIONS as never)
    vi.mocked(networkApi.getCarriers).mockResolvedValue([
      { name: 'gas', co2_emissions: 0.5, color: '', nice_name: 'gas', unit: 'MWh' } as Carrier,
    ])

    renderPage()

    await findKpiValue('0 t CO₂')
    expect(screen.queryByTitle(EXPLANATION)).toBeNull()
    expect(screen.queryByText(EXPLANATION)).toBeNull()
    expect(document.querySelector('[data-kpi-value="0 t CO₂"]')!.closest('[data-state]')!.getAttribute('data-state')).toBe('zero')
  })

  it('explains the zero when no carrier has any CO2 intensity', async () => {
    vi.mocked(resultsApi.getEmissions).mockResolvedValue(ZERO_EMISSIONS as never)
    vi.mocked(networkApi.getCarriers).mockResolvedValue([
      { name: 'gas', co2_emissions: 0, color: '', nice_name: 'gas', unit: 'MWh' } as Carrier,
      { name: 'solar', co2_emissions: 0, color: '', nice_name: 'solar', unit: 'MWh' } as Carrier,
    ])

    renderPage()

    // UX overhaul S2: no emission factor means emissions were not modelled,
    // so the tile names that state and shows the explanation as its reason
    // instead of printing 0 tCO₂.
    expect(await screen.findByText('Not modelled')).toBeDefined()
    expect(screen.getByText(EXPLANATION)).toBeDefined()
    expect(document.querySelector('[data-kpi-value]')).toBeNull()
  })

  it('never explains a genuinely non-zero total', async () => {
    // Guards against a careless `view.total_tCO2 === 0` check turning into
    // something looser that fires on any small/rounded value.
    vi.mocked(resultsApi.getEmissions).mockResolvedValue({
      ...ZERO_EMISSIONS,
      total_tCO2: 123.4,
      by_carrier: [{ carrier: 'gas', tCO2: 123.4, share_pct: 100 }],
    } as never)
    vi.mocked(networkApi.getCarriers).mockResolvedValue([
      { name: 'gas', co2_emissions: 0.187, color: '', nice_name: 'gas', unit: 'MWh' } as Carrier,
    ])

    renderPage()

    await findKpiValue('123 t CO₂')
    expect(screen.queryByTitle(EXPLANATION)).toBeNull()
  })
})

// A1.6: a cap whose dual is unknown has a null shadow price — shown as '—',
// never "0.00"; a real 0 (a slack cap) still shows 0.00.
function cap(name: string, mu: number | null) {
  return {
    active: true as const, name, investment_period: null, scope: 'horizon' as const, cap_tCO2: 1000,
    used_tCO2: 424.24, shadow_price_eur_per_tCO2: mu, slack_tCO2: 575.76, binding: null as never,
  }
}

function mockCaps(caps: Array<ReturnType<typeof cap>>) {
  vi.mocked(resultsApi.getEmissions).mockResolvedValue({
    total_tCO2: 424.24,
    by_carrier: [{ carrier: 'gas', tCO2: 424.24, share_pct: 100.0 }],
    by_generator: [],
    cap: { active: true, name: caps[0].name, cap_tCO2: 1000,
      shadow_price_eur_per_tCO2: caps[0].shadow_price_eur_per_tCO2, slack_tCO2: 575.76 },
    caps,
    is_multi_period: false,
    by_period: [],
  })
  vi.mocked(networkApi.getCarriers).mockResolvedValue([])
}

it('shows an unknown cap shadow price as — in the KPI, never 0.00', async () => {
  mockCaps([cap('CO2Limit', null)])
  renderPage()
  expect(await findKpiValue('—')).toBeTruthy()
  expect(screen.queryByText(/0\.00/)).toBeNull()
})

it('shows an unknown μ as — in the caps table and keeps a real 0 as 0.00', async () => {
  mockCaps([cap('Unknown', null), cap('Slack', 0)])
  renderPage()
  const table = (await screen.findByText('μ (€/tCO₂)')).closest('table') as HTMLElement
  const mu = (name: string) =>
    [...table.querySelectorAll('tbody tr')].find(r => r.firstElementChild?.textContent === name)
      ?.lastElementChild?.textContent
  expect(mu('Unknown')).toBe('—')
  expect(mu('Slack')).toBe('0.00')
})

it('explains an unknown shadow price once, and labels the —', async () => {
  mockCaps([cap('CO2Limit', null)])
  renderPage()
  expect((await screen.findAllByTestId('not-recorded-note')).length).toBe(1)
  expect(screen.getAllByLabelText('Not recorded by this solve').length).toBe(1)
})

it('explains an unknown μ in the caps table under the table', async () => {
  mockCaps([cap('Known', 12), cap('Unknown', null)])
  renderPage()
  const note = await screen.findByTestId('not-recorded-note')
  expect(note.closest('section')?.textContent).toMatch(/μ \(€\/tCO₂\)/)
  expect(screen.getAllByTestId('not-recorded-note').length).toBe(1)
})

it('shows no — note when every shadow price is recorded', async () => {
  mockCaps([cap('CO2Limit', 12)])
  renderPage()
  expect(await findKpiValue('€\u00a012.0/tCO₂')).toBeTruthy()
  expect(screen.queryByTestId('not-recorded-note')).toBeNull()
})

// DC review 02, UX GO (4): the goal's own rows read "CO₂ limit", never their constraint name.
it('names the CO₂ limit goal\'s cap "CO₂ limit" and keeps a stored cap\'s own name', async () => {
  mockCaps([{ ...cap('dc_co2_limit_2030', 12.5), goal: true } as never, cap('CO2Limit', 0)])
  renderPage()
  const table = (await screen.findByText('μ (€/tCO₂)')).closest('table') as HTMLElement
  const names = [...table.querySelectorAll('tbody tr')].map(r => r.firstElementChild?.textContent)
  expect(names).toEqual([CO2_LIMIT_CAP, 'CO2Limit'])
  expect(table.textContent).not.toContain('dc_co2_limit_2030')
})

it('a goal row whose tonnes were not counted says "Not reported" for used, never crashes', async () => {
  mockCaps([{ ...cap('dc_co2_limit', null), goal: true, used_tCO2: null, slack_tCO2: null } as never,
    cap('Other', 0)])
  renderPage()
  const table = (await screen.findByText('μ (€/tCO₂)')).closest('table') as HTMLElement
  const row = [...table.querySelectorAll('tbody tr')].find(r => r.firstElementChild?.textContent === CO2_LIMIT_CAP)!
  expect(row.children[3].textContent).toBe(NOT_REPORTED)
})

it('the single active cap\'s header names the goal "CO₂ limit"', async () => {
  mockCaps([{ ...cap('dc_co2_limit', 3), goal: true } as never])
  renderPage()
  expect(await screen.findByText(`(${CO2_LIMIT_CAP})`, { exact: false })).toBeTruthy()
})

// UX 31 on #2029 (rulings ai, aa): a failed read is an error, never "has not run yet".
it('a server error shows that the emissions could not be read, not that nothing has run', async () => {
  vi.mocked(resultsApi.getEmissions).mockRejectedValue(Object.assign(new Error('boom'), { response: { status: 500 } }))
  renderPage()
  expect(await screen.findByTestId('emissions-error')).toBeTruthy()
  expect(screen.queryByText(/has not run yet/)).toBeNull()
})

it('says beside the total which unit has no efficiency, and nothing when all have one (E5-34)', async () => {
  vi.mocked(networkApi.getCarriers).mockResolvedValue([] as Carrier[])
  const payload = {
    total_tCO2: 100, by_carrier: [], by_generator: [], cap: { active: false }, caps: [],
    is_multi_period: false, by_period: [],
  }
  const note = 'No efficiency entered for diesel_1. The CO2 is counted too low.'
  vi.mocked(resultsApi.getEmissions).mockResolvedValue({ ...payload, efficiency_note: note } as never)
  const { unmount } = renderPage()
  expect((await screen.findByRole('note')).textContent).toBe(note)
  unmount()
  vi.mocked(resultsApi.getEmissions).mockResolvedValue({ ...payload, efficiency_note: null } as never)
  renderPage()
  await screen.findByText(/Total emissions/)
  expect(screen.queryByRole('note')).toBeNull()
})
