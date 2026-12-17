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
function mount(data: StudyChainStages, ui: typeof StudyChainWorkspace = StudyChainWorkspace, mode: 'guided' | 'expert' = 'expert', assumptions: AssumptionRow[] = []) {
  useUIStore.setState({ currentProject: 'p', uiMode: mode } as never)
  vi.spyOn(simulationApi, 'getStatus').mockResolvedValue({ running: false, condition: 'ok' } as never)
  vi.spyOn(campusApi, 'islandReport').mockResolvedValue({ caveat: '', missing: [], tables: [] } as never)
  vi.spyOn(campusApi, 'controlStrategy').mockResolvedValue({ state: 'not_run' } as never)
  vi.spyOn(campusApi, 'gfmSettings').mockResolvedValue({ state: 'ready', recommendation: { status: 'recommended' } } as never)
  vi.spyOn(resultsApi, 'getEhStudy').mockResolvedValue({ status: 'done' } as never)
  vi.spyOn(studyStagesApi, 'get').mockResolvedValue(data)
  vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(assumptions)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const View = ui
  render(<QueryClientProvider client={qc}><View /></QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks() })

describe('StudyChainWorkspace', () => {
  it('is one card per stage, in record order, in three groups', async () => {
    mount(chain({ inputs: 'done' }))
    await screen.findByTestId('study-chain-workspace')
    expect(screen.getAllByRole('listitem').map(li => li.getAttribute('data-testid'))).toEqual(ORDER.map(([s]) => `stage-${s}`))
    const g = (id: string) => within(screen.getByTestId(`stage-group-${id}`)).getAllByRole('listitem').map(li => li.getAttribute('data-testid'))
    expect(g('inputs')).toEqual(['stage-inputs', 'stage-load'])
    expect(g('study')).toEqual(['stage-time_base', 'stage-ram', 'stage-planning'])
    expect(g('checks')).toEqual(['stage-dispatch', 'stage-dynamics', 'stage-report'])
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

  it('has no run button and keeps the battery slot', async () => {
    mount(chain({ inputs: 'done' }))
    await screen.findByTestId('study-chain-workspace')
    expect(screen.queryByRole('button', { name: /^run/i })).toBeNull()
    expect(screen.getByTestId('stage-battery-slot')).toBeTruthy()
  })

  it('shows the assumed count like Guided', async () => {
    const rows = [{ key: 'k', stage: 'load', provenance: 'assumed' }] as AssumptionRow[]
    mount(chain({ load: 'done' }), StudyChainWorkspace, 'expert', rows)
    expect((await screen.findByTestId('stage-load-assumed')).textContent).toContain('1')
  })

  it('shows nothing for a project without a chain', async () => {
    mount({ started: false, readable: true, stages: [] })
    await Promise.resolve()
    expect(screen.queryByTestId('study-chain-workspace')).toBeNull()
  })

  it('puts a stage no group lists into the last group', () => {
    const rows = [...chain({}).stages, { stage: 'extra', label: 'Extra', status: 'not_run', stale_because: [], problem: null } as StageRow]
    expect(groupStages(rows).at(-1)!.rows.map(r => r.stage)).toEqual(['dispatch', 'dynamics', 'report', 'extra'])
  })

  it('Guided keeps the stepper', async () => {
    mount(chain({}), StudyChainStepper, 'guided')
    expect(await screen.findByTestId('study-chain-stepper')).toBeTruthy()
  })
})
