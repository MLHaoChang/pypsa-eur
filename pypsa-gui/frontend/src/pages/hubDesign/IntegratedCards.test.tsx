// The cards of the integrated design in sections 8 and 9: what is typed in the goal is kept, a link finds its target, and a
// value that the reliability study shares is edited in one place.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import examples from './__fixtures__/integratedGoal.json'
import type { GoalPage } from '../../api/integratedDesign'
import { goal } from '../../test/fixtures/reliabilityGoal'
import { useDesignGoalStore } from '../../store/designGoalStore'
import { useSimulationStore } from '../../store/simulationStore'
import { useUIStore } from '../../store/uiStore'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('../../api/client', async original => ({ ...await original<object>(), default: http }))
const toast = vi.hoisted(() => vi.fn())
vi.mock('react-hot-toast', async original => ({ ...await original<object>(), default: toast }))

import { ReliabilityGoalEditor } from '../../components/reliabilityGoal/ReliabilityGoalEditor'
import { CO2_LIMIT } from '../../hooks/useReliabilityGoal'
import { openDesignGoal } from '../../layout/flowNavigation'
import { DESIGN_GOAL_TITLE, SHARED_CO2, SHARED_SHORTFALL } from './designGoalWords'
import { DESIGN_GOAL_INTRO, IntegratedGoalCard, IntegratedRunCard } from './IntegratedCards'
import { GOAL_KEPT } from './IntegratedGoal'
import { RUN_AFTER_SOLVE, RUN_GOAL_UNSAVED, RUN_WHEN } from './IntegratedRun'

const all = examples as unknown as Record<string, GoalPage>
const STEPS = ['baseline', 'upgrade', 'compliance'].map(id => ({ id, state: 'waiting' }))
let readable: boolean
const show = (of: ReactElement) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{of}</QueryClientProvider>)
const hours = () => screen.findByRole('spinbutton', { name: 'Expected shortfall, h a year' }) as Promise<HTMLInputElement>
const reloadAsks = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))

beforeEach(() => {
  vi.clearAllMocks()
  readable = true
  useUIStore.setState({ currentProject: 'My site', uiMode: 'expert', readOnly: false, solverBlockRequest: null })
  useSimulationStore.setState({ status: 'idle' })
  useDesignGoalStore.setState({ edits: {}, request: null })
  http.get.mockImplementation(async (url: string) => {
    if (url.endsWith('/goal') && !readable) throw new Error('409')
    return { data: url.endsWith('/goal') ? all.confirmed : url.endsWith('/run') ? { state: 'idle', steps: STEPS } : url.endsWith('/run/check') ? { ready: true, saved: true, reasons: [], more: 0 } : url.endsWith('/flow') ? { sections: [] } : { state: 'none', answer: null } }
  })
  http.post.mockResolvedValue({ data: all.typed })
  http.put.mockResolvedValue({ data: {} })
})
afterEach(cleanup)

