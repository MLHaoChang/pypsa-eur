// The integrated design's answer: the backend's own answers (`__fixtures__/integratedDesign.json`, kept in step by
// `backend/tests/test_integrated_design_page_examples.py`) are shown as they are, in every state.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import examples from './__fixtures__/integratedDesign.json'
import source from './IntegratedDesignTab.tsx?raw'
import api from '../../api/integratedDesign.ts?raw'
import type { IntegratedDesign } from '../../api/integratedDesign'
import { useUIStore } from '../../store/uiStore'

const get = vi.hoisted(() => vi.fn())
vi.mock('../../api/client', () => ({ default: { get } }))
const nav = vi.hoisted(() => ({
  withReturnFrom: vi.fn((jump: () => void, _label?: string) => jump()), openDesignGoal: vi.fn(),
  openSectionInExpert: vi.fn(), openSectionInGuided: vi.fn(),
}))
vi.mock('../../layout/flowNavigation', () => nav)

import IntegratedDesignTab, { DESIGN_EARLIER, DESIGN_READ_FAILED, IntegratedDesignLine, IntegratedDesignView, markTone } from './IntegratedDesignTab'

const all = examples as unknown as Record<string, IntegratedDesign>
const show = (name: string) => render(<IntegratedDesignView design={all[name]} />)
const answerHeading = () => within(screen.getByTestId('design-answer')).getByRole('heading', { level: 2 })
const withClient = (ui: ReactElement) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

beforeEach(() => { vi.clearAllMocks(); useUIStore.setState({ currentProject: 'My site', uiMode: 'guided' }) })
afterEach(cleanup)

