import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import StudyChainWorkspace, { groupStages } from './StudyChainWorkspace'
import StudyChainStepper from './StudyChainStepper'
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
    expect(screen.getAllByRole('listitem').map(li => li.getAttribute('data-testid'))).toEqual(ORDER.map(([s]) => `stage-${s}`))
    const g = (id: string) => within(screen.getByTestId(`stage-group-${id}`)).getAllByRole('listitem').map(li => li.getAttribute('data-testid'))
    expect(g('inputs')).toEqual(['stage-inputs', 'stage-load'])
    expect(g('studies')).toEqual(['stage-time_base', 'stage-ram', 'stage-planning', 'stage-dispatch', 'stage-dynamics'])
    expect(g('report')).toEqual(['stage-report'])
    // The numbers run 1-8 straight through the groups, as in Guided.
    expect(screen.getAllByRole('listitem').map(li => li.querySelector('span span')!.textContent)).toEqual(['1', '2', '3', '4', '5', '6', '7', '8'])
  })

  it('shows every Guided sentence, state, why-line and the single opener', async () => {
    mount(chain({ inputs: 'done', ram: 'out_of_date' }, { ram: ['ledger:x'] }))
    await screen.findByTestId('study-chain-workspace')
    for (const [stage, words] of Object.entries(STAGE_LINE_WORDS)) {
      expect(screen.getByTestId(`stage-${stage}-line`).textContent).toBe(words)
    }
    expect(screen.getByTestId('stage-ram').textContent).toContain('Out of date')
    expect(screen.getByTestId('stage-ram-why').textContent).toContain('an assumption it read has changed')
    fireEvent.click(screen.getByTestId('stage-time_base-inputs'))
    expect(nav.openStageInputs).toHaveBeenCalledWith('time_base')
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
})
