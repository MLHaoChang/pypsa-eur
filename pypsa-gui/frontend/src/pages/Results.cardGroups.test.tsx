// W10 R1 (card-workspaces.md §8): the results grouped by card. A card outside
// the scope stays in the strip, greyed, and opens to ScopeGate's "Outside
// scope" with the earlier results kept below, dimmed and read-only (RC3 A);
// each group header says how fresh its results are and keeps a slot for H2b;
// Asset Detail is a drawer over the tab beneath it.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import type { FlowScopeRegistry } from '../api/flow'

const { design, stub, status, getFlowScope, processView, runOutOfDate } = vi.hoisted(() => ({
  design: { current: undefined as { state?: string; answer: object | null } | undefined },
  runOutOfDate: { current: false },
  stub: (testid: string) => ({ default: () => <div data-testid={testid} /> }),
  status: { current: {} as Record<string, unknown> },
  getFlowScope: vi.fn(),
  processView: { current: { products: [], process_units: [] } as { products: unknown[]; process_units: unknown[] } },
}))

vi.mock('./results/CapacityExpansion', () => stub('capex-stub'))
vi.mock('./ReportsPanel', () => stub('reports-stub'))
vi.mock('./results/ExportsTab', () => stub('exports-stub'))
vi.mock('./results/SpecialistPacketTab', () => stub('packet-stub'))
vi.mock('./results/EquipmentScheduleTab', () => stub('schedule-stub'))
vi.mock('./results/Dispatch', () => stub('dispatch-stub'))
vi.mock('./results/LoadFlow', () => stub('loadflow-stub'))
vi.mock('./results/Prices', () => stub('prices-stub'))
vi.mock('./results/Emissions', () => stub('emissions-stub'))
vi.mock('./results/Economics', () => stub('economics-stub'))
vi.mock('./results/AggregatedOverview', () => stub('aggregated-stub'))
vi.mock('./results/Curtailment', () => stub('curtailment-stub'))
vi.mock('./results/LostLoadTab', () => stub('lostload-stub'))
vi.mock('./results/AdequacyTab', () => stub('adequacy-stub'))
vi.mock('./results/IntegratedDesignTab', () => ({ ...stub('design-stub'),
  IntegratedDesignLine: ({ open }: { open: () => void }) => <button data-testid="design-line" onClick={open} /> }))
vi.mock('../hooks/useIntegratedDesign', () => ({ useIntegratedDesign: () => ({ data: design.current }) }))
vi.mock('./results/FmeaTab', () => stub('fmea-stub'))
vi.mock('./results/StorageCycling', () => stub('storage-stub'))
vi.mock('./results/EnergyFlowsTab', () => stub('flows-stub'))
vi.mock('./results/LoadShapeTab', () => stub('loadshape-stub'))
vi.mock('./results/asset/AssetDetail', () => stub('asset-stub'))
vi.mock('./results/InvestmentTab', () => stub('investment-stub'))
vi.mock('./results/GridStudyTabs', () => ({
  GridCodeTab: () => <div data-testid="gridcode-stub" />,
  ElectricalDesignTab: () => <div data-testid="electrical-stub" />,
}))
vi.mock('./results/ControlStudyTabs', () => ({
  IslandTab: () => <div data-testid="island-stub" />,
  GridFormingTab: () => <div data-testid="gridforming-stub" />,
}))
vi.mock('./results/SummaryTab', () => stub('summary-stub'))
vi.mock('./CompareView', () => ({ default: () => <div data-testid="compare-stub" /> }))
vi.mock('../api/simulation', () => ({
  simulationApi: { getStatus: () => Promise.resolve(status.current) },
  resultsApi: {
    getGeneratorResults: vi.fn().mockResolvedValue({}),
    getSummary: vi.fn().mockResolvedValue({}),
    getProcessView: () => Promise.resolve(processView.current),
  },
}))
// The results flow's verdict on the run; no reader has served figures here.
vi.mock('../hooks/useResultsOutOfDate', () => ({
  useResultsOutOfDate: () => runOutOfDate.current,
  useOutOfDateFiguresServed: () => false,
}))
vi.mock('../api/network', () => ({
  networkApi: {
    getSnapshots: vi.fn().mockResolvedValue({ snapshots: [], count: 0 }),
    getInvestmentPeriods: vi.fn().mockResolvedValue({ periods: [] }),
  },
}))
vi.mock('../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/flow')>()
  return { ...actual, getFlowScope: (...a: unknown[]) => getFlowScope(...a) }
})

