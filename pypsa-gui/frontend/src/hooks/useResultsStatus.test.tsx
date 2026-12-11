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
import { RESULTS_STATUS_IDLE_POLL_MS, solveSeen, useResultsStatus } from './useResultsStatus'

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
    // Back up with the saved solve.
    getStatus.mockResolvedValue(status({}))
    await act(async () => { await vi.advanceTimersByTimeAsync(RESULTS_STATUS_IDLE_POLL_MS + 50) })
    await waitFor(() => expect(calls('Demo', 'results')).toBe(1))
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
  it('leaving running is seen even when the id repeats', () => {
    expect(solveSeen(status({ running: true, status: 'running' }), status({}))).toBe(true)
  })
})