describe('IntegratedDesignView', () => {
  it.each(Object.keys(all).filter(k => all[k].answer))('prints what the backend says and nothing twice: %s', name => {
    const { container } = show(name)
    const a = all[name].answer!
    expect(answerHeading().textContent).toBe(a.headline)
    expect(screen.getByTestId('design-goal').textContent).toContain(a.goal)
    expect([...container.querySelectorAll('[data-mark]')].map(x => x.textContent)).toEqual(a.marks.map(m => m.text))
    const page = container.textContent ?? ''
    for (const x of [...a.why.rows, ...a.switchgear.rows, ...a.beside.rows, ...a.missing.rows]) expect(page).toContain(x.text)
    for (const x of a.not_covered.rows) expect(page).toContain(x)
    for (const c of a.added.rows) for (const x of [c.first, c.last, ...c.rows]) if (x) expect(page).toContain(x.text + x.value)
    expect(page).not.toMatch(/undefined|null|NaN|\[object/)
  })

  it.each([
    ['none', 'not_run', 'Not run yet'], ['unreadable', 'read_failed', 'Read failed'],
    ['other_version', 'read_failed', 'Read failed'],
  ])('a design without an answer says why: %s', (name, state, pill) => {
    const { container } = show(name)
    expect(container.querySelector(`[data-state="${state}"]`)?.textContent).toContain(pill)
    expect(container.textContent).toContain(all[name].text)
    expect(screen.queryByTestId('design-answer')).toBeNull()
  })

  it('says what changed above a result that is out of date, and judges none of its marks by colour', () => {
    const { container } = show('out_of_date')
    const note = screen.getByTestId('design-changed')
    expect(note.textContent).toContain('Out of date')
    expect(note.textContent).toContain('IT load: 55 MW, now 60 MW')
    expect(note.compareDocumentPosition(screen.getByTestId('design-answer')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    for (const m of container.querySelectorAll('[data-mark]')) expect(m.className).toContain(markTone('no_goal', true))
    expect(answerHeading().className).toContain('text-muted')
    cleanup()
    show('app_updated')
    expect(screen.getByTestId('design-changed').textContent).toContain(`Changed: ${all.app_updated.because[0]}`)
    cleanup()
    // Not known to be current is not the same as out of date.
    show('unknown')
    expect(screen.getByTestId('design-changed').textContent).toBe(all.unknown.text)
  })

  it('says where the other periods of a goal are', () => {
    show('two_goals_staged')
    const goals = screen.getByTestId('design-goals').textContent
    expect(goals).toContain('Worst period')
    const title = all.two_goals_staged.answer!.tables.before ? 'Before and after' : 'Figures and cost'
    expect(goals).toContain(`All periods are under “${title}”.`)
    cleanup()
    show('long_name')
    expect(screen.getByTestId('design-goals').textContent).not.toMatch(/period/)
  })

  it('judges no goal by colour and stresses no line when the result is out of date', () => {
    const two = all.two_goals_staged.answer!
    const answer = {
      ...two, text: 'A sentence under the headline.', switchgear: all.switchgear_decides.answer!.switchgear,
      goals: { ...two.goals, rows: two.goals.rows.map((r, i) => ({ ...r, state: i % 2 ? 'reached' as const : 'not_reached' as const })) },
    }
    const look = (state: 'current' | 'out_of_date') => {
      cleanup()
      render(<IntegratedDesignView design={{ ...all.two_goals_staged, state, answer }} />)
      const box = screen.getByTestId('design-answer')
      return {
        box, table: within(screen.getByTestId('design-goals')).getByRole('table').className,
        lines: ['design-why', 'design-switchgear'].map(id => screen.getByTestId(id).className),
        text: screen.getByText(answer.text).className,
      }
    }
    const now = look('current')
    expect(now.box.querySelector('table .text-success')).toBeTruthy()
    expect(now.box.querySelector('table .text-danger')).toBeTruthy()
    for (const x of [now.table, now.text, ...now.lines]) expect(x).toMatch(/text-text/)
    const old = look('out_of_date')
    expect(old.box.querySelector('table .text-success, table .text-danger, table .text-warn')).toBeNull()
    for (const x of [old.table, old.text, ...old.lines]) {
      expect(x).toContain('text-muted')
      expect(x).not.toMatch(/text-text/)
    }
  })

  it('colours a mark by its id, and only for a result that is current', () => {
    const plain = markTone('no_goal', true)
    expect(markTone('reached', true)).toContain('success')
    expect(markTone('validated', true)).toContain('success')
    expect(markTone('not_reached', true)).toContain('danger')
    expect(markTone('check_fails', true)).toContain('danger')
    expect(markTone('not_validated', true)).toContain('warn')
    expect(markTone('not_decided', true)).toBe(plain)
    for (const id of ['reached', 'validated', 'not_reached', 'check_fails', 'not_validated'] as const) expect(markTone(id, false)).toBe(plain)
    // A mark that a later version adds is shown without a judgement.
    expect(markTone('new' as never, true)).toBe(plain)
    const { container } = show('check_fails')
    expect(container.querySelector('[data-mark="check_fails"]')?.className).toBe(`rounded-full px-2 py-0.5 text-[11px] font-semibold ${markTone('check_fails', true)}`)
  })

  it('has a row for each goal and period of several, and one line for a single goal', () => {
    show('two_goals_staged')
    const rows = within(screen.getByTestId('design-goals')).getAllByRole('row')
    const goals = all.two_goals_staged.answer!.goals.rows
    expect(rows).toHaveLength(goals.length + 1)
    goals.forEach((g, i) => {
      for (const x of [g.name, g.period, g.limit, g.after, g.word]) expect(rows[i + 1].textContent).toContain(x)
    })
    cleanup()
    show('reached')
    expect(screen.queryByTestId('design-goals')).toBeNull()
    cleanup()
    const design = structuredClone(all.two_goals_staged)
    design.answer!.goals.rows.forEach(g => { g.period = null; g.after = null; g.before = null; g.range = null })
    render(<IntegratedDesignView design={design} />)
    const table = screen.getByTestId('design-goals')
    expect(within(table).queryByText('Period')).toBeNull()
    expect(within(table).getAllByText('not judged')).toHaveLength(2 * goals.length)
  })

  it('names the upgrades under the headline, and none where there are none', () => {
    show('reached')
    expect(screen.getByTestId('design-upgrades').textContent).toBe(all.reached.answer!.upgrades)
    expect(all.reached.answer!.upgrades).toMatch(/^Upgrades: .+\.$/)
    cleanup()
    show('no_upgrade')
    expect(screen.queryByTestId('design-upgrades')).toBeNull()
  })

  it.each([['reached', 'Goal: ', 'Change the goal ›'], ['out_of_date', 'Goal of this run: ', 'Change the goal ›'],
    ['unknown', 'Goal of this run: ', 'Change the goal ›'], ['no_goal', 'Goal: ', 'Set a goal ›']])(
    'says whose goal it is and what to do about it: %s', (name, start, button) => {
      show(name)
      expect(screen.getByTestId('design-goal').textContent).toBe(`${start}${all[name].answer!.goal}${button}`)
    })

  it('stresses the switchgear line only where it decides the answer', () => {
    show('switchgear_decides')
    expect(screen.getByTestId('design-switchgear').className).toContain('text-text')
    cleanup()
    const design = structuredClone(all.switchgear_decides)
    design.answer!.switchgear.rows[0].decides = false
    render(<IntegratedDesignView design={design} />)
    expect(screen.getByTestId('design-switchgear').className).toContain('text-muted')
  })

  it('counts every assumed input, also those that were not sent', () => {
    show('many_inputs')
    const box = screen.getByTestId('design-assumed')
    const { kinds, rows } = all.many_inputs.answer!.assumed
    const total = kinds.reduce((n, k) => n + k.count, 0)
    const left = () => [...box.querySelectorAll('dd')].map(x => Number(/and ([\d,]+) more/.exec(x.textContent!)?.[1] ?? 0)).reduce((a, b) => a + b, 0)
    const named = kinds.reduce((n, k) => n + Math.min(5, rows.filter(r => r.kind === k.kind).length), 0)
    expect(named + left()).toBe(total)
    fireEvent.click(within(box).getByRole('button', { name: 'Show values and sources' }))
    // Opened: a line of its own for each input that was sent, and once how many there are.
    const lines = [...box.querySelectorAll('dd')].map(x => [...x.children].map(c => c.textContent))
    expect(lines).toEqual(rows.map(r => [r.name, r.value, r.source]))
    expect(box.textContent).toContain(`The first ${rows.length} of ${total} assumed inputs are listed.`)
    fireEvent.click(within(box).getByRole('button', { name: 'Show fewer' }))
    expect(box.textContent).not.toContain('are listed.')
  })

  it('says how many lines were left out of a list', () => {
    const design = structuredClone(all.reached)
    design.answer!.missing.more = 1200
    render(<IntegratedDesignView design={design} />)
    expect(screen.getByTestId('design-missing').textContent).toContain(`Showing the first ${design.answer!.missing.rows.length} of ${(1200 + design.answer!.missing.rows.length).toLocaleString('en-US')} reasons.`)
  })

  it('opens the place a line names, and Back returns to this result', () => {
    const design = structuredClone(all.reached)
    design.answer!.missing.rows = [{ text: 'Fix it.', places: [
      { id: 'assets', name: 'Assets & sizing' }, { id: 'solver', name: 'Solver settings' }, { id: 'goal', name: 'Goal of the integrated design' }] }]
    render(<IntegratedDesignView design={design} />)
    const press = (name: string) => fireEvent.click(within(screen.getByTestId('design-missing')).getByRole('button', { name }))
    press('Assets & sizing ›')
    expect(nav.openSectionInGuided).toHaveBeenLastCalledWith('assets')
    expect(nav.withReturnFrom).toHaveBeenLastCalledWith(expect.any(Function), 'Integrated design')
    useUIStore.setState({ uiMode: 'expert' })
    press('Solver settings ›')
    expect(nav.openSectionInExpert).toHaveBeenLastCalledWith('scenarios')
    press('Goal of the integrated design ›')
    fireEvent.click(screen.getByRole('button', { name: 'Change the goal ›' }))
    expect(nav.openDesignGoal.mock.calls).toEqual([['', 'Integrated design'], ['', 'Integrated design']])
  })

  it('names no type of site', () => {
    expect((source + api).toLowerCase()).not.toMatch(/data ?cent|microgrid|hydrogen|ammonia|concentrator|hybrid|eh_/)
  })
})

describe('IntegratedDesignTab', () => {
  it('says when it is not known whether a run goes on', async () => {
    get.mockImplementation(async (url: string) => { if (url.endsWith('/run')) throw new Error('offline'); return { data: all.reached } })
    withClient(<IntegratedDesignTab />)
    expect((await screen.findByRole('alert')).textContent).toContain('It is not known whether a design is running.')
  })

  it.each(['reached', 'none'])('shows the steps of a run that goes on, above the earlier result: %s', async name => {
    const steps = ['baseline', 'upgrade', 'compliance'].map(id => ({ id, state: 'waiting' }))
    get.mockImplementation(async (url: string) => ({
      data: url.endsWith('/run') ? { state: 'queued', steps, sets_done: null, sets: null, reason: null } : all[name],
    }))
    const { container } = withClient(<IntegratedDesignTab />)
    await screen.findByTestId('integrated-run-steps')
    if (name === 'reached') {
      await screen.findByText(DESIGN_EARLIER)
      expect(screen.getByTestId('design-answer')).toBeTruthy()
    } else {
      expect(screen.queryByText(DESIGN_EARLIER)).toBeNull()
      expect(container.querySelector('[data-state="not_run"]')).toBeNull()
    }
  })

  it('without a run the result is not called an earlier one, and is read once', async () => {
    const steps = ['baseline', 'upgrade', 'compliance'].map(id => ({ id, state: 'waiting' }))
    get.mockImplementation(async (url: string) => ({
      data: url.endsWith('/run') ? { state: 'stopped', steps, sets_done: null, sets: null, reason: 'It was stopped.' } : all.reached,
    }))
    withClient(<IntegratedDesignTab />)
    await screen.findByTestId('design-answer')
    await screen.findByTestId('integrated-run-ended')
    expect(screen.queryByText(DESIGN_EARLIER)).toBeNull()
    expect(get.mock.calls.filter(c => c[0] === '/projects/My%20site/integrated-design')).toHaveLength(1)
  })

  it('reads the design of the open project', async () => {
    get.mockResolvedValue({ data: all.reached })
    withClient(<IntegratedDesignTab />)
    expect(screen.getByText('Reading the integrated design…')).toBeTruthy()
    await screen.findByTestId('design-answer')
    expect(get).toHaveBeenCalledWith('/projects/My%20site/integrated-design', expect.anything())
  })

  it('says that the read failed, never that nothing was run', async () => {
    get.mockRejectedValue(new Error('500'))
    const { container } = withClient(<IntegratedDesignTab />)
    await screen.findByText(DESIGN_READ_FAILED)
    expect(container.textContent).not.toContain('Not run yet')
  })

  it('names a refused read as one, and drops an answer that can no longer be checked', async () => {
    get.mockResolvedValue({ data: all.reached })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { container } = render(<QueryClientProvider client={client}><IntegratedDesignTab /><IntegratedDesignLine open={() => {}} /></QueryClientProvider>)
    await screen.findByTestId('design-summary-line')
    get.mockRejectedValue({ response: { status: 409 } })
    // What every edit and run refreshes.
    await client.invalidateQueries({ queryKey: ['results', 'My site'] })
    await waitFor(() => expect(container.querySelector('[data-state="unavailable"]')).toBeTruthy())
    expect(screen.queryByTestId('design-answer')).toBeNull()
    expect(screen.queryByTestId('design-summary-line')).toBeNull()
  })

  it.each(['guided', 'expert'] as const)('reads again after any edit, by the edit counter of the project: %s', async uiMode => {
    useUIStore.setState({ uiMode })
    let revision = 1
    let design = all.reached
    get.mockImplementation(async (url: string) => ({ data: url.includes('undo') ? { depth: 0, unsaved: false, network_revision: revision } : design }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5000 } } })
    const ui = <QueryClientProvider client={client}><IntegratedDesignTab /></QueryClientProvider>
    const { unmount } = render(ui)
    await screen.findByTestId('design-answer')
    await waitFor(() => expect(client.getQueryData(['undoInfo', 'My site'])).toBeTruthy())
    expect(screen.queryByTestId('design-changed')).toBeNull()
    revision = 2; design = all.out_of_date
    await client.invalidateQueries({ queryKey: ['undoInfo', 'My site'] })
    await screen.findByTestId('design-changed')
    // An edit made while the page was closed is seen when it opens again, however soon.
    unmount()
    design = all.app_updated
    render(ui)
    await waitFor(() => expect(screen.getByTestId('design-changed').textContent).toContain(all.app_updated.because[0]))
  })

  it('asks for nothing without a project', () => {
    useUIStore.setState({ currentProject: null })
    withClient(<IntegratedDesignTab />)
    expect(get).not.toHaveBeenCalled()
  })
})

describe('IntegratedDesignLine', () => {
  it.each([['reached', ''], ['out_of_date', 'Out of date · '], ['unknown', 'Not known to be current · ']])(
    'is one line of marks with a link: %s', async (name, age) => {
      get.mockResolvedValue({ data: all[name] })
      const open = vi.fn()
      withClient(<IntegratedDesignLine open={open} />)
      const line = await screen.findByTestId('design-summary-line')
      expect(line.textContent).toBe(`Integrated design: ${age}${all[name].answer!.marks.map(m => m.text).join(' · ')} ›`)
      fireEvent.click(line)
      expect(open).toHaveBeenCalledOnce()
    })

  it('is absent without a result', async () => {
    get.mockResolvedValue({ data: all.none })
    const { container } = withClient(<IntegratedDesignLine open={() => {}} />)
    await waitFor(() => expect(get).toHaveBeenCalled())
    expect(container.textContent).toBe('')
  })
})