import Results, { DESIGN_SUBTITLE } from './Results'

const opt = (id: string) => ({ id, label: id, status: 'available' as const, reason: null })
function registry(groups: string[]): FlowScopeRegistry {
  const ids = ['capacity', 'grid', 'control', 'reliability', 'commercial', 'handoff']
  return {
    cards: ids.map(id => ({ id, label: id, options: [opt('a')], locked_reason: null, intended: [], sections: [] })),
    scope: { version: 1, groups, options: Object.fromEntries(ids.map(id => [id, groups.includes(id) ? ['a'] : []])),
      source: 'project', preset_id: 'p' },
    preset: { version: 1, groups, options: {} },
  } as unknown as FlowScopeRegistry
}

async function renderResults() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const page = render(<QueryClientProvider client={client}><Results /></QueryClientProvider>)
  await act(async () => { await new Promise(r => setTimeout(r, 30)) })
  return page
}

beforeEach(() => {
  localStorage.clear()
  design.current = undefined
  status.current = { running: false, status: 'done', condition: 'optimal', objective: 5, solve_time: 1, dispatch: 'fresh' }
  getFlowScope.mockResolvedValue(registry(['capacity', 'grid', 'reliability', 'commercial', 'handoff']))
  processView.current = { products: [], process_units: [] }
  runOutOfDate.current = false
  useUIStore.setState({ uiMode: 'expert', currentProject: 'Demo', compareRailOpen: false,
    resultsTabRequest: null, activeSlidePanel: 'results' })
})

describe('the group strip', () => {
  it('lists Summary and the six cards, in the registry order', async () => {
    await renderResults()
    const ids = Array.from(document.querySelectorAll('[data-testid^="results-group-"]'))
      .map(el => el.getAttribute('data-testid')!.slice('results-group-'.length))
    expect(ids).toEqual(['summary', 'capacity', 'grid', 'control', 'reliability', 'commercial', 'handoff'])
  })

  it('an out-of-scope card stays in the strip, greyed, and opens to "Outside scope"', async () => {
    await renderResults()
    const control = screen.getByTestId('results-group-control')
    expect(control.getAttribute('data-outside-scope')).toBe('true')
    expect(screen.getByTestId('results-group-grid').getAttribute('data-outside-scope')).toBeNull()
    fireEvent.click(control)
    expect(screen.getByTestId('results-outside-scope').textContent).toContain('Outside scope.')
    expect(screen.getByTestId('results-outside-scope-add')).toBeTruthy()
    // Its tabs read what the island study holds: those stay below, dimmed (RC3).
    expect(screen.getByTestId('results-earlier').textContent).toContain('Read-only while Control is outside the scope')
  })

  it('earlier results of a switched-off card stay below, dimmed and read-only', async () => {
    getFlowScope.mockResolvedValue(registry(['capacity', 'commercial']))
    localStorage.setItem('results:active-tab', 'loadflow')
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-grid'))
    expect(screen.getByTestId('results-outside-scope')).toBeTruthy()
    const earlier = screen.getByTestId('results-earlier')
    expect(earlier.textContent).toContain('Read-only while AC power flow & grid is outside the scope')
    const body = within(earlier).getByTestId('loadflow-stub').closest('[inert]')
    expect(body).toBeTruthy()
    expect(body!.className).toContain('opacity-50')
  })

  it('a card in scope with no tab yet says so; a card with tabs shows its card tabs', async () => {
    getFlowScope.mockResolvedValue(registry(['capacity', 'control', 'reliability', 'handoff']))
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-control'))
    expect(Array.from(document.querySelectorAll('[data-testid^="results-cardtab-"]')).map(el => el.textContent))
      .toEqual(['Island & ride-through', 'Grid-forming'])
    fireEvent.click(screen.getByTestId('results-group-handoff'))
    expect(Array.from(document.querySelectorAll('[data-testid^="results-cardtab-"]')).map(el => el.textContent))
      .toEqual(['Reports', 'Exports', 'Equipment schedule', 'Specialist packet'])
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    const tabs = Array.from(document.querySelectorAll('[data-testid^="results-cardtab-"]'))
      .map(el => el.textContent)
    expect(tabs).toEqual(['Build', 'Operation', 'Curtailment', 'Costs & prices'])
    fireEvent.click(screen.getByTestId('results-cardtab-operation'))
    expect(screen.getByTestId('results-subviews').textContent).toContain('Dispatch')
  })
})

