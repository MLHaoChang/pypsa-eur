// The Run of an integrated design: start, steps and stop on what the backend answers.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { DesignCheck, DesignRun } from '../../api/integratedDesign'
import { useUIStore } from '../../store/uiStore'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('../../api/client', async original => ({ ...await original<object>(), default: http }))
const saved = vi.hoisted(() => vi.fn(async () => true))
vi.mock('../../utils/projectActions', () => ({ saveProjectQuietly: saved }))

import { ASK_EVERY_MS } from '../../hooks/useIntegratedDesign'
import { IntegratedRun, RUN_IN_ITS_WAY, RUN_ITS_GOAL, RUN_NOT_SAVED, RUN_NOT_VALIDATED, RUN_ONE_AT_A_TIME, RUN_ONLY_IF, RUN_READ_FAILED, RUN_START_FAILED, RUN_STOP_FAILED, RUN_UNDER_WAY, RUN_WAITS } from './IntegratedRun'
import { CHECK_FAILED, CHECK_NOTHING, CHECK_NOT_SAVED, CHECK_OF_SAVED, CHECK_OPEN, CHECK_READING } from './IntegratedCheck'

const URL = '/projects/My%20site/integrated-design'
const IDLE: DesignRun = { state: 'idle', job_id: null, steps: ['baseline', 'upgrade', 'compliance'].map(id => ({ id, state: 'waiting' })) as DesignRun['steps'], sets_done: null, sets: null, reason: null, ended_in: null, ended_at: null, started_at: null }
const at = (n: number, more: Partial<DesignRun> = {}): DesignRun => ({
  ...IDLE, state: 'running', ...more,
  steps: IDLE.steps.map((s, i) => ({ ...s, state: i < n ? 'done' : i === n ? 'running' : 'waiting' })),
})

