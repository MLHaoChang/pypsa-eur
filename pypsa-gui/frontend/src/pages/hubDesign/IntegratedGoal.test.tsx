// The goal page: the backend's own pages (`__fixtures__/integratedGoal.json`, kept in step by
// `backend/tests/test_integrated_design_goal_page.py`) are shown as they are, and what is stored is what it names.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import examples from './__fixtures__/integratedGoal.json'
import source from './IntegratedGoal.tsx?raw'
import type { GoalPage } from '../../api/integratedDesign'
import { useDesignGoalStore } from '../../store/designGoalStore'
import { useUIStore } from '../../store/uiStore'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }))
vi.mock('../../api/client', async original => ({ ...await original<object>(), default: http }))
const nav = vi.hoisted(() => ({
  withReturnFrom: vi.fn((jump: () => void, _label?: string) => jump()), openReliabilityGoalFrom: vi.fn(),
  openSectionInExpert: vi.fn(), openSectionInGuided: vi.fn(), openCfeTarget: vi.fn(), openFlowTargetInPlace: vi.fn(),
}))
vi.mock('../../layout/flowNavigation', () => nav)

import { GOAL_BACK, GOAL_CHECK_FAILED, GOAL_CHECKING, GOAL_OWN, GOAL_PROPOSED, GOAL_READ_FAILED, GOAL_SAVE_FAILED, IntegratedGoal, IntegratedGoalView } from './IntegratedGoal'

const all = examples as unknown as Record<string, GoalPage>
const TEMPLATES = Object.keys(all).filter(k => k.startsWith('eh_'))
const HOURS = 'lole/all_load//any'
const NAME = 'Expected shortfall, h a year'

/** What the server holds, in the shape of each read. */
let stored: GoalPage
let design: unknown
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } })
const ui = (qc = client()) => <QueryClientProvider client={qc}><IntegratedGoal /></QueryClientProvider>
const view = (name: string, mode: 'guided' | 'expert' = 'expert', disabled = false) => render(
  <QueryClientProvider client={client()}><IntegratedGoalView page={all[name]} mode={mode} disabled={disabled} /></QueryClientProvider>)
const save = () => screen.getByRole('button', { name: 'Save goal' }) as HTMLButtonElement
const status = () => document.getElementById('integrated-goal-why')!.textContent
const sentence = () => screen.getByTestId('integrated-goal-sentence').textContent

beforeEach(() => {
  vi.clearAllMocks()
  useDesignGoalStore.setState({ edits: {}, request: null })
  useUIStore.setState({ currentProject: 'My site', uiMode: 'expert', readOnly: false })
  stored = { ...all.confirmed, stored: true, changed: false, patch: null }
  design = { state: 'none', answer: null }
  http.get.mockImplementation(async (url: string) => ({
    data: url.endsWith('/goal') ? stored : url.endsWith('/flow') ? { sections: [] } : design,
  }))
  http.post.mockResolvedValue({ data: all.typed })
  http.put.mockResolvedValue({ data: {} })
})
afterEach(cleanup)