describe('the integrated design', () => {
  it.each(['guided', 'expert'] as const)('comes first in %s, and opens by itself only with a result', async uiMode => {
    useUIStore.setState({ uiMode })
    for (const [answer, opens] of [[null, 'adequacy-stub'], [{}, 'design-stub']] as const) {
      design.current = { answer }
      const { unmount } = await renderResults()
      fireEvent.click(screen.getByTestId('results-group-reliability'))
      expect(document.querySelector('[data-testid^="results-cardtab-"]')!.textContent).toBe('Integrated design')
      expect(screen.getByTestId(opens)).toBeTruthy()
      unmount()
      localStorage.clear()
    }
  })

  it('a tab kept from another project opens only with a result, and one picked here stays', async () => {
    for (const [state, opens] of [['none', 'summary-stub'], ['current', 'design-stub']] as const) {
      localStorage.setItem('results:solve-seen', 'optimal|5|1')  // else a new solve opens Summary
      localStorage.setItem('results:active-tab', 'integrated_design')
      design.current = { state, answer: state === 'none' ? null : {} }
      const { unmount } = await renderResults()
      expect(screen.getByTestId(opens)).toBeTruthy()
      if (state === 'none') {
        fireEvent.click(screen.getByTestId('design-line'))
        expect(screen.getByTestId('design-stub')).toBeTruthy()
      }
      unmount()
    }
  })

  it('is shown when the assistant asks for it, though it is the stored tab and nothing was run', async () => {
    localStorage.setItem('results:solve-seen', 'optimal|5|1')  // else a new solve opens Summary
    localStorage.setItem('results:active-tab', 'integrated_design')
    design.current = { state: 'none', answer: null }
    await renderResults()
    expect(screen.getByTestId('summary-stub')).toBeTruthy()
    act(() => useUIStore.setState({ resultsTabRequest: 'integrated_design' }))
    expect(screen.getByTestId('design-stub')).toBeTruthy()
  })

  it('a design that was run is shown and can be used outside the scope', async () => {
    getFlowScope.mockResolvedValue(registry(['capacity', 'commercial']))
    design.current = { state: 'current', answer: {} }
    await renderResults()
    fireEvent.click(screen.getByTestId('design-line'))
    expect(screen.getByTestId('design-stub').closest('[inert]')).toBeNull()
    expect(screen.queryByTestId('results-outside-scope')).toBeNull()
    fireEvent.click(screen.getByTestId('results-cardtab-adequacy'))
    expect(screen.getByTestId('results-outside-scope')).toBeTruthy()
  })

  it('without a result it says "Outside scope" like the other tabs', async () => {
    getFlowScope.mockResolvedValue(registry(['capacity', 'commercial']))
    design.current = { state: 'none', answer: null }
    await renderResults()
    fireEvent.click(screen.getByTestId('design-line'))
    expect(screen.getByTestId('results-outside-scope')).toBeTruthy()
  })

  it('a failed solve is not told as a failure of the design', async () => {
    status.current = { running: false, status: 'failed', condition: null, objective: null, solve_time: null, failure: { title: 'Infeasible', hint: null } }
    design.current = { state: 'current', answer: {} }
    await renderResults()
    fireEvent.click(screen.getByTestId('design-line'))
    expect(screen.queryByTestId('results-ghead-failed')).toBeNull()
    fireEvent.click(screen.getByTestId('results-cardtab-adequacy'))
    expect(await screen.findByTestId('results-ghead-failed')).toBeTruthy()
  })

  it('is one click from Summary, and says nothing of the solve: no freshness, hours or band', async () => {
    runOutOfDate.current = true
    await renderResults()
    expect(screen.getByText('Horizon filter')).toBeTruthy()
    fireEvent.click(screen.getByTestId('design-line'))
    expect(screen.getByTestId('design-stub')).toBeTruthy()
    expect(screen.queryByText('Horizon filter')).toBeNull()
    expect(screen.queryByTestId('results-ghead-freshness')).toBeNull()
    expect(screen.queryByTestId('results-solve-pill')).toBeNull()
    expect(document.body.textContent).toContain(DESIGN_SUBTITLE)
    expect(document.body.textContent).not.toMatch(/from the last solve|window /)
    fireEvent.click(screen.getByTestId('results-cardtab-adequacy'))
    expect(screen.getByTestId('results-ghead-freshness')).toBeTruthy()
    expect(screen.getByTestId('results-solve-pill')).toBeTruthy()
    expect(document.body.textContent).toMatch(/from the last solve[\s\S]*window /)
  })
})

