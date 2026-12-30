import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'

// Guided-mode spec §3.5 / §3.7 — Results in Guided shows only the adequacy
// and FMEA tabs (`expertOnly` on every other row, filtered like `multiOnly`).
// A stored tab Guided does not show is COERCED to adequacy for display and
// never written back, so switching to Expert restores it.

const { stub, snapState, kindState } = vi.hoisted(() => ({
  stub: (testid: string) => ({ default: () => <div data-testid={testid} /> }),
  snapState: { periods: undefined as number[] | undefined },
  kindState: { kind: null as string | null },
}))

vi.mock('./results/CapacityExpansion', () => stub('capex-stub'))
vi.mock('./results/Dispatch', () => stub('dispatch-stub'))
vi.mock('./results/LoadFlow', () => stub('loadflow-stub'))
vi.mock('./results/Prices', () => stub('prices-stub'))
vi.mock('./results/Emissions', () => stub('emissions-stub'))
vi.mock('./results/Economics', () => stub('economics-stub'))
vi.mock('./results/AggregatedOverview', () => stub('aggregated-stub'))
vi.mock('./results/Curtailment', () => stub('curtailment-stub'))
vi.mock('./results/LostLoadTab', () => stub('lostload-stub'))
vi.mock('./results/AdequacyTab', () => stub('adequacy-stub'))
vi.mock('./results/FmeaTab', () => stub('fmea-stub'))
vi.mock('./results/StorageCycling', () => stub('storage-stub'))
vi.mock('./results/asset/AssetDetail', () => stub('asset-stub'))
vi.mock('./results/InvestmentTab', () => stub('investment-stub'))
vi.mock('./results/EquipmentScheduleTab', () => stub('schedule-stub'))
// The rail's CompareView reports the tab Results seeded it with.
vi.mock('./CompareView', () => ({
  default: ({ initialTab }: { initialTab?: string }) => <div data-testid="compare-stub" data-initial-tab={initialTab} />,
}))

vi.mock('../api/simulation', () => ({
  simulationApi: { getStatus: vi.fn().mockResolvedValue({ running: false }) },
  resultsApi: {
    getGeneratorResults: vi.fn().mockResolvedValue({}),
    getSummary: vi.fn().mockResolvedValue({}),
  },
}))
vi.mock('../api/network', () => ({
  networkApi: {
    getSnapshots: vi.fn(async () => ({
      snapshots: snapState.periods ? ['2030-01-01T00:00:00', '2040-01-01T00:00:00'] : [],
      count: snapState.periods ? 2 : 0,
      periods: snapState.periods,
    })),
    getInvestmentPeriods: vi.fn().mockResolvedValue({ periods: [] }),
  },
}))

vi.mock('../components/FrequencyCutsNote', () => stub('cuts-note-stub'))
vi.mock('./results/IntegratedDesignTab', () => stub('design-stub'))
vi.mock('../hooks/useOpenProjectKind', () => ({ useOpenProjectKind: () => kindState.kind }))

import Results from './Results'

// UX overhaul S3 (owner decision D1a): tabs sit under five groups, in this
// order, and Asset detail stands apart on the right of the group row.
// In the strip's order: Summary, then each card's tabs (W10 R1), then Asset Detail.
const ALL_IDS = ['summary', 'capex', 'overview', 'dispatch', 'flows', 'loadshape', 'storage', 'emissions', 'lostload',
  'curtailment', 'prices', 'economics', 'loadflow', 'grid_code', 'electrical_design', 'island', 'grid_forming', 'integrated_design', 'adequacy', 'fmea', 'bill', 'contracts_revenue', 'investment', 'reports', 'exports', 'equipment_schedule', 'specialist_packet', 'asset']

async function renderResults() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const utils = render(
    <QueryClientProvider client={client}>
      <Results />
    </QueryClientProvider>,
  )
  await act(async () => { await new Promise(r => setTimeout(r, 20)) })
  return utils
}

function groupIds(): string[] {
  return Array.from(document.querySelectorAll('[data-testid^="results-group-"]'))
    .map(el => el.getAttribute('data-testid')!.slice('results-group-'.length))
}

// Every tab reachable through the group row, in group order, then Asset
// detail. Opens each group in turn (Summary has no sub-row; Control and
// Hand-off have no tab yet).
function tabIds(): string[] {
  const out: string[] = []
  for (const g of groupIds()) {
    fireEvent.click(screen.getByTestId(`results-group-${g}`))
    const sub = document.querySelector('[data-testid="results-subtabs"]')
    if (sub) {
      out.push(...Array.from(sub.querySelectorAll('[data-views]'))
        .flatMap(el => el.getAttribute('data-views')!.split(',').filter(Boolean)))
    } else if (g === 'summary') {
      out.push(g)
    }
  }
  if (document.querySelector('[data-testid="results-tab-asset"]')) out.push('asset')
  return out
}

