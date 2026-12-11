// template-e2e 51: an open Results page missed a solve it did not start. Its
// status query polled only while it already saw `running`, so a solve run
// through the API (POST /simulation/run or the queue), or a backend restart
// that dropped an unsaved solve, left the old figures on screen until the page
// remounted. The page now polls the status while idle too and refreshes its
// results when the status names a different solve.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { nk } from '../utils/queryKeys'
import { simulationApi } from '../api/simulation'
import type { SimulationStatus } from '../api/types'
import { RESULTS_STATUS_IDLE_POLL_MS, refreshCue, solveSeen, useResultsStatus } from './useResultsStatus'
import { useSimulationStore } from '../store/simulationStore'

const status = (over: Partial<SimulationStatus>): SimulationStatus => ({
  running: false, status: 'completed', condition: 'optimal', objective: 12000, solve_time: 3.48,
  dispatch: 'fresh', failure: null, solved_at: null, objective_basis: 'lp_objective', objective_discounted_to: null,
  ...over,
} as SimulationStatus)

function setup(project: string | null = 'Demo') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const spy = vi.spyOn(qc, 'invalidateQueries')
  const wrapper = ({ children }: { children: ReactNode }) =>
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  const hook = renderHook(({ p }) => useResultsStatus(p), { wrapper, initialProps: { p: project } })
  const calls = (name: string, key: string) => spy.mock.calls.filter(([f]) =>
    JSON.stringify(f?.queryKey) === JSON.stringify(nk(name, key))).length
  return { hook, calls }
}

describe('useResultsStatus (template-e2e 51)', () => {
  let getStatus: ReturnType<typeof vi.spyOn>
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    getStatus = vi.spyOn(simulationApi, 'getStatus')
  })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('picks up a solve started through the API while the page sits idle', async () => {
    getStatus.mockResolvedValue(status({}))
    const { hook, calls } = setup()
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(12000))
    expect(calls('Demo', 'results')).toBe(0)
    // Elsewhere: POST /simulation/run finishes with another objective.
    getStatus.mockResolvedValue(status({ objective: 24000, solve_time: 0.65 }))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(24000))
    expect(calls('Demo', 'results')).toBe(1)
    expect(calls('Demo', 'flow')).toBe(1)
    expect(hook.result.current.refreshed).toBe('Updated from the latest solve.')
    // The same solve on the next idle poll refreshes nothing again.
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    expect(calls('Demo', 'results')).toBe(1)
  })

  it('a backend restart that drops an unsaved solve refreshes the figures', async () => {
    getStatus.mockResolvedValue(status({ objective: 24000, solve_time: 0.62 }))
    const { hook, calls } = setup()
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(24000))
    getStatus.mockRejectedValueOnce(new Error('connection refused'))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    expect(calls('Demo', 'results')).toBe(0)
    // Back up, holding no solve: the unsaved one is gone.
    getStatus.mockResolvedValue(status({ status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    await waitFor(() => expect(calls('Demo', 'results')).toBe(1))
    expect(calls('Demo', 'flow')).toBe(1)
    expect(hook.result.current.refreshed).toBe('Updated: the server no longer holds a solve for this project.')
  })
})

describe('useResultsStatus cue (UX plan point 2)', () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }) })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); useSimulationStore.setState({ status: 'idle' }) })

  it('this page\'s own run refreshes without the cue', async () => {
    const getStatus = vi.spyOn(simulationApi, 'getStatus').mockResolvedValue(status({ running: true, status: 'running' }))
    useSimulationStore.setState({ status: 'running' })
    const { hook, calls } = setup()
    await waitFor(() => expect(hook.result.current.data?.running).toBe(true))
    getStatus.mockResolvedValue(status({ objective: 24000 }))
    await act(async () => { await vi.advanceTimersByTimeAsync(1600) })
    await waitFor(() => expect(calls('Demo', 'results')).toBe(1))
    expect(hook.result.current.refreshed).toBeNull()
  })

  it('the cue clears after its timeout and on the next interaction', async () => {
    const getStatus = vi.spyOn(simulationApi, 'getStatus').mockResolvedValue(status({}))
    const { hook } = setup()
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(12000))
    getStatus.mockResolvedValue(status({ objective: 24000 }))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    await waitFor(() => expect(hook.result.current.refreshed).not.toBeNull())
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab' })) })
    expect(hook.result.current.refreshed).toBeNull()
    getStatus.mockResolvedValue(status({ objective: 36000 }))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    await waitFor(() => expect(hook.result.current.refreshed).not.toBeNull())
    await act(async () => { await vi.advanceTimersByTimeAsync(10_050) })
    expect(hook.result.current.refreshed).toBeNull()
  })
})