describe('Hand-off (R6)', () => {
  it('opens on Reports, and Exports, the Equipment schedule and the Specialist packet are its other tabs', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-handoff'))
    expect(screen.getByTestId('reports-stub')).toBeTruthy()
    expect(screen.queryByTestId('results-gempty')).toBeNull()
    fireEvent.click(screen.getByTestId('results-cardtab-exports'))
    expect(screen.getByTestId('exports-stub')).toBeTruthy()
    fireEvent.click(screen.getByTestId('results-cardtab-equipment_schedule'))
    expect(screen.getByTestId('schedule-stub')).toBeTruthy()
    fireEvent.click(screen.getByTestId('results-cardtab-specialist_packet'))
    expect(screen.getByTestId('packet-stub')).toBeTruthy()
    // Hand-off is the end of the road: no "Next" pointing on.
    expect(screen.queryByTestId('results-next-handoff')).toBeNull()
  })

  it('the last tab of another group ends with Next: Hand-off › Reports', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    expect(screen.queryByTestId('results-next-handoff')).toBeNull()   // Build is not the last card tab
    fireEvent.click(screen.getByTestId('results-cardtab-costs_prices'))
    fireEvent.click(within(screen.getByTestId('results-next-handoff')).getByRole('button'))
    expect(screen.getByTestId('reports-stub')).toBeTruthy()
    expect(screen.getByTestId('results-group-handoff').getAttribute('aria-current')).toBe('true')
  })

  it('with a past run on screen, Hand-off still shows its tabs beside the run chrome', async () => {
    useUIStore.setState({ discussedRun: { runId: 'run-past', section: 'results_capacity' } })
    try {
      await renderResults()
      fireEvent.click(screen.getByTestId('results-group-handoff'))
      fireEvent.click(screen.getByTestId('results-cardtab-exports'))
      expect(screen.getByTestId('exports-stub')).toBeTruthy()
      expect(screen.getByTestId('discussed-run-chrome').getAttribute('data-run-id')).toBe('run-past')
    } finally { useUIStore.setState({ discussedRun: null }) }
  })

  it('the Reports sidebar row and every other entry land on Hand-off › Reports', () => {
    useUIStore.setState({ activeSlidePanel: null, resultsTabRequest: null })
    useUIStore.getState().setSlidePanel('reports')
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('reports')
  })
})

describe('Hand-off out of date (provenance-graph 14)', () => {
  it('Hand-off says the run is out of date though no reader served figures; other tabs show no band', async () => {
    runOutOfDate.current = true
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    expect(screen.queryByTestId('results-out-of-date')).toBeNull()
    expect(screen.queryByTestId('results-out-of-date-band')).toBeNull()
    fireEvent.click(screen.getByTestId('results-group-handoff'))
    expect(screen.getByTestId('results-out-of-date')).toBeTruthy()
    expect(screen.queryByTestId('results-out-of-date-band')).toBeNull()
    fireEvent.click(screen.getByTestId('results-cardtab-exports'))
    expect(screen.getByTestId('results-out-of-date')).toBeTruthy()
  })
})

describe('the group header', () => {
  it('shows freshness, the "Out of date" pill when stale, and an empty slot for H2b', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    expect(screen.getByTestId('results-ghead-freshness').textContent).toContain('From the latest run')
    expect(screen.getByTestId('results-ghead-slot').children.length).toBe(0)
    status.current = { ...status.current, dispatch: 'stale' }
    await renderResults()
    fireEvent.click(screen.getAllByTestId('results-group-capacity')[1])
    expect(screen.getAllByTestId('results-ghead-freshness')[1].textContent).toContain('Out of date')
  })

  it('names a failed run in the server’s words', async () => {
    status.current = { running: false, status: 'failed', condition: null, objective: null, solve_time: null,
      failure: { category: 'infeasible', title: 'The model is infeasible', hint: 'Check the demand.', detail: '' } }
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    expect(screen.getByTestId('results-ghead-failed').textContent)
      .toContain('Did not complete: The model is infeasible. Check the demand.')
    fireEvent.click(screen.getByTestId('results-ghead-failed-open'))
    expect(useUIStore.getState().activeSection).toBe('readiness')
  })
})