/** What the server holds. */
let run: DesignRun
let design: object
let check: DesignCheck
const refused = (status: number, message: string, error_kind = 'x') => ({ response: { status, data: { detail: { error_kind, message } } } })
const calls = (url: string) => http.get.mock.calls.filter(c => c[0] === url).length
const see = vi.fn(), change = vi.fn(), place = vi.fn()
const show = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><IntegratedRun changeGoal={change} seeResult={see} openPlace={place} /></QueryClientProvider>)
}
const start = () => screen.getByRole('button', { name: /^(Run the integrated design|Starting…)$/ }) as HTMLButtonElement
const ready = () => waitFor(() => expect(start().disabled).toBe(false))
const steps = () => within(screen.getByTestId('integrated-run-steps')).getAllByRole('listitem')

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ currentProject: 'My site', uiMode: 'guided', readOnly: false })
  run = IDLE
  check = { ready: true, saved: true, reasons: [], more: 0 }
  design = { state: 'none', text: 'Not run.', answer: null }
  http.get.mockImplementation(async (url: string) => ({
    data: url === `${URL}/run` ? run : url === `${URL}/run/check` ? check : url === `${URL}/goal` ? { sentence: 'Lowest investment with 3 h.', no_reliability: '' } : design,
  }))
  http.post.mockImplementation(async (url: string) => {
    run = url.endsWith('/abort') ? { ...IDLE, state: 'stopped', reason: 'The run was stopped.' } : { ...IDLE, state: 'queued' }
    return { data: url.endsWith('/abort') ? at(1) : run }
  })
})
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('IntegratedRun', () => {
  it('shows the goal, what a run does and what it cannot do', async () => {
    const { container } = show()
    await ready()
    await screen.findByText('Lowest investment with 3 h.', { exact: false })
    for (const x of ['Baseline', 'Upgrades', 'Grid checks', RUN_NOT_VALIDATED]) expect(container.textContent).toContain(x)
    expect(screen.queryByRole('button', { name: 'See the result ›' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Change the goal ›' }))
    expect(change).toHaveBeenCalledOnce()
  })

  it('saves the project, starts, and shows the steps of the run', async () => {
    show()
    await ready()
    fireEvent.click(start())
    await screen.findByText(RUN_WAITS)
    expect(saved).toHaveBeenCalledWith('My site')
    await waitFor(() => expect(document.activeElement?.textContent).toBe(RUN_WAITS))
    expect(http.post.mock.calls.map(c => c[0])).toEqual([`${URL}/run`])
    expect(saved.mock.invocationCallOrder[0]).toBeLessThan(http.post.mock.invocationCallOrder[0])
    expect(steps().map(x => x.textContent)).toEqual([
      expect.stringMatching(/Baseline.*Waiting$/), expect.stringMatching(/Upgrades.*Waiting$/), expect.stringMatching(/Grid checks.*Waiting$/)])
    expect(screen.queryByRole('button', { name: 'Run the integrated design' })).toBeNull()
  })

  it.each([
    [409, 'The project has changes that are not saved. Save it first.'],
    [422, 'This version of the app cannot run a design yet.'],
  ])('says why it did not start: %s', async (status, message) => {
    show()
    await ready()
    http.post.mockRejectedValueOnce(refused(status, message))
    fireEvent.click(start())
    expect((await screen.findByRole('alert')).textContent).toBe(message)
    expect(start().disabled).toBe(false)
    http.post.mockRejectedValueOnce(refused(500, 'a trace'))
    fireEvent.click(start())
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(RUN_START_FAILED))
  })

  it('says so when the save before the run failed, and the run needs it', async () => {
    show()
    await ready()
    const unsaved = refused(409, 'The project has changes that are not saved.', 'integrated_design_unsaved')
    http.post.mockRejectedValueOnce(unsaved)
    fireEvent.click(start())
    expect((await screen.findByRole('alert')).textContent).toBe('The project has changes that are not saved.')
    saved.mockResolvedValue(false)
    http.post.mockRejectedValueOnce(unsaved)
    fireEvent.click(start())
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(RUN_NOT_SAVED))
    http.post.mockRejectedValueOnce(refused(409, 'Busy.'))
    fireEvent.click(start())
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('Busy.'))
    saved.mockResolvedValue(true)
  })

  it('a run somebody else started is shown after the refusal', async () => {
    show()
    await ready()
    http.post.mockImplementationOnce(async () => { run = at(0); throw refused(409, 'A design is already running for this project.') })
    fireEvent.click(start())
    await screen.findByText('Step 1 of 3: baseline')
    // It fails: that reason is shown, not the old refusal.
    run = { ...IDLE, state: 'failed', reason: 'The project has no saved network.' }
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(run.reason), { timeout: 4000 })
  })

  it('says how long the run goes on, and where the last one ended', async () => {
    run = at(1, { started_at: new Date(Date.now() - 12.5 * 60_000).toISOString() })
    show()
    await screen.findByText('12 min so far')
    cleanup()
    run = at(0, { started_at: new Date().toISOString() })
    show()
    await screen.findByText('Less than a minute so far')
    cleanup()
    run = { ...IDLE, state: 'failed', reason: 'It broke.', ended_in: 'upgrade', ended_at: '2026-12-24T08:50:00+00:00' }
    show()
    expect((await screen.findByTestId('integrated-run-ended')).textContent).toMatch(/^It broke\. It ended in the step “Upgrades”, 24 Dec, \d\d:50\.$/)
    cleanup()
    run = { ...run, state: 'stopped' }
    show()
    expect((await screen.findByTestId('integrated-run-ended')).textContent).toBe('It broke.')
  })

  it('a run between two steps is not one that waits', async () => {
    run = { ...IDLE, state: 'running' }
    show()
    await screen.findByText(RUN_UNDER_WAY)
    expect(screen.queryByText(RUN_WAITS)).toBeNull()
  })

  it('says that a change of the goal counts for the next run only, once a run has read it', async () => {
    show()
    await ready()
    expect(screen.queryByText(RUN_ITS_GOAL)).toBeNull()
    cleanup()
    run = { ...IDLE, state: 'queued' }
    show()
    await screen.findByText(RUN_ONE_AT_A_TIME)
    expect(screen.queryByText(RUN_ITS_GOAL)).toBeNull()
    cleanup()
    run = at(0)
    show()
    await screen.findByText(RUN_ITS_GOAL)
    expect(screen.queryByText(RUN_ONE_AT_A_TIME)).toBeNull()
  })

  it.each([[70, 'All 70 combinations are'], [1, 'The one combination is']])('has no full bar while the step goes on: %s', async (sets, what) => {
    run = at(1, { sets_done: sets, sets })
    show()
    await screen.findByText(`${what} simulated once. What is still undecided is simulated again, more exactly.`)
    expect(screen.queryByRole('progressbar')).toBeNull()
  })

  it('follows the run, counts the sets, and reads the result again when it ends', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    run = at(1, { sets_done: 3, sets: 1200 })
    design = { state: 'current', text: '', answer: {} }
    show()
    await screen.findByText('Step 2 of 3: upgrades')
    const bar = screen.getByRole('progressbar', { name: 'Combinations of units simulated' })
    expect([bar.getAttribute('aria-valuenow'), bar.getAttribute('aria-valuemax')]).toEqual(['3', '1200'])
    screen.getByText('3 of 1,200 combinations of units simulated once')
    expect(steps()[1].getAttribute('aria-current')).toBe('step')
    screen.getByText('The earlier result stays until this run ends.', { exact: false })
    run = at(2)
    await vi.advanceTimersByTimeAsync(ASK_EVERY_MS + 50)
    await screen.findByText('Step 3 of 3: grid checks')
    expect(screen.queryByRole('progressbar')).toBeNull()
    const before = calls(URL)
    run = IDLE
    await vi.advanceTimersByTimeAsync(ASK_EVERY_MS + 50)
    await ready()
    await waitFor(() => expect(calls(URL)).toBe(before + 1))
    // Nothing goes on, so nobody asks.
    const asked = calls(`${URL}/run`)
    await vi.advanceTimersByTimeAsync(5 * ASK_EVERY_MS)
    expect(calls(`${URL}/run`)).toBe(asked)
    fireEvent.click(screen.getByRole('button', { name: 'See the result ›' }))
    expect(see).toHaveBeenCalledOnce()
  })

  it('stops only after a question, and the focus stays with it', async () => {
    run = at(1)
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Stop the run' }))
    // Enter by mistake must not end a long run.
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Keep running' }))
    fireEvent.click(screen.getByRole('button', { name: 'Keep running' }))
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Stop the run' }))
    expect(http.post).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Stop the run' }))
    fireEvent.click(screen.getByRole('button', { name: 'Stop the run' }))
    expect(document.activeElement?.textContent).toBe('Step 2 of 3: upgrades')
    await ready()
    expect(http.post.mock.calls.map(c => c[0])).toEqual([`${URL}/run/abort`])
    expect(screen.getByTestId('integrated-run-ended').textContent).toBe('The run was stopped.')
  })

  it('a run that waits is cancelled, not stopped', async () => {
    run = { ...IDLE, state: 'queued' }
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel the run' }))
    expect(screen.getByTestId('integrated-run-steps').textContent).toContain('has not begun yet')
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Keep waiting' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel the run' }))
    await waitFor(() => expect(http.post.mock.calls.map(c => c[0])).toEqual([`${URL}/run/abort`]))
  })

  it('a stop that worked says nothing of the next run', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    run = at(1, { job_id: 'a' })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Stop the run' }))
    // It is stopped, and somebody starts the next one, before the page asks again.
    http.post.mockImplementationOnce(async () => ({ data: run }))
    fireEvent.click(screen.getByRole('button', { name: 'Stop the run' }))
    await screen.findByRole('button', { name: 'Stopping…' })
    run = at(0, { job_id: 'b' })
    await act(() => vi.advanceTimersByTimeAsync(ASK_EVERY_MS))
    await screen.findByText('Step 1 of 3: baseline')
    expect((screen.getByRole('button', { name: 'Stop the run' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('says when a stop failed', async () => {
    run = at(1)
    show()
    http.post.mockRejectedValueOnce(new Error('offline'))
    fireEvent.click(await screen.findByRole('button', { name: 'Stop the run' }))
    fireEvent.click(screen.getByRole('button', { name: 'Stop the run' }))
    expect((await screen.findByRole('alert')).textContent).toBe(RUN_STOP_FAILED)
    expect((screen.getByRole('button', { name: 'Stop the run' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('a failed run says why beside a result that is out of date', async () => {
    run = { ...IDLE, state: 'failed', reason: 'The project has no saved network.' }
    design = { state: 'out_of_date', text: 'This result is out of date.', answer: {} }
    show()
    expect((await screen.findByTestId('integrated-run-ended')).textContent).toBe(run.reason)
    await screen.findByText('The last result is out of date.', { exact: false })
    expect(screen.queryByText(/this result/i)).toBeNull()
  })

  it('an unknown state starts nothing and is read again', async () => {
    const answers = http.get.getMockImplementation()!
    http.get.mockImplementation(async (url: string) => { if (url.endsWith('/run')) throw new Error('offline'); return answers(url) })
    show()
    await screen.findByText(RUN_READ_FAILED)
    expect(start().disabled).toBe(true)
    http.get.mockImplementation(answers)
    fireEvent.click(screen.getByRole('button', { name: 'Read it again' }))
    await ready()
    expect(screen.queryByText(RUN_READ_FAILED)).toBeNull()
  })

  it('a read-only project is watched, not run or stopped', async () => {
    useUIStore.setState({ readOnly: true })
    show()
    await screen.findByText('This project is read-only.')
    // Also when the run and the goal are read.
    await screen.findByText('Lowest investment with 3 h.', { exact: false })
    await act(async () => {})
    expect(start().disabled).toBe(true)
    cleanup()
    run = at(0)
    show()
    await screen.findByText('Step 1 of 3: baseline')
    expect(screen.queryByRole('button', { name: 'Stop the run' })).toBeNull()
  })

  it('says why the goal cannot be read for now, and that none is ticked', async () => {
    const answers = http.get.getMockImplementation()!
    http.get.mockImplementation(async (url: string) => { if (url.endsWith('/goal')) throw refused(409, 'A solve is running.'); return answers(url) })
    show()
    await screen.findByText('A solve is running.', { exact: false })
    cleanup()
    http.get.mockImplementation(async (url: string) => (url.endsWith('/goal') ? { data: { sentence: 'S.', no_reliability: 'No reliability goal is ticked.' } } : answers(url)))
    show()
    await screen.findByText('No reliability goal is ticked.')
  })
})

describe('what the run needs', () => {
  const reason = (input: string, blocks: boolean, where: DesignCheck['reasons'][0]['where'] = null) => ({ input, why: `${input} is missing.`, where, blocks })
  const list = () => within(screen.getByTestId('integrated-check'))

  it('names everything at once, each with the place that puts it right', async () => {
    check = { ready: false, saved: true, more: 2, reasons: [
      reason('Currency year', true, { id: 'finance', name: 'Commercial & parties' }), reason('Campus file', true),
      reason('Failure data', false, { id: 'assets', name: 'Assets & sizing' }),
    ] }
    show()
    await screen.findByText('The run cannot start. At least 2 things are in its way:')
    expect(screen.getByText(RUN_ONLY_IF)).toBeTruthy()
    expect(start().disabled).toBe(false)
    expect(list().getAllByRole('listitem').map(x => x.textContent)).toEqual([
      'Currency year: Currency year is missing. Commercial & parties ›', 'Campus file: Campus file is missing. ',
      'Failure data: Failure data is missing. Assets & sizing ›'])
    expect(list().getByText(CHECK_OPEN)).toBeTruthy()
    expect(list().getByText('And 2 more.')).toBeTruthy()
    fireEvent.click(list().getByRole('button', { name: 'Commercial & parties ›' }))
    expect(place).toHaveBeenCalledWith('finance')
  })

  it('tells what only leaves the answer open from what stops the run, and folds a long list', async () => {
    check = { ...check, reasons: Array.from({ length: 7 }, (_, i) => reason(`Data ${i}`, false)) }
    show()
    expect((await screen.findByText(CHECK_OPEN)).className).not.toContain('danger')
    expect(list().getAllByRole('listitem')).toHaveLength(5)
    fireEvent.click(list().getByRole('button', { name: 'Show all 7' }))
    expect(list().getAllByRole('listitem')).toHaveLength(7)
  })

  it('says that nothing is missing, or that it could not be checked', async () => {
    show()
    await screen.findByText(CHECK_NOTHING)
    cleanup()
    const get = http.get.getMockImplementation()!
    http.get.mockImplementation(async (url: string) => { if (url.endsWith('/check')) throw refused(500, 'a trace'); return get(url) })
    show()
    await screen.findByText(CHECK_FAILED)
    await ready()
    http.get.mockImplementation(get)
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
    await screen.findByText(CHECK_NOTHING)
  })

  it.each([null, true])('can be asked again while something is in the way, saved: %s', async saved => {
    check = { ready: false, saved, more: 0, reasons: [reason('The project', true)] }
    show()
    await screen.findByText('The run cannot start. One thing is in its way:')
    check = { ready: true, saved: true, more: 0, reasons: [] }
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
    await screen.findByText(CHECK_NOTHING)
    expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull()
  })

  it('asks again by itself while the app is busy with other checks', async () => {
    const get = http.get.getMockImplementation()!
    let busy = true
    http.get.mockImplementation(async (url: string) => {
      if (url.endsWith('/check') && busy) throw refused(409, 'Ask again.', 'integrated_design_busy')
      return get(url)
    })
    show()
    await screen.findByText(CHECK_READING)
    await waitFor(() => expect(calls(`${URL}/run/check`)).toBe(1))
    expect(screen.queryByText(CHECK_FAILED)).toBeNull()
    busy = false
    await screen.findByText(CHECK_NOTHING, undefined, { timeout: 6000 })
    expect(calls(`${URL}/run/check`)).toBe(2)
  }, 10_000)

  it('is of the saved project: it says so, saves, and checks again', async () => {
    check = { ...check, saved: false }
    show()
    await screen.findByText(CHECK_OF_SAVED)
    expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull()
    saved.mockResolvedValueOnce(false)
    fireEvent.click(screen.getByRole('button', { name: 'Save and check again' }))
    await screen.findByText(CHECK_NOT_SAVED)
    saved.mockImplementationOnce(async () => { check = { ...check, saved: true }; return true })
    fireEvent.click(await screen.findByRole('button', { name: 'Save and check again' }))
    await waitFor(() => expect(screen.queryByText(CHECK_OF_SAVED)).toBeNull())
    expect(http.post).not.toHaveBeenCalled()
  })

  it('a viewer reads it and cannot save', async () => {
    useUIStore.setState({ readOnly: true })
    check = { ...check, saved: false }
    show()
    await screen.findByText(CHECK_OF_SAVED)
    expect(screen.queryByRole('button', { name: 'Save and check again' })).toBeNull()
    cleanup()
    check = { ...check, ready: false, reasons: [reason('The project', true)] }
    show()
    await screen.findByRole('button', { name: 'Check again' })
  })

  it('a refused start checks again and points to the list', async () => {
    show()
    await ready()
    await screen.findByText(CHECK_NOTHING)
    http.post.mockImplementationOnce(async () => {
      check = { ready: false, saved: true, more: 0, reasons: [reason('Currency year', true)] }
      throw refused(422, 'Currency year is missing.', 'integrated_design_refused')
    })
    fireEvent.click(start())
    await screen.findByText('The run cannot start. One thing is in its way:')
    expect((await screen.findByRole('alert')).textContent).toBe(RUN_IN_ITS_WAY)
  })
})