// GK B mutants on #2603: the previous read and the cue belong to one project.
describe('useResultsStatus across a project switch', () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }) })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('the first read after a switch refreshes nothing and shows no cue', async () => {
    vi.spyOn(simulationApi, 'getStatus')
      .mockResolvedValueOnce(status({}))
      .mockResolvedValue(status({ objective: 24000, solve_time: 0.65 }))
    const { hook, calls } = setup('A')
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(12000))
    hook.rerender({ p: 'B' })
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(24000))
    expect(calls('B', 'results')).toBe(0)
    expect(hook.result.current.refreshed).toBeNull()
  })

  it('a cue shown for one project clears on a switch to another', async () => {
    const getStatus = vi.spyOn(simulationApi, 'getStatus').mockResolvedValue(status({}))
    const { hook } = setup('A')
    await waitFor(() => expect(hook.result.current.data?.objective).toBe(12000))
    getStatus.mockResolvedValue(status({ objective: 24000 }))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    await waitFor(() => expect(hook.result.current.refreshed).not.toBeNull())
    hook.rerender({ p: 'B' })
    await waitFor(() => expect(hook.result.current.data).toBeDefined())
    expect(hook.result.current.refreshed).toBeNull()
  })
})

describe('refreshCue', () => {
  it('names the run by when it finished, never by an id', () => {
    expect(refreshCue(status({ solved_at: '2026-12-11T18:55:16Z' }))).toMatch(/^Updated from the solve that finished 11 Dec, \d\d:55\.$/)
    expect(refreshCue(status({}))).toBe('Updated from the latest solve.')
    expect(refreshCue(status({ status: 'idle', dispatch: 'none', objective: null }))).toBe('Updated: the server no longer holds a solve for this project.')
  })
})

describe('solveSeen', () => {
  it('a different fresh solve is seen', () => {
    expect(solveSeen(status({}), status({ objective: 24000 }))).toBe(true)
  })
  it('the same solve, a first read or a cleared dispatch is not', () => {
    expect(solveSeen(status({}), status({}))).toBe(false)
    expect(solveSeen(undefined, status({}))).toBe(false)
    expect(solveSeen(status({}), status({ dispatch: 'none', objective: null }))).toBe(false)
  })
  it('a backend that forgot its solve (restart, status back to idle) is seen', () => {
    expect(solveSeen(status({}), status({ status: 'idle', condition: null, objective: null, solve_time: null, dispatch: 'none' }))).toBe(true)
    expect(solveSeen(status({ status: 'idle', dispatch: 'none', objective: null }), status({ status: 'idle', dispatch: 'none', objective: null }))).toBe(false)
  })
  it('a solve that failed after a fresh one is seen', () => {
    expect(solveSeen(status({}), status({ status: 'failed', condition: 'infeasible', dispatch: 'none', objective: null }))).toBe(true)
  })
  it('a solve starting is not (the figures refresh when it ends)', () => {
    expect(solveSeen(status({}), status({ running: true, status: 'running', condition: null, objective: null, solve_time: null }))).toBe(false)
  })
  it('leaving running is seen even when the id repeats', () => {
    expect(solveSeen(status({ running: true, status: 'running' }), status({}))).toBe(true)
  })
})
