import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import StudyChainWorkspace, { groupStages } from './StudyChainWorkspace'
import StudyChainStepper from './StudyChainStepper'
import * as nav from '../../layout/flowNavigation'
import { studyChainApi, studyStagesApi, type AssumptionRow, type StageRow, type StageStatus, type StudyChainStages } from '../../api/studyChain'
import { useUIStore } from '../../store/uiStore'
import { STAGE_LINE_WORDS } from './stageCardWords'
import { campusApi } from '../../api/campusElectrical'
import { simulationApi, resultsApi } from '../../api/simulation'
import * as flowApi from '../../api/flow'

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
function mount(data: StudyChainStages, ui: typeof StudyChainWorkspace = StudyChainWorkspace, mode: 'guided' | 'expert' = 'expert', assumptions: AssumptionRow[] = [], held = true) {
  useUIStore.setState({ currentProject: 'p', uiMode: mode } as never)
  vi.spyOn(simulationApi, 'getStatus').mockResolvedValue({ running: false, condition: held ? 'ok' : null } as never)
  vi.spyOn(campusApi, 'islandReport').mockResolvedValue({ caveat: '', missing: [], tables: [] } as never)
  vi.spyOn(campusApi, 'controlStrategy').mockResolvedValue({ state: 'not_run' } as never)
  vi.spyOn(campusApi, 'gfmSettings').mockResolvedValue({ state: 'ready', recommendation: { status: 'recommended' } } as never)
  vi.spyOn(resultsApi, 'getEhStudy').mockResolvedValue({ status: held ? 'done' : 'none' } as never)
  vi.spyOn(studyStagesApi, 'get').mockResolvedValue(data)
  vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(assumptions)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const View = ui
  render(<QueryClientProvider client={qc}><View /></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

describe('StudyChainWorkspace', () => {
  it('is one card per stage, in record order, in plain groups', async () => {
    mount(chain({ inputs: 'done' }))
    await screen.findByTestId('study-chain-workspace')
    expect(screen.getAllByTestId(/^stage-[a-z_]+$/).map(li => li.getAttribute('data-testid'))).toEqual(ORDER.map(([s]) => `stage-${s}`))
    const g = (id: string) => within(screen.getByTestId(`stage-group-${id}`)).getAllByTestId(/^stage-[a-z_]+$/).map(li => li.getAttribute('data-testid'))
    expect(g('inputs')).toEqual(['stage-inputs', 'stage-load'])
    expect(g('studies')).toEqual(['stage-time_base', 'stage-ram', 'stage-planning', 'stage-dispatch', 'stage-dynamics'])
    expect(g('report')).toEqual(['stage-report'])
    // The numbers run 1-8 straight through the groups, as in Guided.
    expect(screen.getAllByTestId(/^stage-[a-z_]+$/).map(li => li.querySelector('span span')!.textContent)).toEqual(['1', '2', '3', '4', '5', '6', '7', '8'])
  })

  it('keeps the untracked steps behind one line, their cards whole', async () => {
    const data = chain({ inputs: 'done' })
    data.stages.slice(1).forEach(s => Object.assign(s, { state: 'Not tracked yet', marking: { where: 'not_yet', line: null } }))
    mount(data)
    const more = await screen.findByTestId('study-chain-more') as HTMLDetailsElement
    expect(more.open).toBe(false)
    expect(within(more).getAllByTestId(/^stage-[a-z_]+$/)).toHaveLength(7)
    expect(more.contains(screen.getByTestId('stage-inputs'))).toBe(false)
    expect(within(more).getByTestId('stage-time_base-settings')).toBeTruthy()
    expect(within(more).getAllByTestId('study-chain-untracked')).toHaveLength(1)
  })

  it('offers the optimisation again on an out-of-date inputs card', async () => {
    const data = chain({ inputs: 'out_of_date' }, { inputs: ['ledger:x'] })
    data.stages[0].marking = { where: 'here', by: ['optimisation'], line: null }
    data.stages[0].next_run = { runs: ['optimisation'], text: 'Run the optimisation again.' }
    mount(data)
    expect((await screen.findByTestId('stage-inputs-why')).textContent)
      .toBe('An assumption it read has changed. Run the optimisation again.')
    expect(screen.getAllByTestId('stage-inputs-run-again')).toHaveLength(1)
  })

  it('leads from an open reliability card to its study', async () => {
    const data = chain({ inputs: 'done' })
    data.stages[3].marking = { where: 'here', by: ['reliability_study'], line: null }
    data.stages[3].next_run = { runs: ['reliability_study'], text: null }
    mount(data)
    expect((await screen.findByTestId('stage-ram-study')).textContent).toBe('Reliability study ›')
  })

  it('shows every Guided sentence, state, why-line and the single opener', async () => {
    mount(chain({ inputs: 'done', ram: 'out_of_date' }, { ram: ['ledger:x'] }))
    await screen.findByTestId('study-chain-workspace')
    for (const [stage, words] of Object.entries(STAGE_LINE_WORDS)) {
      expect(screen.getByTestId(`stage-${stage}-line`).textContent).toBe(words)
    }
    expect(screen.getByTestId('stage-ram').textContent).toContain('Out of date')
    expect(screen.getByTestId('stage-ram-why').textContent).toContain('An assumption it read has changed')
    fireEvent.click(screen.getByTestId('stage-time_base-inputs'))
    expect(nav.openStageInputs).toHaveBeenCalledWith('time_base', 'Study chain')
  })

  it('shows Stage x of N with the elapsed clock on a running card only, and no run button or live region', async () => {
    const d = chain({ time_base: 'running' })
    d.stages.find(r => r.stage === 'time_base')!.attempt = { status: 'running', reason: null, at: new Date(Date.now() - 84_000).toISOString() }
    mount(d)
    await screen.findByTestId('study-chain-workspace')
    const line = screen.getByTestId('stage-time_base-run')
    expect(line.textContent).toMatch(/^Stage 3 of 8 · 1:2\d$/)
    expect(line.closest('[aria-live],[role=status]')).toBeNull()
    expect(screen.getAllByTestId(/-run$/)).toHaveLength(1)
    expect(within(screen.getByTestId('stage-time_base')).queryByRole('button', { name: /run|stop|abort/i })).toBeNull()
  })

  it('does not tag the running card "Next": the first unfinished stage is Next only while it is idle', async () => {
    mount(chain({ inputs: 'running' }))
    await screen.findByTestId('study-chain-workspace')
    expect(screen.getByTestId('stage-inputs-run')).toBeTruthy()
    expect(screen.queryByTestId('stage-inputs-next')).toBeNull()
    cleanup()
    mount(chain({ inputs: 'not_run' }))
    expect((await screen.findByTestId('stage-inputs-next')).textContent).toBe('Next')
  })

  it('reads the chain again while a stage runs, so the card leaves Running by itself', async () => {
    const run = chain({ inputs: 'running' })
    run.stages[0].attempt = { status: 'running', reason: null, at: new Date().toISOString() }
    mount(run)
    await screen.findByTestId('stage-inputs-run')
    vi.mocked(studyStagesApi.get).mockResolvedValue(chain({ inputs: 'failed' }))
    await waitFor(() => expect(screen.getByTestId('stage-inputs').getAttribute('data-status')).toBe('failed'), { timeout: 6000 })
    expect(screen.queryByTestId('stage-inputs-run')).toBeNull()
  }, 10000)

  it('asks again while the project was too busy to say whether a stage applies', async () => {
    const busy = chain({ inputs: 'done' })
    busy.stages[1] = { ...busy.stages[1], applies: 'unread' }
    mount(busy)
    await screen.findByTestId('study-chain-workspace')
    vi.mocked(studyStagesApi.get).mockResolvedValue(chain({ inputs: 'done', load: 'not_applicable' }))
    await waitFor(() => expect(screen.getByTestId('stage-load').getAttribute('data-status')).toBe('not_applicable'), { timeout: 6000 })
    const asked = vi.mocked(studyStagesApi.get).mock.calls.length
    await new Promise(r => setTimeout(r, 3500))
    expect(studyStagesApi.get).toHaveBeenCalledTimes(asked)
  }, 12000)

  it('does not poll a chain with no running stage', async () => {
    mount(chain({ inputs: 'done' }))
    await screen.findByTestId('study-chain-workspace')
    await new Promise(r => setTimeout(r, 3500))
    expect(studyStagesApi.get).toHaveBeenCalledTimes(1)
  }, 10000)

  it('has no Settings row on a load step that does not apply', async () => {
    mount(chain({ load: 'not_applicable' }))
    await screen.findByTestId('study-chain-workspace')
    expect(screen.getByTestId('stage-load')).toBeTruthy()
    expect(screen.queryByTestId('stage-load-settings')).toBeNull()
    expect(screen.queryByTestId('stage-load-pq')).toBeNull()
  })

  it('has a Settings row only where a stage has an input home, one link per destination', async () => {
    mount(chain({ inputs: 'out_of_date' }, { inputs: ['ledger:x'] }))
    await screen.findByTestId('study-chain-workspace')
    for (const s of ['inputs', 'load', 'time_base']) expect(screen.getByTestId(`stage-${s}-settings`).textContent).toContain('Settings')
    for (const s of ['ram', 'planning', 'dispatch', 'dynamics', 'report']) expect(screen.queryByTestId(`stage-${s}-settings`)).toBeNull()
    expect(within(screen.getByTestId('stage-inputs')).getAllByRole('button', { name: /Project inputs/ })).toHaveLength(1)
    fireEvent.click(screen.getByTestId('stage-load-pq'))
    expect(nav.openPowerQuality).toHaveBeenCalledWith('Study chain')
  })

  it('has no run button and an empty battery slot', async () => {
    mount(chain({ inputs: 'done' }))
    await screen.findByTestId('study-chain-workspace')
    expect(screen.queryByRole('button', { name: /^run/i })).toBeNull()
    expect(screen.getByTestId('stage-battery-slot').childNodes.length).toBe(0)
  })

  it('puts the neutral no-result line before the stage sentence', async () => {
    mount(chain({ time_base: 'done', ram: 'done' }), StudyChainWorkspace, 'expert', [], false)
    const none = await screen.findByTestId('stage-ram-no-result')
    const line = screen.getByTestId('stage-ram-line')
    expect(none.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  // One fixture, both views: the same status, Next, chip and links per stage (UX condition 4/6).
  it('derives the same status, Next, chip and links as the stepper', async () => {
    const rows = [{ key: 'k', stage: 'load', provenance: 'assumed' }] as AssumptionRow[]
    const fx = chain({ inputs: 'done', load: 'done', time_base: 'done', ram: 'out_of_date' }, { ram: ['network'] })
    const read = () => ORDER.map(([s]) => {
      const q = (id: string) => screen.queryByTestId(`stage-${s}-${id}`)
      return [s, screen.getByTestId(`stage-${s}`).getAttribute('data-status'), !!q('next'), q('assumed')?.textContent ?? null,
        !!q('inputs'), !!q('link'), q('inputs')?.textContent ?? null]
    })
    mount(fx, StudyChainStepper, 'expert', rows)
    await screen.findByTestId('stage-load-assumed')
    await screen.findByTestId('stage-load-link')
    const stepper = read()
    cleanup()
    mount(fx, StudyChainWorkspace, 'expert', rows)
    await screen.findByTestId('stage-load-assumed')
    await screen.findByTestId('stage-load-link')
    expect(read()).toEqual(stepper)
    expect(screen.queryByTestId('study-chain-stepper')).toBeNull()
    expect(screen.getByTestId('study-chain-assumed-key')).toBeTruthy()
  })

  it('lists the open to-do and to-check items of the stage\'s sections, as Guided does', async () => {
    const item = (code: string, severity: string, message: string, section: string, extra = {}) => ({
      code, severity, message, source: 'validation', blocking: false, acknowledged: false, in_scope: true, card: null,
      target: { section, panel: null, component: null, entity: null, field: null }, ...extra })
    vi.spyOn(flowApi, 'getProjectFlow').mockResolvedValue({ sections: [
      { section: 'project', label: 'Project', state: 'warning', required: true, summary: null, items: [
        item('a', 'warning', 'Check the site.', 'project'),
        item('b', 'warning', 'Acknowledged.', 'project', { acknowledged: true }),
        item('c', 'info', 'Just a note.', 'project'),
      ] },
      { section: 'loads', label: 'Loads', state: 'incomplete', required: true, summary: null, items: [
        item('d', 'error', 'Add a load.', 'loads'),
      ] },
      { section: 'assets', label: 'Assets', state: 'complete', required: true, summary: null, items: [] },
    ] } as never)
    mount(chain({}))
    const inputs = await screen.findByTestId('stage-inputs-readiness')
    expect(inputs.textContent).toContain('1 to check')
    expect(within(inputs).getAllByTestId('section-item').map(li => li.textContent)).toEqual([expect.stringContaining('Check the site.')])
    const load = await screen.findByTestId('stage-load-readiness')
    expect(load.textContent).toContain('1 to do')
    expect(within(load).getByText('Add a load.')).toBeTruthy()
    expect(screen.queryByTestId('stage-time_base-readiness')).toBeNull()
    expect(screen.queryByTestId('stage-ram-readiness')).toBeNull()
  })

  it('shows every open item Guided shows, once, and caps a long list', async () => {
    const item = (code: string, severity: string, section: string) => ({
      code, severity, message: `msg ${code}`, source: 'validation', blocking: false, acknowledged: false, in_scope: true, card: null,
      target: { section, panel: null, component: null, entity: null, field: null } })
    const sec = (section: string, items: unknown[]) => ({ section, label: section, state: 'warning', required: true, summary: null, items })
    const sections = [
      sec('project', ['p1', 'p2', 'p3', 'p4', 'p5'].map(c => item(c, 'warning', 'project'))),
      sec('loads', [item('l1', 'error', 'loads')]),
      sec('commercial', [item('c1', 'warning', 'commercial')]),
      sec('goal', [item('g1', 'warning', 'goal')]),
    ]
    vi.spyOn(flowApi, 'getProjectFlow').mockResolvedValue({ sections } as never)
    mount(chain({}))
    await screen.findByTestId('stage-inputs-readiness')
    const listed = screen.getAllByTestId('section-item').map(li => li.textContent!.match(/msg ([a-z]\d)/)![1])
    expect(screen.getAllByTestId('section-item')).toHaveLength(3 + 1 + 1)
    fireEvent.click(screen.getByTestId('stage-inputs-readiness-toggle'))
    const all = screen.getAllByTestId('section-item').map(li => li.textContent!.match(/msg ([a-z]\d)/)![1])
    // Guided's total for the same fixture: every open item of a stateful section, none twice.
    expect([...all].sort()).toEqual(['c1', 'g1', 'l1', 'p1', 'p2', 'p3', 'p4', 'p5'])
    expect(listed.length).toBeLessThan(all.length)
    expect(within(screen.getByTestId('study-chain-other-readiness')).getByText(/msg g1/)).toBeTruthy()
  })
})
