import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import StudyChainStepper, { assumedCounts, outOfDateLines, nextStage, becauseWords, failedWords, FAILED_REASON_WORDS, STAGE_VIEW } from './StudyChainStepper'
import { UNTRACKED_SENTENCE } from './stageChain'
import * as nav from '../../layout/flowNavigation'
import { studyChainApi, studyStagesApi, type AssumptionRow, type StageRow, type StageStatus, type StudyChainStages } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'
import { STAGE_LINE_WORDS } from './stageCardWords'
import { campusApi } from '../../api/campusElectrical'
import { simulationApi, resultsApi } from '../../api/simulation'

vi.mock('../../layout/flowNavigation', () => ({
  showResultsTab: vi.fn(), openStudyBasis: vi.fn(), openSectionInGuided: vi.fn(), openStageInputs: vi.fn(), openPowerQuality: vi.fn(),
  STAGE_INPUT_HOME: { inputs: { section: 'project', label: 'Project inputs' }, time_base: { section: 'scenarios', label: 'Time base' } },
}))

const ORDER: [string, string][] = [
  ['inputs', 'Inputs and assumptions'], ['load', 'Load and load-side BESS'], ['time_base', 'Time base'],
  ['ram', 'Reliability (RAM)'], ['planning', 'Capacity planning'], ['dispatch', 'Resilient dispatch'],
  ['dynamics', 'Dynamics'], ['report', 'Report'],
]
function chain(status: Partial<Record<string, StageStatus>>, because: Record<string, string[]> = {}): StudyChainStages {
  const stages: StageRow[] = ORDER.map(([stage, label]) => ({
    stage, label, status: status[stage] ?? 'not_run', stale_because: because[stage] ?? [], problem: null,
  }))
  return { started: true, readable: true, stages }
}
function mount(data: StudyChainStages, mode: 'guided' | 'expert' = 'guided', holdsResult = true, controlHeld = holdsResult, gfmHeld = controlHeld, assumptions: AssumptionRow[] = [], control: object = { state: 'not_run' }) {
  useUIStore.setState({ currentProject: 'p', uiMode: mode } as never)
  // What the tabs read: the project's solve and its reliability study.
  vi.spyOn(simulationApi, 'getStatus').mockResolvedValue({ running: false, condition: holdsResult ? 'ok' : null } as never)
  vi.spyOn(campusApi, 'islandReport').mockResolvedValue((controlHeld ? { caveat: '', missing: [], tables: [
    { id: 'costs', group: 'study', columns: ['scenario', 'cost of island capability'], rows: [['base', 0], ['n-1', 5]] }] } : { caveat: '', missing: [], tables: [] }) as never)
  vi.spyOn(campusApi, 'controlStrategy').mockResolvedValue(control as never)
  vi.spyOn(campusApi, 'gfmSettings').mockResolvedValue((gfmHeld ? { state: 'ready', recommendation: { status: 'recommended' } } : { state: 'ready', recommendation: null }) as never)
  vi.spyOn(resultsApi, 'getEhStudy').mockResolvedValue((holdsResult ? { status: 'done' } : { status: 'none' }) as never)
  vi.spyOn(studyStagesApi, 'get').mockResolvedValue(data)
  vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(assumptions)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><StudyChainStepper /></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

describe('StudyChainStepper', () => {
  it('lists the eight stages in the record order with their words', async () => {
    mount(chain({ inputs: 'done', ram: 'out_of_date' }, { ram: ['ledger:x', 'upstream:inputs:changed'] }))
    await screen.findByTestId('study-chain-stepper')
    const items = screen.getAllByRole('listitem').map(li => li.getAttribute('data-testid'))
    expect(items).toEqual(ORDER.map(([s]) => `stage-${s}`))
    expect(screen.getByTestId('stage-load').textContent).toContain('Not run yet')
    expect(screen.getByTestId('stage-ram').textContent).toContain('Out of date')
    const lines = [...screen.getByTestId('stage-ram-why').querySelectorAll('span')].map(l => l.textContent)
    expect(lines).toEqual(['An assumption it read has changed.', 'Inputs and assumptions ran again.'])
  })

  it('words every cause as a full sentence, and says nothing the pill already says', () => {
    const row = (because: string[]) => ({ stage: 'ram', label: 'R', status: 'out_of_date', stale_because: because, problem: null }) as never
    const label = (s: string) => s
    expect(outOfDateLines(row([]), label)).toEqual([])
    expect(outOfDateLines(row(['network']), label)).toEqual(['The network changed since it ran.'])
    expect(outOfDateLines(row(['ledger:x']), label)).toEqual(['An assumption it read has changed.'])
    const added = (...names: string[]) => outOfDateLines(row(names.map(n => `ledger_new:${n}`)), label)
    expect(added('PUE')).toEqual(['The assumption “PUE” was added after it ran.'])
    expect(added('A', 'B')).toEqual(['These assumptions were added after it ran: “A” and “B”.'])
    expect(added('A', 'B', 'C', 'D', 'E')).toEqual(['These assumptions were added after it ran: “A”, “B”, “C” and 2 more.'])
    expect(outOfDateLines(row(['basis:y']), label)).toEqual(['A study-basis criterion it judged has changed.'])
    expect(outOfDateLines(row(['connection_schedule']), label)).toEqual([
      'An app update corrected the availability, which left out the connection schedule. Run the RAM stage again.'])
    expect(outOfDateLines(row(['other']), label)).toEqual(['An input it read has changed.'])
    expect(outOfDateLines(row(['upstream:load:changed']), label)).toEqual(['Load ran again.'])
    expect(outOfDateLines(row(['upstream:load:out_of_date']), label)).toEqual(['Waiting on: load.'])
  })

  const notHere = (line: string | null = null) => ({ state: 'Not tracked yet', marking: { where: 'not_yet', line } })
  const first = () => {
    const data = chain({ inputs: 'done' })
    data.stages.slice(1).forEach(s => Object.assign(s, notHere()))
    return data
  }

  it('keeps the steps the app does not track behind one line, and says once why they stay open', async () => {
    const data = first()
    data.stages[0].covers = 'Covers the assumption rows.'
    data.stages[3].marking = { where: 'elsewhere', line: 'Only in the copies.' }
    mount(data)
    const more = await screen.findByTestId('study-chain-more') as HTMLDetailsElement
    expect(more.open).toBe(false)
    expect(more.querySelector('summary')?.textContent).toBe('7 more steps, not tracked yet')
    expect(within(more).getAllByRole('listitem', { hidden: true })).toHaveLength(7)
    expect(more.contains(screen.getByTestId('stage-inputs'))).toBe(false)
    expect(screen.getByTestId('stage-inputs-why').textContent).toBe('Covers the assumption rows.')
    expect(within(more).getByTestId('stage-load').textContent).toContain('Not tracked yet')
    expect(more.textContent).not.toContain('Not run')
    expect(screen.queryByTestId('stage-load-why')).toBeNull()
    expect(screen.getByTestId('stage-ram-why').textContent).toBe('Only in the copies.')
    expect(screen.getAllByText(UNTRACKED_SENTENCE)).toHaveLength(1)
    expect(screen.queryByText('Next')).toBeNull()
  })

  it('opens the list again once a second step is tracked, and keeps the reason', async () => {
    const data = first()
    data.stages[3] = { ...data.stages[3], state: null, marking: { where: 'here', line: null } }
    mount(data)
    await screen.findByTestId('study-chain-stepper')
    expect(screen.queryByTestId('study-chain-more')).toBeNull()
    expect(screen.getAllByText(UNTRACKED_SENTENCE)).toHaveLength(1)
    expect(screen.getByTestId('stage-ram').textContent).toContain('Not run yet')
  })

  it('says that a step does not apply, never Done or Next, and keeps the untracked steps folded', async () => {
    const data = first()
    data.stages[1] = { ...data.stages[1], status: 'not_applicable', state: 'Does not apply', marking: null,
      covers: 'The project has no data-centre load.' }
    mount(data)
    const load = await screen.findByTestId('stage-load')
    expect(load.textContent).toContain('Does not apply')
    expect(load.textContent).not.toMatch(/Done|Next|Not tracked/)
    expect(screen.getByTestId('stage-load-why').textContent).toBe('The project has no data-centre load.')
    expect(screen.queryByTestId('stage-load-pq')).toBeNull()
    const more = screen.getByTestId('study-chain-more')
    expect(more.contains(load)).toBe(false)
    expect(more.querySelector('summary')?.textContent).toBe('6 more steps, not tracked yet')
    expect(nextStage(data.stages)).toBeNull()
  })

  it('says that it cannot tell whether a step applies', async () => {
    const data = first()
    data.stages[1] = { ...data.stages[1], covers: "The app can't tell whether this project has a data-centre load, so this step stays open. If it has none, there is nothing to do here." }
    mount(data)
    expect((await screen.findByTestId('stage-load-why')).textContent)
      .toBe("The app can't tell whether this project has a data-centre load, so this step stays open. If it has none, there is nothing to do here.")
    expect(screen.getByTestId('stage-load').textContent).toContain('Not tracked yet')
  })

  it('sends an out-of-date inputs step to the optimisation, not to the inputs', async () => {
    const run = vi.fn()
    const data = first()
    data.stages[0] = { ...data.stages[0], status: 'out_of_date', state: null,
      stale_because: ['ledger_new:PUE'], marking: { where: 'here', by: ['optimisation'], line: null },
      next_run: { runs: ['optimisation'], text: 'Run the optimisation again.' } }
    mount(data)
    useUIStore.setState({ requestDispatchSolve: run } as never)
    expect((await screen.findByTestId('stage-inputs-why')).textContent)
      .toBe('The assumption “PUE” was added after it ran. Run the optimisation again.')
    const again = screen.getByTestId('stage-inputs-run-again')
    expect(again.textContent).toBe('Next: Run the optimisation again ›')
    expect(screen.getByTestId('stage-inputs-inputs').textContent).toBe('Project inputs ›')
    fireEvent.click(again)
    expect(run).toHaveBeenCalledTimes(1)
    cleanup()
    // A "Three futures" copy marks its own records: its optimisation would not help.
    data.stages[0].marking = { where: 'here', by: ['scenario_copy'], line: null }
    data.stages[0].next_run = null
    mount(data)
    expect((await screen.findByTestId('stage-inputs-why')).textContent).toBe('The assumption “PUE” was added after it ran.')
    expect(screen.queryByTestId('stage-inputs-run-again')).toBeNull()
  })

  const ram = (over: Partial<StageRow>, mode: 'guided' | 'expert' = 'guided') => {
    const data = first()
    data.stages[3] = { ...data.stages[3], state: null, marking: { where: 'here', by: ['reliability_study'], line: null },
      next_run: { runs: ['reliability_study'], text: null }, ...over }
    mount(data, mode)
  }

  it('sends a site without its reliability study to it, as the next step', async () => {
    ram({})
    const go = await screen.findByTestId('stage-ram-study')
    expect(go.textContent).toBe('Next: Reliability study ›')
    expect(within(screen.getByTestId('stage-ram')).queryByTestId('stage-ram-next')).toBeNull()
    fireEvent.click(go)
    expect(nav.showResultsTab).toHaveBeenCalledWith('adequacy', { from: 'Results' })
  })

  const load = (over: Partial<StageRow>, mode: 'guided' | 'expert' = 'guided', solved = true) => {
    const data = first()
    data.stages[1] = { ...data.stages[1], state: null, marking: { where: 'here', by: ['load_profile'], line: null },
      next_run: { runs: ['load_profile'], text: null }, ...over }
    data.stages[0] = { ...data.stages[0], status: 'done', next_run: null }
    mount(data, mode, solved)
  }

  it('sends a site without its load profile to it, as the next step', async () => {
    load({})
    const go = await screen.findByTestId('stage-load-profile')
    expect(go.textContent).toBe('Next: Load profile ›')
    fireEvent.click(go)
    expect(nav.openPowerQuality).toHaveBeenCalled()
  })

  it('opens the profile from a done load step, also without a solve, and says when the battery is too small', async () => {
    const verdict = { state: 'missed' as const, line: 'The battery “b” is too small' }
    load({ status: 'done', marking: null, next_run: null, state: 'Done, goal missed', covers: `${verdict.line}.`, record: {}, verdict }, 'guided', false)
    expect((await screen.findByText('Done, goal missed')).className).toContain('text-warn')
    expect(screen.getByTestId('stage-load-profile').textContent).toBe('Load profile ›')
    expect(screen.queryByTestId('stage-load-link')).toBeNull()
    expect(screen.queryByTestId('stage-load-no-result')).toBeNull()
    expect(screen.getByTestId('stage-load-why').textContent).toBe('The battery “b” is too small.')
  })

  it('says why the load step is out of date', () => {
    expect(becauseWords('load_run', s => s)).toBe('the load, its settings, the ramp limit or the battery has changed')
    expect(becauseWords('load_run_gone', s => s)).toBe('the load profile is not in this copy of the project')
  })

  it('says beside "Done" when the study missed the goal or did not decide it', async () => {
    const verdict = { state: 'missed' as const, line: 'Not certified: about 9.0 h/yr' }
    ram({ status: 'done', marking: null, next_run: null, state: 'Done, goal missed', covers: `${verdict.line}. The firm floor fits.`,
      record: { ran_at: '2026-01-01T00:00:00', verdict } })
    const pill = await screen.findByText('Done, goal missed')
    expect(pill.className).toContain('text-warn')
    expect(screen.getByTestId('stage-ram-why').textContent).toBe('Not certified: about 9.0 h/yr. The firm floor fits.')
    expect(screen.queryByTestId('stage-ram-study')).toBeNull()
    cleanup()
    ram({ status: 'done', marking: null, next_run: null, record: { verdict: { ...verdict, state: 'reached' } } })
    expect(within(await screen.findByTestId('stage-ram')).getByText('Done').className).toContain('text-success')
  })

  it('shows what is missing after a study that could not finish the step, and not a failure', async () => {
    const reason = 'The reliability study has run, but this step also needs the sizes of an optimisation: run it.'
    ram({ status: 'failed', state: 'Not finished', covers: reason, attempt: { status: 'failed', reason },
      next_run: { runs: ['optimisation', 'reliability_study'], text: null } })
    expect((await screen.findByTestId('stage-ram-why')).textContent).toBe(reason)
    expect(screen.getByTestId('stage-ram').textContent).toContain('Not finished')
    expect(screen.getByTestId('stage-ram').textContent).not.toContain('Failed')
    // the optimisation comes first
    expect(screen.getByTestId('stage-ram-run-again').textContent).toBe('Next: Run the optimisation ›')
    expect(screen.getByTestId('stage-ram-study').textContent).toBe('Reliability study ›')
  })

  it('names what changed since the study, and what to run', async () => {
    ram({ status: 'out_of_date', stale_because: ['sizes', 'study_settings:island', 'study_settings:other', 'study_rules'],
      next_run: { runs: ['reliability_study'], text: 'Run the reliability study again.' } })
    expect((await screen.findByTestId('stage-ram-why')).textContent).toBe(
      'The unit sizes differ from the ones the study used.The island settings have changed.A reliability setting has changed.'
      + 'An app update changed the reliability calculation. Run the reliability study again.')
    expect(screen.queryByTestId('stage-ram-run-again')).toBeNull()
  })

  it.each([['guided', 'on the Improve card'], ['expert', 'on the Scenarios page']] as const)(
    'names only the place of the %s page for a step of the copies', async (mode, place) => {
      const data = first()
      data.stages[3].state = null
      data.stages[3].marking = { where: 'here', line: null }
      data.stages[4].marking = { where: 'elsewhere', line: 'Both places.',
        lines: { guided: 'Only on the Improve card.', expert: 'Only on the Scenarios page.' } }
      mount(data, mode)
      expect((await screen.findByTestId('stage-planning-why')).textContent).toBe(`Only ${place}.`)
    })

  it('does not call a project without assumptions simply done', async () => {
    const data = first()
    data.stages[0].state = 'Done, nothing to check'
    mount(data)
    expect((await screen.findByTestId('stage-inputs')).textContent).toContain('Done, nothing to check')
  })

  it('never names an untracked step as the next one', () => {
    const data = first()
    expect(nextStage(data.stages)).toBeNull()
    data.stages[2].marking = { where: 'here', line: null }
    expect(nextStage(data.stages)).toBe('time_base')
  })

  it('splits the cause from the stages it waits on', async () => {
    mount(chain({ ram: 'out_of_date' }, { ram: ['network', 'upstream:load:out_of_date', 'upstream:inputs:out_of_date'] }))
    const lines = (await screen.findByTestId('stage-ram-why')).querySelectorAll('span')
    expect([...lines].map(l => l.textContent)).toEqual([
      'The network changed since it ran.', 'Waiting on: Load and load-side BESS, Inputs and assumptions.'])
  })

  it('puts every known failure code in words and never shows an unknown code', () => {
    expect(Object.keys(FAILED_REASON_WORDS)).toEqual(['stopped', 'internal error', 'solver error', 'no data'])
    for (const code of Object.keys(FAILED_REASON_WORDS)) expect(failedWords(code)).toMatch(/^Failed: .+\.$/)
    expect(failedWords('stopped')).toBe('Failed: the run was stopped.')
    expect(failedWords('some_new_code')).toBe('Failed: the run did not finish.')
    expect(failedWords('the solver did not converge')).toBe('Failed: the solver did not converge.')
  })

  it('puts a stopped attempt in words', async () => {
    const c = chain({ load: 'failed' })
    c.stages[1].attempt = { status: 'failed', reason: 'stopped' }
    mount(c)
    expect((await screen.findByTestId('stage-load-why')).textContent).toBe('Failed: the run was stopped.')
  })

  it('links a done stage with a view; inputs and time base show the pill only', async () => {
    mount(chain({ inputs: 'done', time_base: 'done', ram: 'done' }), 'expert')
    fireEvent.click(await screen.findByTestId('stage-ram-link'))
    expect(nav.showResultsTab).toHaveBeenCalledWith('adequacy', { from: 'Study chain' })
    for (const s of ['inputs', 'time_base']) {
      expect(screen.queryByTestId(`stage-${s}-link`)).toBeNull()
      expect(screen.getByTestId(`stage-${s}`).textContent).not.toMatch(/view|yet/)
    }
    expect(screen.queryByTestId('stage-load-link')).toBeNull() // not run: no link
  })

  it('pins the link map per mode', () => {
    expect(Object.fromEntries(Object.entries(STAGE_VIEW.guided).map(([k, v]) => [k, v.tab]))).toEqual({
      load: 'loadshape', ram: 'adequacy', planning: 'capex', dispatch: 'dispatch', dynamics: 'control-chapter', report: 'reports',
    })
    expect(STAGE_VIEW.expert.dynamics.tab).toBe('grid_forming')
    expect(Object.keys(STAGE_VIEW.expert)).toEqual(Object.keys(STAGE_VIEW.guided))
  })

  it.each(['not_evaluated', 'new_state'])('a control proposal in the state %s opens the chapter that says why', async state => {
    mount(chain({ dynamics: 'done' }), 'guided', true, false, false, [], { state })
    expect(await screen.findByTestId('stage-dynamics-link')).toBeTruthy()
  })

  it('Guided dynamics requests the Control chapter and opens no Results tab', async () => {
    mount(chain({ dynamics: 'done' }))
    fireEvent.click(await screen.findByTestId('stage-dynamics-link'))
    expect(nav.showResultsTab).not.toHaveBeenCalled()
    expect(useUIStore.getState().controlChapterRequest).toBe(true)
  })

  it('says why a stage failed', async () => {
    const c = chain({ load: 'failed' })
    c.stages[1].attempt = { status: 'failed', reason: 'the solver did not converge' }
    mount(c)
    expect((await screen.findByTestId('stage-load-why')).textContent).toBe('Failed: the solver did not converge.')
  })

  it('an unreadable stage gets the one fixed sentence', async () => {
    const c = chain({ load: 'unreadable' })
    c.stages[1].problem = 'the stored record does not fit the stage-record schema'
    mount(c)
    expect((await screen.findByTestId('stage-load-why')).textContent).toBe('Its stored result could not be read.')
    expect(within(screen.getByTestId('stage-load')).getByText('Read failed')).toBeTruthy()
  })

  it('points to the study basis as each mode titles its home, with no editor', async () => {
    mount(chain({}), 'expert')
    const box = await screen.findByTestId('study-chain-basis')
    expect(box.textContent).toBe('Study basis: Set in Scenarios & optimisation ›')
    fireEvent.click(screen.getByText(/Set in Scenarios/))
    expect(nav.openStudyBasis).toHaveBeenCalledWith('Study chain')
    expect(screen.queryByRole('textbox')).toBeNull()
    cleanup()
    mount(chain({}), 'guided')
    expect((await screen.findByTestId('study-chain-basis')).textContent).toBe('Study basis: Set in Goal ›')
    fireEvent.click(screen.getByText(/Set in Goal/))
    expect(nav.openSectionInGuided).toHaveBeenCalledWith('scenarios')
  })

  it('shows nothing for a project without a chain', async () => {
    mount({ ...chain({}), started: false })
    await waitFor(() => expect(studyStagesApi.get).toHaveBeenCalled())
    expect(screen.queryByTestId('study-chain-stepper')).toBeNull()
  })

  it('words every kind of stale cause', () => {
    const l = (s: string) => s
    expect(becauseWords('network', l)).toBe('the network changed since it ran')
    expect(becauseWords('solve_rules', l)).toBe('the app now solves this project more accurately')
    expect(becauseWords('basis:thd', l)).toContain('study-basis')
    expect(becauseWords('upstream:load:out_of_date', l)).toBe('load is not up to date')
    expect(becauseWords('all_periods', l)).toBe('its availability was not worked out for each investment period')
    expect(becauseWords('connection_schedule', l)).toBe('an app update corrected the availability, which left out the connection schedule. Run the RAM stage again')
    expect(becauseWords('branch_limits', l)).toBe('an app update corrected how the reliability diagram counts a limited connection or feeder. Run the RAM stage again')
  })

  it('a Done stage whose tab holds no result shows the neutral no-result line and no link, in both modes', async () => {
    for (const mode of ['guided', 'expert'] as const) {
      const c = chain({ ram: 'done', planning: 'done' })
      c.stages.forEach(r => { if (r.status === 'done') r.record = { ran_at: '2026-12-10T09:30:00Z' } })
      mount(c, mode, false)
      const line = await screen.findByTestId('stage-planning-no-result')
      expect(line.textContent).toBe("Ran 2026-12-10. Its result is not in this project's Results.")
      expect(screen.getByTestId('stage-ram-no-result')).toBeTruthy()
      expect(screen.queryByTestId('stage-planning-link')).toBeNull()
      expect(screen.queryByTestId('stage-ram-link')).toBeNull()
      expect(screen.getByTestId('stage-planning').textContent).toContain('Done') // the pill stays
      cleanup()
    }
  })

  it('a Done stage whose tab holds the result links and shows no no-result line', async () => {
    mount(chain({ ram: 'done', planning: 'done' }), 'guided', true)
    expect(await screen.findByTestId('stage-planning-link')).toBeTruthy()
    expect(await screen.findByTestId('stage-ram-link')).toBeTruthy()
    expect(screen.queryByTestId('stage-planning-no-result')).toBeNull()
  })

  it('Guided Dynamics follows the Control chapter data, not the solve', async () => {
    // A solved project whose Control chapter has no island report: no link, the line instead.
    mount(chain({ dynamics: 'done' }), 'guided', true, false)
    expect(await screen.findByTestId('stage-dynamics-no-result')).toBeTruthy()
    expect(screen.queryByTestId('stage-dynamics-link')).toBeNull()
  })

  it('Guided Dynamics is not done when the island study checked no scenario', async () => {
    mount(chain({ dynamics: 'done' }), 'guided', true, false)
    vi.spyOn(campusApi, 'islandReport').mockResolvedValue({ caveat: '', missing: [], tables: [
      { id: 'costs', group: 'study', columns: ['scenario', 'status', 'cost of island capability'],
        rows: [['base', 'ok', 0], ['seamless', 'Not checked', null]] }] } as never)
    expect(await screen.findByTestId('stage-dynamics-no-result')).toBeTruthy()
    expect(screen.queryByTestId('stage-dynamics-link')).toBeNull()
  })

  it('Expert Dynamics follows the Grid-forming result, not the solve', async () => {
    // Solved, but no Grid-forming result: the neutral line, no link to a tab that reads Not run yet.
    const c = chain({ dynamics: 'done' })
    c.stages.forEach(r => { if (r.status === 'done') r.record = { ran_at: '2026-12-10T09:30:00Z' } })
    mount(c, 'expert', true, false, false)
    const line = await screen.findByTestId('stage-dynamics-no-result')
    expect(line.textContent).toBe("Ran 2026-12-10. Its result is not in this project's Results.")
    expect(screen.queryByTestId('stage-dynamics-link')).toBeNull()
  })

  it('Expert Dynamics links when the Grid-forming tab holds a result, even without a solve', async () => {
    mount(chain({ dynamics: 'done' }), 'expert', false, false, true)
    fireEvent.click(await screen.findByTestId('stage-dynamics-link'))
    expect(nav.showResultsTab).toHaveBeenCalledWith('grid_forming', { from: 'Study chain' })
    expect(screen.queryByTestId('stage-dynamics-no-result')).toBeNull()
  })

  it('the no-result line claims no origin, so a never-copied project reads true too', async () => {
    const c = chain({ planning: 'done' })
    c.stages.forEach(r => { if (r.status === 'done') r.record = { ran_at: '2026-12-10T09:30:00Z' } })
    mount(c, 'expert', false)
    const text = (await screen.findByTestId('stage-planning-no-result')).textContent ?? ''
    expect(text).not.toMatch(/copied/i)
    expect(screen.queryByTestId('stage-planning-link')).toBeNull()
  })
})

const arow = (key: string, stage: string, provenance: string): AssumptionRow =>
  ({ key, stage, label: key, shown: '', provenance, moves_result: null, source: null, moves_source: 'unknown' }) as AssumptionRow

describe('StudyChainStepper next, openers and assumed chips (DC 36)', () => {
  it('names the first stage still to do as next', () => {
    expect(nextStage(chain({ inputs: 'done', load: 'skipped' }).stages)).toBe('time_base')
    expect(nextStage(chain(Object.fromEntries(ORDER.map(([s]) => [s, 'done']))).stages)).toBeNull()
  })

  it('opens the inputs and the time base through the opener', async () => {
    mount(chain({}))
    fireEvent.click(await screen.findByTestId('stage-time_base-inputs'))
    expect(nav.openStageInputs).toHaveBeenCalledWith('time_base', undefined)
    expect(screen.queryByTestId('stage-ram-inputs')).toBeNull()
  })

  it('shows no chip or key on a stage that has not run', async () => {
    mount(chain({}), 'guided', true, true, true, [arow('a', 'load', 'assumed')])
    await screen.findByTestId('stage-load')
    expect(screen.queryByTestId('stage-load-assumed')).toBeNull()
    expect(screen.queryByTestId('study-chain-assumed-key')).toBeNull()
  })

  it('folds Next into the opener where the row has one, else plain text', async () => {
    mount(chain({ inputs: 'done', load: 'done' }))
    expect((await screen.findByTestId('stage-time_base-inputs')).textContent).toBe('Next: Time base ›')
    expect(screen.queryByTestId('stage-time_base-next')).toBeNull()
    cleanup()
    mount(chain({ inputs: 'done' }))
    const n = await screen.findByTestId('stage-load-next')
    expect(n.tagName).toBe('SPAN')
    expect(screen.getByTestId('stage-inputs-inputs').textContent).toBe('Project inputs ›')
  })

  it('opens power quality from the load row', async () => {
    mount(chain({}))
    fireEvent.click(await screen.findByTestId('stage-load-pq'))
    expect(nav.openPowerQuality).toHaveBeenCalledWith(undefined)
  })

  it('counts assumed rows per stage and skips the stale check rows', async () => {
    const rows = [arow('a', 'load', 'assumed'), arow('b', 'load', 'assumed'), arow('check:pq', 'load', 'assumed'), arow('c', 'ram', 'user')]
    expect(assumedCounts(rows)).toEqual({ load: 2 })
    mount(chain({ load: 'done', ram: 'done' }), 'guided', true, true, true, rows)
    expect((await screen.findByTestId('stage-load-assumed')).textContent).toBe('Assumed · 2')
    expect(screen.queryByTestId('stage-ram-assumed')).toBeNull()
    expect(screen.getByTestId('study-chain-assumed-key').textContent).toContain('rests on an assumed input')
  })
})

describe('Guided stage lines (DC 36 PR2)', () => {
  const LINES: Record<string, string> = {
    time_base: 'The study runs on a set of representative days instead of all 365 days of the year.',
    ram: 'It shows how often the site keeps its power on against the goal, and which single parts it depends on most.',
    dispatch: 'It runs the plant hour by hour on an ordinary day and on a day when something trips.',
    dynamics: 'Download the case, run it in your own tool, then upload the results for a verdict.',
  }
  it('pins one plain sentence per stage in Guided, beside the record\'s own status word', async () => {
    mount(chain({ ram: 'done', dynamics: 'skipped' }))
    await screen.findByTestId('study-chain-stepper')
    for (const [st, line] of Object.entries(LINES)) {
      expect(STAGE_LINE_WORDS[st]).toBe(line)
      expect(screen.getByTestId(`stage-${st}-line`).textContent).toBe(line)
    }
    expect(screen.getByTestId('stage-dynamics').textContent).toContain('Skipped')
    expect(screen.queryByTestId('stage-load-line')).toBeNull()
  })
  it('puts the no-result line before the sentence', async () => {
    mount(chain({ ram: 'done' }), 'guided', false)
    const row = await screen.findByTestId('stage-ram-no-result')
    expect(row.compareDocumentPosition(screen.getByTestId('stage-ram-line')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
  it('shows none in Expert', async () => {
    mount(chain({}), 'expert')
    await screen.findByTestId('study-chain-stepper')
    for (const st of Object.keys(LINES)) expect(screen.queryByTestId(`stage-${st}-line`)).toBeNull()
  })
  it('keeps the Assumed chip off a stage whose only assumed row is a check:* row', async () => {
    mount(chain({ ram: 'done' }), 'guided', true, true, true,
      [{ key: 'check:pq', stage: 'ram', provenance: 'assumed' } as AssumptionRow])
    await screen.findByTestId('stage-ram-line')
    expect(screen.queryByTestId('stage-ram-assumed')).toBeNull()
  })
})
