// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'

const { stub, status, decomposition } = vi.hoisted(() => ({
  decomposition: { current: null as Record<string, unknown> | null },
  stub: (testid: string) => ({ default: () => <div data-testid={testid} /> }),
  status: { current: { running: false, status: 'ok', condition: 'optimal', objective: 100, solve_time: 1.5 } as Record<string, unknown> },
}))

vi.mock('./results/SummaryTab', () => stub('summary-stub'))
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
vi.mock('./CompareView', () => stub('compare-stub'))
vi.mock('../api/simulation', () => ({
  simulationApi: { getStatus: vi.fn(async () => status.current) },
  resultsApi: { getGeneratorResults: vi.fn().mockResolvedValue({}) },
}))
vi.mock('../api/network', () => ({
  networkApi: {
    getSnapshots: vi.fn(async () => ({ snapshots: [], count: 0 })),
    getInvestmentPeriods: vi.fn().mockResolvedValue({ periods: [] }),
  },
}))
vi.mock('../api/results', () => ({ getObjectiveDecomposition: vi.fn(async () => decomposition.current) }))

import { getObjectiveDecomposition } from '../api/results'
import Results from './Results'

async function renderResults() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><Results /></QueryClientProvider>)
  await act(async () => { await new Promise(r => setTimeout(r, 20)) })
}

// On a loaded machine the reads can outlast renderResults(): wait for the pill to leave "loading…".
async function renderRead() {
  await renderResults()
  await waitFor(() => expect(screen.getByTestId('results-solve-pill').textContent).not.toBe('loading…'), { timeout: 5000 })
}

beforeEach(() => {
  localStorage.clear()
  useUIStore.setState({ currentProject: 'Demo', compareRailOpen: false, resultsTabRequest: null, uiMode: 'expert' })
})

// Template-e2e 58 (UX 38 ask 1): the header names the solve the results answer from, never "not run yet"
// beside the study's figures.
describe('the Results header names the solve (template-e2e 58)', () => {
  it('names the study\'s solve when the results are the study\'s', async () => {
    status.current = { running: false, status: 'idle', condition: null, objective: 7.7e6, solve_time: null }
    decomposition.current = { n_objective: 7.7e6, served_from: 'study' }
    await renderRead()
    expect(screen.getByTestId('results-solve-pill').textContent).toBe("the reliability study's solve")
  })

  it('keeps "not run yet" when nothing answered', async () => {
    status.current = { running: false, status: 'idle', condition: null, objective: null, solve_time: null }
    decomposition.current = null
    await renderRead()
    expect(screen.getByTestId('results-solve-pill').textContent).toBe('not run yet')
  })

  it('says on every tab that a damaged record of battery wear is left out', async () => {
    status.current = { running: false, status: 'idle', condition: null, objective: 7.7e6, solve_time: null }
    decomposition.current = { n_objective: 7.7e6, served_from: 'live', battery_wear_unreadable: true }
    await renderRead()
    expect((await screen.findByTestId('results-wear-unreadable')).textContent).toContain('leave the wear out. Solve again')
  })

  it.each([true, false])('says how the plan of process units was made, in the warning colour when it asks for one (%s)', async warn => {
    status.current = { running: false, status: 'idle', condition: null, objective: 7.7e6, solve_time: null }
    decomposition.current = { n_objective: 7.7e6, served_from: 'live', process_plan: { warn, text: 'How it was planned.' } }
    await renderResults()
    const line = await screen.findByTestId('results-process-plan')
    expect(line.textContent).toBe('How it was planned.')
    expect(line.className.includes('text-warn')).toBe(warn)
  })

  // template-e2e 51 (UX ask): a solve running, started here or elsewhere, reads as running, not "not run yet".
  it('reads "running" while a solve runs', async () => {
    status.current = { running: true, status: 'running', condition: null, objective: null, solve_time: null }
    decomposition.current = { n_objective: 100, served_from: 'live' }
    await renderRead()
    expect(screen.getByTestId('results-solve-pill').textContent).toBe('running')
  })

  // E1-62: beside the figures, and also when the project is opened again.
  it('says after a stopped run whose results are shown', async () => {
    const note = 'Run stopped. The results shown are still those of the earlier run.'
    status.current = { running: false, status: 'aborted', condition: 'user_aborted', objective: null, solve_time: null, last_run_note: note }
    decomposition.current = { n_objective: 100, served_from: 'live' }
    await renderRead()
    expect(screen.getByTestId('results-last-run-note').textContent).toBe(note)
  })

  it('says it once when the failure message in the header says it already', async () => {
    const shown = 'The results shown are still those of the earlier run.'
    status.current = { running: false, status: 'failed', condition: 'infeasible', objective: null, solve_time: null, dispatch: 'fresh',
      last_run_note: `The last run failed. ${shown}`, failure: { category: 'infeasible', title: 'Infeasible', hint: `Check the limits. ${shown}`, detail: null } }
    decomposition.current = { n_objective: 100, served_from: 'live' }
    await renderRead()
    expect(screen.queryByTestId('results-last-run-note')).toBeNull()
  })

  it('names the dispatch solve\'s condition when the live solve answered', async () => {
    status.current = { running: false, status: 'ok', condition: 'optimal', objective: 100, solve_time: 1.5 }
    decomposition.current = { n_objective: 100, served_from: 'live' }
    await renderRead()
    expect(screen.getByTestId('results-solve-pill').textContent).not.toMatch(/study|not run yet/)
  })
})

// UX-EASIER-1 (issue 06): until the source of the results is read, the pill says it is loading.
describe('the Results header while the source is being read', () => {
  it('says loading, not a solve status or "not run yet"', async () => {
    status.current = { running: false, status: 'ok', condition: 'optimal', objective: 100, solve_time: 1.5 }
    vi.mocked(getObjectiveDecomposition).mockImplementationOnce(() => new Promise(() => {}))
    await renderResults()
    expect(screen.getByTestId('results-solve-pill').textContent).toBe('loading…')
  })
})

describe('the averaged-loads line', () => {
  const loads_note = 'Uploaded loads are averaged onto the time steps.'
  const solved = { running: false, status: 'ok', condition: 'optimal', objective: 100, solve_time: 1.5, loads_note }

  it('stands over fresh results', async () => {
    status.current = { ...solved, dispatch: 'fresh' }
    decomposition.current = { n_objective: 100, served_from: 'live' }
    await renderRead()
    expect(screen.getByTestId('results-loads-note').textContent).toBe(loads_note)
  })

  it('is not said over out-of-date results, whose loads may have changed', async () => {
    status.current = { ...solved, dispatch: 'stale' }
    decomposition.current = { n_objective: 100, served_from: 'live' }
    await renderRead()
    expect(screen.queryByTestId('results-loads-note')).toBeNull()
  })
})