describe('what is typed in the goal', () => {
  it('stays when the page is left, says so once, and the browser asks before the tab closes', async () => {
    const page = show(<IntegratedGoalCard />)
    fireEvent.change(await hours(), { target: { value: '7' } })
    expect(reloadAsks()).toBe(true)
    expect(toast).not.toHaveBeenCalled()
    page.unmount()
    expect(toast.mock.calls.map(c => c[0])).toEqual([GOAL_KEPT])
    show(<IntegratedGoalCard />)
    expect((await hours()).value).toBe('7')
    fireEvent.click(screen.getByRole('button', { name: 'Undo changes' }))
    expect(reloadAsks()).toBe(false)
  })

  it('is not said to wait when nothing was typed or everything was saved', async () => {
    const page = show(<IntegratedGoalCard />)
    const input = await hours()
    page.unmount()
    expect(input.value).toBeTruthy()
    const again = show(<IntegratedGoalCard />)
    fireEvent.change(await hours(), { target: { value: '7' } })
    await waitFor(() => expect((screen.getByRole('button', { name: 'Save goal' }) as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(screen.getByRole('button', { name: 'Save goal' }))
    await waitFor(() => expect(useDesignGoalStore.getState().edits).toEqual({}))
    again.unmount()
    expect(toast).not.toHaveBeenCalled()
  })

  it('is not said to wait while its save is on the way', async () => {
    http.put.mockReturnValue(new Promise(() => {}))
    const page = show(<IntegratedGoalCard />)
    fireEvent.change(await hours(), { target: { value: '7' } })
    await waitFor(() => expect((screen.getByRole('button', { name: 'Save goal' }) as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(screen.getByRole('button', { name: 'Save goal' }))
    await screen.findByRole('button', { name: 'Saving…' })
    page.unmount()
    expect(toast).not.toHaveBeenCalled()
  })

  it('belongs to its project alone', async () => {
    show(<IntegratedGoalCard />)
    fireEvent.change(await hours(), { target: { value: '7' } })
    act(() => useUIStore.setState({ currentProject: 'Other' }))
    await waitFor(async () => expect((await hours()).value).not.toBe('7'))
    act(() => useUIStore.setState({ currentProject: 'My site' }))
    await waitFor(async () => expect((await hours()).value).toBe('7'))
  })
})

describe('a link to a target', () => {
  it.each(['guided', 'expert'] as const)('brings its part on screen and focuses it: %s', async uiMode => {
    useUIStore.setState({ uiMode })
    openDesignGoal(SHARED_SHORTFALL)
    expect(useUIStore.getState().solverBlockRequest).toBe(uiMode === 'expert' ? 'design_goal' : null)
    show(<IntegratedGoalCard />)
    const input = await hours()
    await waitFor(() => expect(document.activeElement).toBe(input))
    expect(useDesignGoalStore.getState().request).toBeNull()
  })

  it('without a target, or with one that the site does not have, ends on the goal in one sentence', async () => {
    for (const row of ['', 'lole/heat//any']) {
      openDesignGoal(row)
      show(<IntegratedGoalCard />)
      await waitFor(() => expect(document.activeElement?.id).toBe('integrated-goal-sentence'))
      cleanup()
    }
  })

  it('in a read-only project focuses the row, whose fields are locked', async () => {
    useUIStore.setState({ readOnly: true })
    openDesignGoal(SHARED_SHORTFALL)
    show(<IntegratedGoalCard />)
    await waitFor(() => expect(document.activeElement?.id).toBe(`integrated-goal-row-${SHARED_SHORTFALL}`))
  })

  it('is not kept for a later visit when the goal cannot be read', async () => {
    readable = false
    openDesignGoal(SHARED_SHORTFALL)
    show(<IntegratedGoalCard />)
    await waitFor(() => expect(useDesignGoalStore.getState().request).toBeNull())
  })
})

describe('a value of both goals', () => {
  const editor = (mode: 'guided' | 'expert', edits = {}, co2: number | null = 1200) => show(
    <ReliabilityGoalEditor mode={mode} goal={goal({ target_lole_h: [3, 'stored'] })} edits={edits} onChange={vi.fn()} co2Limit={co2} />)

  it.each([['guided', 'hub-goal'], ['expert', 'solver-goal']] as const)('is a line with a link in %s', async (mode, id) => {
    editor(mode)
    const line = await screen.findByTestId(`${id}-lole-shared`)
    expect(line.textContent).toContain(`3 h a year · Change it in “${DESIGN_GOAL_TITLE}” ›`)
    expect(screen.queryByTestId(`${id}-lole`)).toBeNull()
    expect(screen.queryByTestId(`${id}-co2`)).toBeNull()
    expect(screen.getByTestId(`${id}-ens`)).toBeTruthy()
    fireEvent.click(line.querySelector('button')!)
    expect(useDesignGoalStore.getState().request).toBe(SHARED_SHORTFALL)
    const co2 = screen.getByTestId(`${id}-co2-shared`)
    expect(co2.textContent).toMatch(/1.200 t.* a year/)
    fireEvent.click(co2.querySelector('button')!)
    expect(useDesignGoalStore.getState().request).toBe(SHARED_CO2)
    cleanup()
    editor(mode, {}, null)
    expect((await screen.findByTestId(`${id}-co2-shared`)).textContent).toContain('No limit ·')
  })

  it('says where an assumed value comes from, not to type one where there is no field', async () => {
    show(<ReliabilityGoalEditor mode="guided" goal={goal({ target_lole_h: [3, 'template'] })} edits={{}} onChange={vi.fn()} co2Limit={null} />)
    const line = await screen.findByTestId('hub-goal-lole-shared')
    expect(line.textContent).toContain('Assumed')
    expect(line.textContent).not.toContain('Type a value')
  })

  it('stays a field while the other goal cannot be read, and for a value handed over but not saved', async () => {
    editor('guided', { target_lole_h: '5' })
    await screen.findByTestId('hub-goal-co2-shared')
    expect((screen.getByTestId('hub-goal-lole') as HTMLInputElement).value).toBe('5')
    cleanup()
    editor('guided', { [CO2_LIMIT]: '700' })
    await screen.findByTestId('hub-goal-lole-shared')
    expect((screen.getByTestId('hub-goal-co2') as HTMLInputElement).value).toBe('700')
    cleanup()
    readable = false
    editor('guided')
    await waitFor(() => expect(http.get.mock.calls.filter(c => c[0].endsWith('/goal')).length).toBeGreaterThan(1))
    expect((screen.getByTestId('hub-goal-lole') as HTMLInputElement).value).toBe('3')
    expect(screen.getByTestId('hub-goal-co2')).toBeTruthy()
  })
})

describe('the cards', () => {
  it('say what they are for, and show nothing without a project', async () => {
    const goalCard = show(<IntegratedGoalCard />)
    expect(goalCard.container.textContent).toContain(DESIGN_GOAL_TITLE)
    expect(goalCard.container.textContent).toContain(DESIGN_GOAL_INTRO)
    const run = show(<IntegratedRunCard />)
    expect(run.container.textContent).toContain(RUN_WHEN)
    act(() => useUIStore.setState({ currentProject: null }))
    expect(goalCard.container.textContent).toBe('')
    expect(run.container.textContent).toBe('')
  })

  it('the run says that a goal is not saved, and waits for a solve', async () => {
    const { container } = show(<IntegratedRunCard />)
    const start = await screen.findByRole('button', { name: 'Run the integrated design' }) as HTMLButtonElement
    await waitFor(() => expect(start.disabled).toBe(false))
    expect(container.textContent).not.toContain(RUN_GOAL_UNSAVED)
    act(() => useDesignGoalStore.getState().setEdits('Other', () => ({ minimise: 'x' })))
    expect(container.textContent).not.toContain(RUN_GOAL_UNSAVED)
    act(() => useDesignGoalStore.getState().setEdits('My site', () => ({ minimise: 'x' })))
    expect(container.textContent).toContain(RUN_GOAL_UNSAVED)
    act(() => useSimulationStore.setState({ status: 'running' }))
    expect(start.disabled).toBe(true)
    expect(container.textContent).toContain(RUN_AFTER_SOLVE)
  })
})
