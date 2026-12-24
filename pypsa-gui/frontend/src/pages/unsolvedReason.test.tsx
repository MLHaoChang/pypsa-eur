// A saved project whose only results are a power flow the app no longer shows
// reads as not solved, and Compare and the queue say why.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../api/projects', () => ({
  projectsApi: { resultsSummary: vi.fn(), compareState: vi.fn() },
}))
vi.mock('../api/solveQueue', async original => ({
  ...(await original<object>()),
  solveQueueApi: { resultsBundle: vi.fn() },
}))

import { projectsApi } from '../api/projects'
import { solveQueueApi } from '../api/solveQueue'
import { LoadingTab, OverviewTab } from './CompareView'
import { JobResultsPreview } from './SolveQueuePanel'

const REASON = 'The AC power flow isn’t available for a project with investment periods.'
const state = (name: string, unsolved_reason: string | null) => ({
  name, unsolved_reason, dispatch_status: unsolved_reason ? 'none' : 'fresh',
  installed_capacity_by_carrier: {}, optimised_capacity_by_carrier: null,
  storage_capacity_by_carrier: {}, store_capacity_by_carrier: {},
  peak_demand_mw: 0, total_energy_mwh: 0, objective: null, solve_time: null,
  snapshot_start: null, snapshot_end: null, snapshot_count: 0,
})

const show = (ui: React.ReactElement) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    {ui}
  </QueryClientProvider>,
)

beforeEach(() => {
  vi.mocked(projectsApi.resultsSummary).mockImplementation(async name => ({
    project: name, has_solve: name === 'solved', periods: [],
    unsolved_reason: name === 'solved' ? null : REASON,
  }) as never)
  vi.mocked(projectsApi.compareState).mockImplementation(
    async name => state(name, name === 'solved' ? null : REASON) as never)
})

describe('why a saved project reads as not solved', () => {
  it.each([['a tab of results', LoadingTab], ['the overview', OverviewTab]])('is shown in %s', async (_, Tab) => {
    show(<Tab a="solved" b="flow" />)
    expect(await screen.findByText(`“flow”: ${REASON}`)).toBeTruthy()
    expect(screen.queryByText(/“solved”:/)).toBeNull()
  })

  it.each([
    [{ available: false, unsolved_reason: REASON }, REASON],
    [null, 'No dispatch on disk for this project.'],
  ])('is shown in the queue', async (bundle, text) => {
    vi.mocked(solveQueueApi.resultsBundle).mockResolvedValue(bundle as never)
    show(<JobResultsPreview name="flow" />)
    expect(await screen.findByText(text)).toBeTruthy()
  })
})