describe('IntegratedGoalView', () => {
  it.each(TEMPLATES)('Guided and Expert show the same sentence: %s', name => {
    view(name, 'guided')
    const guided = sentence()
    cleanup()
    view(name, 'expert')
    expect(guided).toBe(all[name].sentence)
    expect(sentence()).toBe(guided)
  })

  it.each(Object.keys(all))('prints every row the backend sends, and nothing odd: %s', name => {
    const { container } = view(name)
    const page = container.textContent ?? ''
    for (const g of all[name].groups) {
      const group = within(screen.getByRole('group', { name: g.title }))
      for (const r of g.rows) {
        const box = group.getByRole('checkbox', { name: r.name }) as HTMLInputElement
        expect(box.checked).toBe(r.on)
        const input = group.queryByRole('spinbutton', { name: `${r.name}, ${r.unit}` }) as HTMLInputElement | null
        expect(input?.value).toBe(r.on ? r.value : undefined)
        for (const x of [r.hint, r.within, r.on ? r.problem : r.off_note, r.on ? r.source?.text ?? '' : '']) {
          if (!r.source?.typed || x !== r.source.text) expect(page).toContain(x)
        }
      }
      if (g.make_up) expect((group.getByRole('spinbutton', { name: `${g.make_up.name}, days` }) as HTMLInputElement).value).toBe(g.make_up.value)
      expect(page).toContain(g.reference)
    }
    for (const x of [all[name].every_period, all[name].no_reliability, ...all[name].notes]) expect(page).toContain(x)
    for (const x of all[name].elsewhere) expect(page).toContain(x.name + x.value)
    expect(page).not.toMatch(/undefined|null|NaN|\[object/)
  })

  it('Guided shows one part at a time and goes on in order', () => {
    const { container } = view('every_row', 'guided')
    const part = () => [...container.querySelectorAll('[data-part]')].map(x => x.getAttribute('data-part'))
    const seen = [...part()]
    while (screen.queryByRole('button', { name: /^Next: / })) {
      fireEvent.click(screen.getByRole('button', { name: /^Next: / }))
      seen.push(...part())
    }
    expect(seen).toEqual(['minimise', 'reliability', 'sustainability', 'limits', 'missing'])
    expect(document.activeElement?.textContent).toBe('Which values are still assumed?')
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(part()).toEqual(['limits'])
    fireEvent.click(screen.getByRole('button', { name: /Cost$/ }))
    expect(part()).toEqual(['minimise'])
    expect(screen.getByRole('button', { name: /Cost$/ }).getAttribute('aria-current')).toBe('step')
    cleanup()
    const expert = view('every_row').container
    expect([...expert.querySelectorAll('[data-part]')].map(x => x.getAttribute('data-part')).sort()).toEqual([...seen].sort())
  })

  it('what no run can minimise yet cannot be chosen and says why', () => {
    view('every_row')
    const lifetime = screen.getByRole('radio', { name: /^Lifetime cost/ }) as HTMLInputElement
    expect(lifetime.disabled).toBe(true)
    expect(lifetime.closest('label')!.textContent).toContain('Not yet available')
    expect((screen.getByRole('radio', { name: /^Investment/ }) as HTMLInputElement).checked).toBe(true)
  })

  it('a locked page can be read and followed, not changed', () => {
    view('every_row', 'expert', true)
    for (const x of [...screen.getAllByRole('checkbox'), ...screen.getAllByRole('spinbutton'), ...screen.getAllByRole('radio')]) {
      expect((x as HTMLInputElement).disabled).toBe(true)
    }
    expect((screen.getByRole('button', { name: 'Confirm all proposed values' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Set in Connection & grid ›' }))
    expect(nav.withReturnFrom).toHaveBeenCalledWith(expect.any(Function), GOAL_BACK)
    expect(nav.openSectionInExpert).toHaveBeenLastCalledWith('connection')
    fireEvent.click(screen.getByRole('button', { name: 'Set in Scenarios & optimisation ›' }))
    expect(nav.openCfeTarget).toHaveBeenCalled()
    fireEvent.click(screen.getAllByRole('button', { name: 'Set in Solver settings ›' })[0])
    expect(nav.openSectionInExpert).toHaveBeenLastCalledWith('scenarios')
  })

  it('Guided says that a link leads to Expert', () => {
    view('every_row', 'guided')
    fireEvent.click(screen.getByRole('button', { name: /Sustainability$/ }))
    expect(screen.getAllByRole('button', { name: 'Set in Expert, Solver settings ›' }).length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: 'Set in Scenarios & optimisation ›' })).toBeTruthy()
  })

  it('names the site type only beside a value that it decides', () => {
    const said = /The site type “Weak or limited” decides the value marked “site type default”/
    view('every_row')
    expect(screen.getByText(said)).toBeTruthy()
    cleanup()
    // The hybrid plant's proposals come from the template.
    view('eh_ipp_hybrid')
    expect(screen.queryByText(said)).toBeNull()
  })

  it('marks the part with an error, also for a screen reader', () => {
    view('too_much', 'guided')
    expect(screen.getByRole('button', { name: /Reliability, has an error$/ })).toBeTruthy()
    expect(screen.getAllByRole('button', { name: /has an error/ })).toHaveLength(1)
  })

  it('knows no limit and no site type', () => {
    expect(source).not.toMatch(/lole|eens|h2|hydrogen|datacenter|data cent|microgrid|ammonia|concentrat|target_lole_h|co2_limit/i)
  })
})

describe('IntegratedGoal', () => {
  const type = async (value: string) => {
    fireEvent.change(await screen.findByRole('spinbutton', { name: NAME }), { target: { value } })
  }

  it('asks the backend about what was typed and stores exactly its change', async () => {
    render(ui())
    await screen.findByText('Nothing new to save.')
    expect(save().disabled).toBe(true)
    await type('5')
    // What was typed shows at once; it can be saved only after the backend has seen it.
    expect((screen.getByRole('spinbutton', { name: NAME }) as HTMLInputElement).value).toBe('5')
    expect(save().disabled).toBe(true)
    expect(status()).toBe(GOAL_CHECKING)
    await waitFor(() => expect(save().disabled).toBe(false))
    expect(http.post).toHaveBeenCalledTimes(1)
    expect(http.post.mock.calls[0].slice(0, 2)).toEqual([
      '/projects/My%20site/integrated-design/goal/check', { rows: { [HOURS]: { value: '5' } }, make_up: {} }])
    expect(sentence()).toBe(all.typed.sentence)
    expect(status()).toBe('Not saved yet.')
    stored = { ...all.typed, changed: false, patch: null }
    fireEvent.click(save())
    await screen.findByText('Saved.')
    expect(http.put).toHaveBeenCalledWith('/simulation/solver_config', all.typed.patch)
    expect(sentence()).toBe(all.typed.sentence)
    expect(save().disabled).toBe(true)
  })

  it('asks once for several keys, and never saves an answer about an earlier one', async () => {
    let answer: (x: { data: GoalPage }) => void = () => {}
    render(ui())
    await type('5')
    await waitFor(() => expect(save().disabled).toBe(false))
    http.post.mockImplementation(() => new Promise(ok => { answer = ok }))
    await type('50'); await type('501')
    expect(save().disabled).toBe(true)
    await waitFor(() => expect(http.post).toHaveBeenCalledTimes(2))
    expect(http.post.mock.calls[1][1].rows[HOURS]).toEqual({ value: '501' })
    expect(save().disabled).toBe(true)
    await act(async () => answer({ data: all.typed }))
    await waitFor(() => expect(save().disabled).toBe(false))
  })

  it('a wrong value says why it cannot be saved', async () => {
    http.post.mockResolvedValue({ data: all.too_much })
    render(ui())
    await type('5')
    await screen.findByText(`Cannot be saved: ${all.too_much.problem!.text}`)
    expect(save().disabled).toBe(true)
    expect(save().getAttribute('aria-describedby')).toBe('integrated-goal-why')
    // The reason is not kept while a corrected value is being checked.
    await type('99')
    expect(status()).toBe(GOAL_CHECKING)
  })

  it('the error leads to the part that has it', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    stored = { ...all.too_much }
    render(ui())
    fireEvent.click(await screen.findByRole('button', { name: `Cannot be saved: ${all.too_much.problem!.text}` }))
    expect(document.activeElement?.textContent).toBe('How reliable must the site be?')
    // The part is on screen already: the link still leads to its heading.
    fireEvent.click(screen.getByRole('button', { name: /^Cannot be saved/ }))
    expect(document.activeElement?.textContent).toBe('How reliable must the site be?')
  })

  it('a wrong field names its reason to a screen reader', () => {
    view('too_much')
    const bad = screen.getAllByRole('spinbutton').filter(x => x.getAttribute('aria-invalid'))
    expect(bad).toHaveLength(1)
    const why = all.too_much.groups.flatMap(g => g.rows).find(r => r.problem)!.problem
    expect(document.getElementById(bad[0].getAttribute('aria-describedby')!)!.textContent).toBe(why)
  })

  it('confirms every proposal at once', async () => {
    stored = all.every_row
    render(ui())
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm all proposed values' }))
    const open = all.every_row.groups.flatMap(g => g.rows).filter(r => r.can_confirm).map(r => r.id)
    expect(open.length).toBeGreaterThan(1)
    await waitFor(() => expect(http.post.mock.calls[0]?.[1]).toEqual({
      rows: Object.fromEntries(open.map(id => [id, { confirmed: true }])), make_up: { h2: { confirmed: true } } }))
    // The button goes away, the focus does not.
    expect(document.activeElement?.textContent).toBe('How reliable must the site be?')
  })

  it('confirms one value alone and keeps the focus in its row', async () => {
    http.post.mockResolvedValue({ data: all.every_row })
    stored = all.every_row
    render(ui())
    fireEvent.click(await screen.findByRole('button', { name: `Confirm: ${NAME.split(',')[0]}` }))
    expect(document.activeElement).toBe(screen.getByRole('checkbox', { name: NAME.split(',')[0] }))
    await waitFor(() => expect(http.post.mock.calls[0]?.[1]).toEqual({ rows: { [HOURS]: { confirmed: true } }, make_up: {} }))
    fireEvent.click(screen.getByRole('button', { name: /^Confirm: .*made up within/ }))
    await waitFor(() => expect(http.post.mock.lastCall![1].make_up).toEqual({ h2: { confirmed: true } }))
  })

  it('a goal nobody has saved counts as proposed', async () => {
    stored = all.eh_datacenter
    render(ui())
    await screen.findByText(GOAL_PROPOSED)
  })

  it('a goal of the user’s own values alone is not called proposed', async () => {
    stored = all.stricter
    render(ui())
    await screen.findByText(GOAL_OWN)
  })

  it('ticks, picks and changes the days, and undoes all of it', async () => {
    stored = { ...all.typed, changed: false, patch: null }
    render(ui())
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Energy not supplied' }))
    fireEvent.change(screen.getByRole('spinbutton', { name: /made up within, days$/ }), { target: { value: '9' } })
    await waitFor(() => expect(http.post).toHaveBeenCalled())
    expect(http.post.mock.lastCall![1]).toEqual({ rows: { 'eens/all_load//any': { on: true } }, make_up: { h2: { value: '9' } } })
    fireEvent.click(screen.getByRole('button', { name: 'Undo changes' }))
    expect((screen.getByRole('checkbox', { name: 'Energy not supplied' }) as HTMLInputElement).checked).toBe(false)
    expect((screen.getByRole('spinbutton', { name: /made up within, days$/ }) as HTMLInputElement).value).toBe('7')
    expect(screen.queryByRole('button', { name: 'Undo changes' })).toBeNull()
    expect(document.activeElement?.textContent).toBe('Your goal in one sentence')
    await act(async () => { await new Promise(r => setTimeout(r, 400)) })
    expect(http.post).toHaveBeenCalledTimes(1)
  })

  it('says that saving makes a result out of date, only where there is one', async () => {
    design = { state: 'current', answer: {} }
    render(ui())
    await type('5')
    await screen.findByText('Not saved yet. Saving makes the last result out of date.')
  })

  it('a failed check or save keeps what was typed and can be tried again', async () => {
    http.post.mockRejectedValueOnce(new Error('offline'))
    render(ui())
    await type('5')
    await screen.findByText(GOAL_CHECK_FAILED)
    expect(save().disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
    await waitFor(() => expect(save().disabled).toBe(false))
    http.put.mockRejectedValueOnce(new Error('offline'))
    fireEvent.click(save())
    await screen.findByText(GOAL_SAVE_FAILED)
    expect((screen.getByRole('spinbutton', { name: NAME }) as HTMLInputElement).value).toBe('5')
    expect(save().disabled).toBe(false)
  })

  it('a goal that cannot be read says so and is read again', async () => {
    http.get.mockRejectedValue(new Error('offline'))
    render(ui())
    await screen.findByText(GOAL_READ_FAILED)
    http.get.mockResolvedValue({ data: stored })
    fireEvent.click(screen.getByRole('button', { name: 'Read it again' }))
    await waitFor(() => expect(sentence()).toBe(stored.sentence))
  })

  it('says why the goal cannot be read for now', async () => {
    const refused = (status: number, detail: unknown) => http.get.mockRejectedValue({ response: { status, data: { detail } } })
    refused(409, { error_kind: 'network_busy', message: 'The model is being changed right now.' })
    render(ui())
    await screen.findByText('The model is being changed right now.')
    refused(500, 'a trace')
    fireEvent.click(screen.getByRole('button', { name: 'Read it again' }))
    await screen.findByText(GOAL_READ_FAILED)
  })

  it('says why a change cannot be checked for now', async () => {
    http.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: 'The project is not open.' } } })
    render(ui())
    await type('5')
    await screen.findByText(`The project is not open. ${GOAL_CHECK_FAILED}`)
  })

  it('a read-only project shows the goal and stores nothing', async () => {
    useUIStore.setState({ readOnly: true })
    render(ui())
    await screen.findByText('This project is read-only.')
    expect(save().disabled).toBe(true)
    expect((screen.getByRole('spinbutton', { name: NAME }) as HTMLInputElement).disabled).toBe(true)
  })

  it('what was typed in one project is not carried into another', async () => {
    render(ui())
    await type('5')
    act(() => useUIStore.setState({ currentProject: 'Other' }))
    expect((await screen.findByRole('spinbutton', { name: NAME }) as HTMLInputElement).value).toBe('3')
    await waitFor(() => expect(status()).toBe('Nothing new to save.'))
  })

  it('leads to the run', async () => {
    render(ui())
    fireEvent.click(await screen.findByRole('button', { name: 'Go to Readiness and run ›' }))
    expect(nav.openSectionInExpert).toHaveBeenLastCalledWith('readiness')
  })
})