describe('Asset Detail', () => {
  it('opens as a drawer over the tab beneath it and closes back to it', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    fireEvent.click(screen.getByTestId('results-cardtab-operation'))
    fireEvent.click(screen.getByTestId('results-tab-asset'))
    expect(screen.getByTestId('asset-drawer')).toBeTruthy()
    expect(screen.getByTestId('asset-stub')).toBeTruthy()
    expect(screen.getByTestId('dispatch-stub')).toBeTruthy()   // still mounted beneath
    fireEvent.click(screen.getByTestId('asset-drawer-close'))
    expect(screen.queryByTestId('asset-drawer')).toBeNull()
    expect(screen.getByTestId('dispatch-stub')).toBeTruthy()
  })
})

describe('the Grid card (W10 R2)', () => {
  it('holds Load flow, Grid code & connection and Electrical design as its card tabs', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-grid'))
    const tabs = Array.from(document.querySelectorAll('[data-testid^="results-cardtab-"]')).map(el => el.textContent)
    expect(tabs).toEqual(['Load flow', 'Grid code & connection', 'Electrical design'])
    fireEvent.click(screen.getByTestId('results-cardtab-grid_code'))
    expect(screen.getByTestId('gridcode-stub')).toBeTruthy()
    fireEvent.click(screen.getByTestId('results-cardtab-electrical_design'))
    expect(screen.getByTestId('electrical-stub')).toBeTruthy()
  })

  it('opens the study tab the assistant or the legacy Grid study results address asks for', async () => {
    useUIStore.setState({ resultsTabRequest: 'electrical_design' })
    await renderResults()
    expect(screen.getByTestId('electrical-stub')).toBeTruthy()
    expect(document.querySelector('[data-active-results-tab]')?.getAttribute('data-active-results-tab')).toBe('electrical_design')
  })

  it('Guided shows an asked-for study tab as an advanced tab', async () => {
    useUIStore.setState({ uiMode: 'guided', resultsTabRequest: 'grid_code' })
    await renderResults()
    expect(screen.getByTestId('gridcode-stub')).toBeTruthy()
  })
})

describe('the Control card (W10 R3)', () => {
  beforeEach(() => getFlowScope.mockResolvedValue(registry(['capacity', 'control'])))

  it('holds Island & ride-through and Grid-forming as its card tabs', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-control'))
    fireEvent.click(screen.getByTestId('results-cardtab-island'))
    expect(screen.getByTestId('island-stub')).toBeTruthy()
    fireEvent.click(screen.getByTestId('results-cardtab-grid_forming'))
    expect(screen.getByTestId('gridforming-stub')).toBeTruthy()
  })

  it('shows no Run freshness: the tabs read a study, not the Run', async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-control'))
    expect(screen.queryByTestId('results-ghead-freshness')).toBeNull()
  })

  it('opens the tab the assistant asks for, and Guided shows it as an advanced tab', async () => {
    useUIStore.setState({ uiMode: 'guided', resultsTabRequest: 'grid_forming' })
    await renderResults()
    expect(screen.getByTestId('gridforming-stub')).toBeTruthy()
  })
})

describe('the Products view (guided-results 09)', () => {
  const costsViews = async () => {
    await renderResults()
    fireEvent.click(screen.getByTestId('results-group-capacity'))
    fireEvent.click(screen.getByTestId('results-cardtab-costs_prices'))
    return screen.getByTestId('results-subviews').textContent ?? ''
  }

  it('shows on a product bus and stays hidden when the solve has process units but no product', async () => {
    processView.current = { products: [], process_units: [{ name: 'haber', product_bus: 'NH3 bus' }] }
    expect(await costsViews()).not.toContain('Products')
  })

  it('shows when the process view lists a product', async () => {
    processView.current = { products: [{ bus: 'NH3 bus' }], process_units: [{ name: 'haber', product_bus: 'NH3 bus' }] }
    expect(await costsViews()).toContain('Products')
  })
})
