// The goal of the integrated design in Expert: its own tab with its own save, and the end of every link to the allowed
// shortfall, which both goals hold.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import examples from './hubDesign/__fixtures__/integratedGoal.json'
import { useDesignGoalStore } from '../store/designGoalStore'
import { useUIStore } from '../store/uiStore'
import { useImprovePrefillStore } from './hubDesign/improvePrefill'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('../api/client', async original => ({ ...await original<object>(), default: http }))
vi.mock('../api/simulation', async original => ({
  ...await original<object>(),
  simulationApi: {
    getSolverConfig: vi.fn().mockResolvedValue({ solver_name: 'highs', solver_options: {}, voll: 0, co2_limit_t_per_yr: 900 }),
    checkSolvers: vi.fn().mockResolvedValue({ highs: true }), updateSolverConfig: vi.fn().mockResolvedValue({}),
  },
}))
vi.mock('../api/scuc', async original => ({
  ...await original<object>(), scucApi: { links: vi.fn(async () => ({ links: [], storage: [] })) },
}))
import SolverSettings from './SolverSettings'

let page: unknown
beforeEach(() => {
  page = examples.confirmed
  Element.prototype.scrollIntoView = vi.fn()
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'expert', solverBlockRequest: null })
  useDesignGoalStore.setState({ edits: {}, request: null })
  http.get.mockImplementation(async (url: string) => {
    if (url.endsWith('/integrated-design/goal')) { if (!page) throw new Error('409'); return { data: page } }
    return { data: [] }
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks(); useImprovePrefillStore.setState({ prefill: null }) })
const mount = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><SolverSettings /></QueryClientProvider>)
const card = () => document.getElementById('integrated-goal-card')

it('has a tab of its own, saved by itself; the other tabs keep "Save settings"', async () => {
  mount()
  expect(await screen.findByText('Save settings')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Integrated design' }))
  expect(await screen.findByRole('button', { name: 'Save goal' })).toBeTruthy()
  expect(screen.queryByText('Save settings')).toBeNull()
})

it('a link to the reliability goal ends on the allowed shortfall there', async () => {
  useUIStore.setState({ solverBlockRequest: 'goal' })
  mount()
  await waitFor(() => expect(document.activeElement?.getAttribute('aria-label')).toBe('Expected shortfall, h a year'))
  expect(card()).toBeTruthy()
  expect(useUIStore.getState().solverBlockRequest).toBeNull()
})

it('waits with such a link until the goal is read', async () => {
  let answer = (_: unknown) => {}
  page = new Promise(done => { answer = done })
  http.get.mockImplementation(async (url: string) => ({ data: url.endsWith('/integrated-design/goal') ? await page : [] }))
  useUIStore.setState({ solverBlockRequest: 'goal' })
  mount()
  await screen.findByText('Save settings')
  await act(async () => { await new Promise(r => setTimeout(r, 50)) })
  expect(useUIStore.getState().solverBlockRequest).toBe('goal')
  await act(async () => answer(examples.confirmed))
  await waitFor(() => expect(document.activeElement?.getAttribute('aria-label')).toBe('Expected shortfall, h a year'))
})

it('each value moves only where that goal holds it: without a CO₂ target the limit stays here', async () => {
  const { groups, ...rest } = examples.confirmed
  page = { ...rest, groups: groups.map(g => ({ ...g, rows: g.rows.filter(r => !r.id.startsWith('co2/')) })) }
  useUIStore.setState({ solverBlockRequest: 'co2' })
  mount()
  expect(await screen.findByTestId('solver-goal-lole-shared')).toBeTruthy()
  expect(screen.queryByTestId('solver-goal-co2-shared')).toBeNull()
  await waitFor(() => expect(useUIStore.getState().solverBlockRequest).toBeNull())
  expect(card()).toBeNull()
})

it.each(['cannot be read', 'was filled in by an Improve card'])('stays on the old field when the goal %s', async why => {
  if (why === 'cannot be read') page = null
  else useImprovePrefillStore.getState().set({ project: 'Demo', title: 'x', goal: { target_lole_h: '4' } })
  useUIStore.setState({ solverBlockRequest: 'goal' })
  mount()
  expect(await screen.findByTestId('solver-goal-lole')).toBeTruthy()
  await waitFor(() => expect(useUIStore.getState().solverBlockRequest).toBeNull())
  expect(card()).toBeNull()
  expect(useDesignGoalStore.getState().request).toBeNull()
})

it('shows the stored CO₂ limit, not the one of an older draft', async () => {
  useUIStore.setState({ solverBlockRequest: 'voll' })
  mount()
  expect((await screen.findByTestId('solver-goal-co2-shared')).textContent).toContain('900 t')
})

it('a link to the CO₂ limit ends on it, and one to the ENS target stays with the reliability goal', async () => {
  useUIStore.setState({ solverBlockRequest: 'co2' })
  mount()
  await waitFor(() => expect(document.activeElement?.closest('li')?.id).toBe('integrated-goal-row-co2/site//any'))
  act(() => useUIStore.setState({ solverBlockRequest: 'reliability' }))
  expect(await screen.findByTestId('solver-goal-ens')).toBeTruthy()
  expect(card()).toBeNull()
})

it.each([['guided', 'Demo'], ['expert', null]] as const)('has no such tab in %s with the project %s', async (uiMode, currentProject) => {
  useUIStore.setState({ uiMode, currentProject })
  mount()
  await screen.findByText('Save settings')
  expect(screen.queryByRole('button', { name: 'Integrated design' })).toBeNull()
})