beforeEach(() => {
  snapState.periods = undefined
  kindState.kind = null
  useUIStore.setState({ currentProject: 'Demo', compareRailOpen: false, resultsTabRequest: null })
})

describe('Results in Guided mode', () => {
  beforeEach(() => useUIStore.setState({ uiMode: 'guided' }))

  it('shows exactly the summary, adequacy, FMEA, energy-flow and load-shape tabs (M3: Summary in Guided too)', async () => {
    await renderResults()
    expect(groupIds()).toEqual(['summary', 'capacity', 'reliability', 'commercial', 'handoff'])
    expect(tabIds()).toEqual(['summary', 'flows', 'loadshape', 'integrated_design', 'adequacy', 'fmea', 'bill', 'contracts_revenue', 'reports', 'exports', 'equipment_schedule', 'specialist_packet'])
  })

  it('shows exactly those tabs on a multi-period run too', async () => {
    snapState.periods = [2030, 2040]
    await renderResults()
    expect(tabIds()).toEqual(['summary', 'flows', 'loadshape', 'integrated_design', 'adequacy', 'fmea', 'bill', 'contracts_revenue', 'reports', 'exports', 'equipment_schedule', 'specialist_packet'])
  })

  it('a stored hidden tab renders adequacy and is not rewritten', async () => {
    localStorage.setItem('results:active-tab', 'dispatch')
    await renderResults()
    expect(screen.getByTestId('adequacy-stub')).toBeTruthy()
    expect(screen.queryByTestId('dispatch-stub')).toBeNull()
    expect(screen.getByTestId('results-cardtab-adequacy').className).toContain('border-accent')
    expect(localStorage.getItem('results:active-tab')).toBe('dispatch')
  })

  it('a stored fmea tab is kept', async () => {
    localStorage.setItem('results:active-tab', 'fmea')
    await renderResults()
    expect(screen.getByTestId('fmea-stub')).toBeTruthy()
  })

  it('says the frequency cuts of the last solve above its figures, not above the integrated design', async () => {
    localStorage.setItem('results:active-tab', 'flows')
    const { unmount } = await renderResults()
    expect(screen.getByTestId('cuts-note-stub')).toBeTruthy()
    unmount()
    localStorage.setItem('results:active-tab', 'integrated_design')
    await renderResults()
    expect(screen.getByTestId('results-cardtab-integrated_design').className).toContain('border-accent')
    expect(screen.queryByTestId('cuts-note-stub')).toBeNull()
  })

  it('switching back to Expert restores the stored tab', async () => {
    localStorage.setItem('results:active-tab', 'dispatch')
    await renderResults()
    expect(screen.getByTestId('adequacy-stub')).toBeTruthy()
    act(() => { useUIStore.setState({ uiMode: 'expert' }) })
    expect(screen.getByTestId('dispatch-stub')).toBeTruthy()
    expect(screen.getByTestId('results-tab-dispatch').className).toContain('border-accent')
  })

  it('clicking FMEA switches and persists as usual', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-reliability'))
    fireEvent.click(screen.getByTestId('results-cardtab-stress_fmea'))
    expect(screen.getByTestId('fmea-stub')).toBeTruthy()
    expect(localStorage.getItem('results:active-tab')).toBe('fmea')
  })
})

describe('Results in Expert mode', () => {
  beforeEach(() => useUIStore.setState({ uiMode: 'expert' }))

  it('single-period: every tab except the multi-period Overview, in order', async () => {
    await renderResults()
    expect(groupIds()).toEqual(['summary', 'capacity', 'grid', 'control', 'reliability', 'commercial', 'handoff'])
    expect(tabIds()).toEqual(ALL_IDS.filter(id => id !== 'overview'))
  })

  it('multi-period: all twenty-seven tabs, in order', async () => {
    snapState.periods = [2030, 2040]
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    await screen.findByTestId('results-subtabs')   // Build holds Capacity Expansion + Overview
    expect(screen.getByTestId('results-tab-overview')).toBeTruthy()
    expect(tabIds()).toEqual(ALL_IDS)
  })

  it('a stored dispatch tab renders dispatch', async () => {
    localStorage.setItem('results:active-tab', 'dispatch')
    await renderResults()
    expect(screen.getByTestId('dispatch-stub')).toBeTruthy()
  })
})

// The docked compare rail is seeded from the Results tab on screen
// (RESULTS_TO_COMPARE_TAB). In Guided a stored hidden tab is displayed as
// adequacy, so the rail must be seeded from what is displayed — adequacy's
// compare tab (lost_load) — never from the hidden stored tab.
describe('compare rail seeding', () => {
  it('Guided with a stored hidden tab seeds from the displayed adequacy tab', async () => {
    useUIStore.setState({ uiMode: 'guided', compareRailOpen: true })
    localStorage.setItem('results:active-tab', 'prices')
    await renderResults()
    expect(screen.getByTestId('adequacy-stub')).toBeTruthy()
    expect(screen.getByTestId('compare-stub').getAttribute('data-initial-tab')).toBe('lost_load')
  })

  it('Expert seeds from the stored tab as before', async () => {
    useUIStore.setState({ uiMode: 'expert', compareRailOpen: true })
    localStorage.setItem('results:active-tab', 'prices')
    await renderResults()
    expect(screen.getByTestId('compare-stub').getAttribute('data-initial-tab')).toBe('prices')
  })
})

// P29 (B2, deferred spec §4.2): the page header in Guided names the hub
// design's reliability results; Expert keeps the base header.
describe('P29: the Results header', () => {
  const header = () => document.querySelector('header') as HTMLElement
  it('Guided: HUB DESIGN · RESULTS / Reliability results', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    await renderResults()
    expect(header().querySelector('h1')!.textContent).toBe('Reliability results')
    expect(header().textContent).toContain('Hub design · results')
    expect(header().textContent).not.toContain('Optimization results')
  })
  it('Expert: RESULTS · OPTIMIZATION / Optimization results', async () => {
    useUIStore.setState({ uiMode: 'expert' })
    await renderResults()
    expect(header().querySelector('h1')!.textContent).toBe('Optimization results')
    expect(header().textContent).not.toContain('RESULTS · OPTIMIZATION')
  })
})

// UX template audit M10 / owner decision D2 (a): result tabs opened from the
// Guided hub design offer the way back to the step the user came from.
describe('Back to Results', () => {
  it('Guided: returns to the hub design Results step, as the user’s move', async () => {
    const { useHubDesignStore } = await import('./hubDesign/hubDesignStore')
    useHubDesignStore.setState({ step: 'site', userMovedRail: false })
    useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'results' })
    await renderResults()
    fireEvent.click(screen.getByRole('button', { name: /Back to Results/ }))
    expect(useHubDesignStore.getState().step).toBe('results')
    expect(useHubDesignStore.getState().userMovedRail).toBe(true)
    expect(useUIStore.getState().activeSlidePanel).toBe('hubDesign')
  })

  it('Expert: no hub-design way back', async () => {
    useUIStore.setState({ uiMode: 'expert' })
    await renderResults()
    expect(screen.queryByRole('button', { name: /Back to Results/ })).toBeNull()
  })
})

// UX template audit (M1, M2): the Guided header names the group on screen,
// not always "Reliability", and the source-context line is Expert's.
describe('the Results header follows the group', () => {
  const header = () => document.querySelector('header') as HTMLElement
  it('Guided: names the group the user picked', async () => {
    // As Guided's "Open the detail" does: request the Investment case tab.
    useUIStore.setState({ uiMode: 'guided', resultsTabRequest: 'investment' })
    await renderResults()
    expect(header().querySelector('h1')!.textContent).toBe('Commercial & finance results')
    expect(header().textContent).toContain('What it costs and earns')
    expect(header().textContent).not.toContain('Adequacy and failure-mode')
  })

  it('Guided: no source-context line', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    await renderResults()
    expect(screen.queryByTestId('results-source-context')).toBeNull()
  })

  it('Expert: keeps the context line, without "selected entity: none"', async () => {
    useUIStore.setState({ uiMode: 'expert' })
    await renderResults()
    const line = screen.getByTestId('results-source-context')
    expect(line.textContent).not.toMatch(/selected entity: none/)
  })
})

describe('Results on a planning → dynamics study (guided-results 07)', () => {
  it.each(['guided', 'expert'] as const)('%s: only Hand-off is offered, with Reports, Exports and the Specialist packet', async mode => {
    kindState.kind = 'planning_dynamics'
    useUIStore.setState({ uiMode: mode })
    await renderResults()
    expect(groupIds()).toEqual(['handoff'])
    expect(tabIds()).toEqual(['reports', 'exports', 'specialist_packet'])
  })
})
