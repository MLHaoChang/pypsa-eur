// Guided-mode spec §5.3 (Goal): the allowed shortfall is the project's one
// stored reliability goal (W3b-R) — stored, else the template's, else the
// site type's default as the placeholder; "Save goal" sends only the edited
// fields. VOLL ≤ 0 offers the assistant fix. The Run is in section 9 (`shared/GoalStudyRun.test.tsx`).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi } from '../../../api/simulation'
import { useChatStore } from '../../../store/chatStore'
import { useUIStore } from '../../../store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { VOLL_TEXT } from '../delegate'
import { DC_TEMPLATE, readiness } from '../testFixtures'
import { goal } from '../../../test/fixtures/reliabilityGoal'
import { GoalCard } from './GoalCard'
import designGoals from '../__fixtures__/integratedGoal.json'
import { integratedDesignApi } from '../../../api/integratedDesign'
import { useDesignGoalStore } from '../../../store/designGoalStore'
import { CO2_LIMIT_HINT, CO2_LIMIT_ZERO } from '../../../components/reliabilityGoal/ReliabilityGoalEditor'
import { CO2_LIMIT_ERROR } from '../../../hooks/useReliabilityGoal'
import { CFE_TARGET_ERROR, CFE_TARGET_HELP, CFE_TARGET_HINT, CFE_TARGET_LABEL, CFE_TARGET_UNIT } from './goalCardWords'
import MODEL_NAMES from '../../../catalogue/modelNames.generated.json'
import { GOAL_KEY_KEPT, GOAL_KEY_SITE_TYPE, GOAL_KEY_TEMPLATE, GOAL_KEY_TYPED } from './goalCardWords'
import { nk } from '../../../utils/queryKeys'
import { flowScopeKey } from '../../../components/flowScope/useFlowScope'
import { studyBasisApi } from '../../../api/studyChain'

vi.mock('../../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: vi.fn(), getEhReadiness: vi.fn(), getEhTemplate: vi.fn(),
      startEhStudy: vi.fn(), abortEhStudy: vi.fn(), getFmeaModes: vi.fn(),
    },
    simulationApi: { ...actual.simulationApi, getSolverConfig: vi.fn(), updateSolverConfig: vi.fn() },
  }
})

// The scope (W4a): unread by default, so every block shows; one test reads
// a scope with Reliability off.
const getFlowScope = vi.fn()
const getReliabilityGoal = vi.fn()
const getProjectFlow = vi.fn()
vi.mock('../../../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/flow')>()
  return { ...actual, getFlowScope: (...a: unknown[]) => getFlowScope(...a),
    getReliabilityGoal: (...a: unknown[]) => getReliabilityGoal(...a),
    getProjectFlow: (...a: unknown[]) => getProjectFlow(...a) }
})

beforeEach(() => {
  getFlowScope.mockReturnValue(new Promise(() => {}))
  getProjectFlow.mockReturnValue(new Promise(() => {}))
  useUIStore.setState({ currentProject: 'Demo', assistantDockOpen: false })
  useChatStore.setState({ composerSeed: null, requestQueue: [], lastRequest: null })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'goal' })
  getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'template'] }))
  vi.mocked(simulationApi.updateSolverConfig).mockResolvedValue({} as never)
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(DC_TEMPLATE)
  vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness())
  vi.mocked(resultsApi.startEhStudy).mockResolvedValue({ status: 'running' })
  vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 5000 } as never)
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: null } as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

/** No goal set: the server's `assumed` for the site type, as it sent it. */
function assumedGoal(assumed: unknown) {
  const g = goal({ site_archetype: ['off_grid', 'template'] })
  return { ...g, target_lole_h: { ...g.target_lole_h, assumed } }
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><GoalCard /></QueryClientProvider>)
  return userEvent.setup()
}
const input = (id: string) => screen.getByTestId(id) as HTMLInputElement

describe('GoalCard goal (W3b-R: the one stored goal)', () => {
  it('a template value is the goal, named as the template\'s', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ target_lole_h: [1.5, 'template'],
      site_archetype: ['weak_flexible', 'template'] }))
    mount()
    await waitFor(() => expect(input('hub-goal-lole').value).toBe('1.5'))
    // template-e2e 06: the shared Assumed chip names the source and value, and one key line says what to do
    expect(screen.getByTestId('hub-goal-lole-assumed').dataset.state).toBe('assumed')
    expect(screen.getByTestId('hub-goal-lole-assumed-source').textContent).toBe('Project template: 1.5 h/yr')
    expect(screen.getByTestId('hub-goal-lole-key').textContent).toBe(GOAL_KEY_TEMPLATE)
    expect(screen.queryByTestId('hub-goal-lole-template')).toBeNull()
    expect(screen.queryByTestId('hub-goal-empty-hint')).toBeNull()
  })

  it('the site type\'s assumed goal fills the field, chip says so, and "No goal yet" is gone', async () => {
    getReliabilityGoal.mockResolvedValue(assumedGoal(3))
    mount()
    await waitFor(() => expect(input('hub-goal-lole').value).toBe('3'))
    expect(screen.getByTestId('hub-goal-lole-assumed').dataset.state).toBe('assumed')
    expect(screen.getByTestId('hub-goal-lole-assumed-source').textContent).toBe('Site type: 3 h/yr')
    expect(screen.getByTestId('hub-goal-lole-key').textContent).toBe(GOAL_KEY_SITE_TYPE)
    expect(screen.queryByTestId('hub-goal-empty-hint')).toBeNull()
  })

  it.each([['a string', '3'], ['NaN', Number.NaN], ['null', null], ['missing', undefined]])(
    'an assumed goal that is %s reads as not set (GK B 65)', async (_, assumed) => {
      getReliabilityGoal.mockResolvedValue(assumedGoal(assumed))
      mount()
      await waitFor(() => expect(input('hub-goal-lole').disabled).toBe(false))
      expect(input('hub-goal-lole').value).toBe('')
      expect(input('hub-goal-lole').placeholder).toBe('not set')
      expect(screen.queryByTestId('hub-goal-lole-assumed')).toBeNull()
      expect(screen.getByTestId('hub-goal-empty-hint')).toBeTruthy()
    })

  it('typing over the assumed goal makes it the user\'s; clearing it brings the assumed one back', async () => {
    getReliabilityGoal.mockResolvedValue(assumedGoal(3))
    const user = mount()
    await waitFor(() => expect(input('hub-goal-lole').value).toBe('3'))
    await user.clear(input('hub-goal-lole'))
    await user.type(input('hub-goal-lole'), '2')
    expect(screen.getByTestId('hub-goal-lole-assumed').dataset.state).toBe('typed')
    expect(screen.queryByTestId('hub-goal-lole-assumed-source')).toBeNull()
    expect(screen.getByTestId('hub-goal-lole-key').textContent).toBe(GOAL_KEY_TYPED)
    await user.clear(input('hub-goal-lole'))
    expect(screen.getByTestId('hub-goal-lole-assumed').dataset.state).toBe('assumed')
  })

  it('"Keep all defaults" on the goal row shows it as kept, with its source', async () => {
    getReliabilityGoal.mockResolvedValue(assumedGoal(3))
    getProjectFlow.mockResolvedValue({ sections: [{ section: 'scenarios', items: [{
      code: 'assumed_lole_goal', severity: 'warning', acknowledged: true,
      target: { section: 'scenarios', panel: 'simparams', component: '', entity: '', field: 'target_lole_h' },
    }] }] })
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-goal-lole-assumed').dataset.state).toBe('confirmed'))
    expect(screen.getByTestId('hub-goal-lole-assumed-source').textContent).toBe('Site type: 3 h/yr')
    expect(screen.getByTestId('hub-goal-lole-key').textContent).toBe(GOAL_KEY_KEPT)
  })

  it('a stored value wins and carries no template note', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ target_lole_h: [4, 'stored'] }))
    mount()
    await waitFor(() => expect(input('hub-goal-lole').value).toBe('4'))
    expect(screen.queryByTestId('hub-goal-lole-template')).toBeNull()
    expect(screen.getByTestId('hub-goal-lole-assumed').dataset.state).toBe('typed')
    expect(screen.getByTestId('hub-goal-lole-key').textContent).toBe(GOAL_KEY_TYPED)
  })

  it('without a saved or template goal it reads "not set", as Expert does (no pack default shown)', async () => {
    mount()
    await waitFor(() => expect(input('hub-goal-lole').disabled).toBe(false))
    expect(input('hub-goal-lole').value).toBe('')
    // with no assumed goal from the server nothing is shown as the goal
    expect(input('hub-goal-lole').placeholder).toBe('not set')
    expect(screen.queryByTestId('hub-goal-lole-assumed')).toBeNull()
    // P26 gate friction 5: the empty box says what to type, in plain words.
    expect(screen.getByTestId('hub-goal-empty-hint').textContent).toBe(
      'No goal yet. Type how many hours per year without power you can accept (for example 3) '
      + 'to get a pass or fail answer.')
    await userEvent.click(screen.getByTestId('hub-goal-advanced'))
    expect(input('hub-goal-ens').placeholder).toBe('off')
    expect(input('hub-goal-draws').placeholder).toBe('500')
  })

  it('readiness asks for the stored site type', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['off_grid', 'stored'] }))
    mount()
    await waitFor(() => expect(resultsApi.getEhReadiness).toHaveBeenCalled())
    expect(vi.mocked(resultsApi.getEhReadiness).mock.calls.every(c => c[0] === 'off_grid')).toBe(true)
  })

  it('"Save goal" sends only the field the user typed', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ target_lole_h: [1.5, 'template'],
      ens_cap_permyriad: [4, 'template'] }))
    const user = mount()
    await waitFor(() => expect(input('hub-goal-lole').value).toBe('1.5'))
    const save = screen.getByTestId('hub-goal-save') as HTMLButtonElement
    expect(save.disabled).toBe(true)
    await user.clear(input('hub-goal-lole'))
    await user.type(input('hub-goal-lole'), '7')
    expect(save.disabled).toBe(false)
    await user.click(save)
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ target_lole_h: 7 })
    // the goal is read again, so both modes show the saved value
    await waitFor(() => expect(getReliabilityGoal.mock.calls.length).toBeGreaterThanOrEqual(2))
  })

  it('an invalid value is named and cannot be saved', async () => {
    const user = mount()
    await waitFor(() => expect(input('hub-goal-lole').disabled).toBe(false))
    await user.type(input('hub-goal-lole'), '-1')
    expect(screen.getByTestId('hub-goal-error').textContent).toMatch(/Allowed shortfall/)
    expect((screen.getByTestId('hub-goal-save') as HTMLButtonElement).disabled).toBe(true)
  })

  it('energy strictness and simulation runs sit behind the advanced toggle', async () => {
    const user = mount()
    expect(screen.queryByTestId('hub-goal-ens')).toBeNull()
    expect(screen.queryByTestId('hub-goal-draws')).toBeNull()
    // UX: a disabled Save says why.
    expect(screen.getByTestId('hub-goal-no-changes').textContent).toBe('No changes to save.')
    await user.click(screen.getByTestId('hub-goal-advanced'))
    await waitFor(() => expect(input('hub-goal-ens').disabled).toBe(false))
    expect(input('hub-goal-draws').placeholder).toBe('500')
    await user.type(input('hub-goal-ens'), '2')
    await user.click(screen.getByTestId('hub-goal-save'))
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledWith({ ens_cap_permyriad: 2 }))
    // A save says it landed (and not "no changes"); the next edit clears it.
    expect((await screen.findByTestId('hub-goal-saved')).textContent).toBe('Saved.')
    expect(screen.queryByTestId('hub-goal-no-changes')).toBeNull()
    await user.type(input('hub-goal-ens'), '3')
    expect(screen.queryByTestId('hub-goal-saved')).toBeNull()
  })

  it('takes a "set the goal" request from a Results study (Guided home of the goal)', async () => {
    useUIStore.setState({ solverBlockRequest: 'goal' })
    mount()
    await waitFor(() => expect(useUIStore.getState().solverBlockRequest).toBeNull())
    expect(useDesignGoalStore.getState().request).toBeNull()
  })

  it('hands that request on to the goal of the integrated design where that holds the shortfall', async () => {
    const read = vi.spyOn(integratedDesignApi, 'goal').mockResolvedValue(designGoals.confirmed as never)
    useUIStore.setState({ solverBlockRequest: 'goal' })
    mount()
    await waitFor(() => expect(useDesignGoalStore.getState().request).toBe('lole/all_load//any'))
    expect(useUIStore.getState().solverBlockRequest).toBeNull()
    expect(screen.queryByTestId('hub-goal-empty-hint')).toBeNull()
    read.mockRestore()
    useDesignGoalStore.setState({ request: null })
  })
})

describe('GoalCard voll line', () => {
  it('VOLL ≤ 0 offers the assistant fix', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 0 } as never)
    const user = mount()
    await user.click(await screen.findByTestId('hub-goal-voll-fix'))
    // P25 (§5.7): the fix is sent (queued for ChatPanel), not seeded.
    expect(useChatStore.getState().requestQueue.map(r => r.text)).toEqual([VOLL_TEXT])
    expect(useChatStore.getState().composerSeed).toBeNull()
    expect(useUIStore.getState().assistantDockOpen).toBe(true)
  })

  it('has no Run of its own: the study runs from Readiness and run', async () => {
    mount()
    await screen.findByTestId('hub-goal-run-hint')
    expect(screen.queryByTestId('hub-goal-run')).toBeNull()
  })

  it('keeps a set VOLL under More settings, not loose on the card (UX review L3)', async () => {
    mount()
    // while the price is still loading the line shows "…"; once read it folds away
    await waitFor(() => expect(screen.queryByTestId('hub-goal-voll')).toBeNull())
    await userEvent.click(screen.getByTestId('hub-goal-advanced'))
    expect(screen.getByTestId('hub-goal-voll')).toBeTruthy()
  })

  it('mounts the stress-conditions editor under More settings (one editor, same as Solver settings)', async () => {
    mount()
    expect(screen.queryByTestId('hub-goal-stress')).toBeNull()
    await userEvent.click(await screen.findByTestId('hub-goal-advanced'))
    expect(screen.getByTestId('hub-goal-stress').textContent).toContain('Stress conditions')
    expect(await screen.findByTestId('stress-editor')).toBeTruthy()
  })

  it('out of Reliability › Stress, the stress editor gives way to adding it in place (W4a)', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'reliability', 'handoff'], source: 'project', preset_id: 'eh_datacenter',
        options: { capacity: ['sizing', 'dispatch'], grid: [], control: [],
          reliability: ['goal_study'], commercial: [], handoff: ['reports'] } },
      cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study', 'stress'],
        sections: ['assets', 'scenarios'], chip: 'Reliability',
        options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null },
          { id: 'stress', label: 'Stress conditions & FMEA', status: 'available', reason: null }] }],
      preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub',
      preset: { version: 1, groups: [], options: {} },
    })
    mount()
    await userEvent.click(await screen.findByTestId('hub-goal-advanced'))
    expect((await screen.findByTestId('hub-goal-stress-scope-add')).textContent).toBe('Add Stress conditions & FMEA')
    expect(screen.queryByTestId('stress-editor')).toBeNull()
  })

  it('opens More settings with the stress editor when a link asks for it, once', async () => {
    useHubDesignStore.setState({ goalAdvancedRequested: true })
    mount()
    expect(await screen.findByTestId('stress-editor')).toBeTruthy()
    expect(useHubDesignStore.getState().goalAdvancedRequested).toBe(false)
  })

  it('shows VOLL read-only when it is set', async () => {
    mount()
    await userEvent.click(await screen.findByTestId('hub-goal-advanced'))
    await waitFor(() => expect(screen.getByTestId('hub-goal-voll').textContent).toContain('€5,000'))
    // the colon sits with its label (no flex gap before it)
    expect(screen.getByTestId('term-voll_plain').parentElement!.textContent)
      .toBe('Price of undelivered energy:')
    expect(screen.queryByTestId('hub-goal-voll-fix')).toBeNull()
    // P30 (C12): the unit has its own hover.
    const unit = screen.getByTestId('term-mwh')
    expect(unit.textContent).toContain('MWh')
    expect(unit.getAttribute('data-tip')).toMatch(/megawatt-hour/)
    expect(screen.getByTestId('hub-goal-voll').textContent).toContain('€5,000 per MWh')
  })
})

// Template-e2e 27 (TE2E-27-RUN-1): a plant with no load has no shortfall to price and no study to
// run, so its Goal asks for neither; its words name the optimisation.
describe('GoalCard on a plant with no load', () => {
  const IPP_SCOPE = (noLoad: boolean) => ({
    scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_ipp_hybrid',
      options: { capacity: ['sizing', 'dispatch'], grid: [], control: [], reliability: [], commercial: [],
        handoff: ['reports'] } },
    cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: [],
      sections: ['assets', 'scenarios'], chip: 'Reliability',
      options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'not_yet_available',
        reason: 'No reliability verdict for this site type.' }] }],
    preset_id: 'eh_ipp_hybrid', preset_label: 'Renewables IPP with battery',
    preset: { version: 1, groups: [], options: {} }, no_load: noLoad,
  })

  it('asks for no price of undelivered energy, even when it is not set', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 0 } as never)
    getFlowScope.mockResolvedValue(IPP_SCOPE(true))
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-card-goal').textContent)
      .toContain('Set a CO₂ limit if the plant has one, then run the optimisation.'))
    expect(screen.queryByTestId('hub-goal-voll')).toBeNull()
    expect(screen.queryByTestId('hub-goal-voll-fix')).toBeNull()
    expect(screen.getByTestId('hub-card-goal').textContent).not.toMatch(/shortfall/i)
    expect(screen.getByTestId('hub-goal-run-hint').textContent)
      .toBe('The optimisation runs from Readiness and run, once the checks pass; the button below goes there.')
  })

  it('a generation-only site that has a load keeps the price line', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 0 } as never)
    getFlowScope.mockResolvedValue(IPP_SCOPE(false))
    mount()
    expect(await screen.findByTestId('hub-goal-voll-fix')).toBeTruthy()
    expect(screen.getByTestId('hub-card-goal').textContent).toContain('Price of undelivered energy')
  })
})

// template-e2e 59 (2), UX: the risk check runs on a copy, so the VOLL fix no
// longer waits for it (the A1-FE gate is retired).
describe('GoalCard while a risk check runs (gate retired)', () => {
  it('the VOLL fix stays enabled while a sweep runs', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 0 } as never)
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: 'running' } as never)
    mount()
    const fix = await screen.findByTestId('hub-goal-voll-fix') as HTMLButtonElement
    expect(fix.disabled).toBe(false)
    expect(screen.queryByTestId('hub-live-study-note')).toBeNull()
  })
})

describe('GoalCard scope (W4a)', () => {
  it('with Reliability off the goal hides and VOLL stays', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_datacenter',
        options: { capacity: ['sizing', 'dispatch'], grid: [], control: [],
          reliability: ['goal_study'], commercial: [], handoff: ['reports'] } },
      cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study'],
        sections: ['assets', 'scenarios'], chip: 'Reliability',
        options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null }] }],
      preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub',
      preset: { version: 1, groups: [], options: {} },
    })
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 0 } as never)
    mount()
    expect((await screen.findByTestId('hub-goal-out-of-scope-add')).textContent)
      .toBe('Add Reliability goal & study')
    expect(screen.queryByTestId('hub-goal-lole')).toBeNull()
    expect(await screen.findByTestId('hub-goal-voll')).toBeTruthy()
    expect(screen.queryByTestId('hub-goal-run')).toBeNull()
  })
})

describe('GoalCard CO₂ limit (DC review 02)', () => {
  it('empty reads "no limit" with its hint; 0 is a limit, said on its own line, and saves as 0', async () => {
    const user = mount()
    await waitFor(() => expect(input('hub-goal-co2').value).toBe(''))
    expect(screen.getByTestId('hub-goal-co2-note').textContent).toBe(CO2_LIMIT_HINT)
    expect(screen.getByText('CO₂ limit (t CO₂/yr)')).toBeTruthy()
    await user.type(input('hub-goal-co2'), '0')
    expect(screen.getByTestId('hub-goal-co2-note').textContent).toBe(CO2_LIMIT_ZERO)
    await user.click(screen.getByTestId('hub-goal-save'))
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ co2_limit_t_per_yr: 0 })
  })

  it('a stored limit fills the field; clearing it saves no limit (null)', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 5000, co2_limit_t_per_yr: 1200 } as never)
    const user = mount()
    await waitFor(() => expect(input('hub-goal-co2').value).toBe('1200'))
    expect(screen.queryByTestId('hub-goal-co2-note')).toBeNull()
    await user.clear(input('hub-goal-co2'))
    await user.click(screen.getByTestId('hub-goal-save'))
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ co2_limit_t_per_yr: null })
  })

  it('a negative limit is named under the field and cannot be saved', async () => {
    const user = mount()
    await waitFor(() => expect(input('hub-goal-co2').disabled).toBe(false))
    await user.type(input('hub-goal-co2'), '-5')
    expect(screen.getByTestId('hub-goal-co2-error').textContent).toBe(CO2_LIMIT_ERROR)
    // Screen readers hear the error and tie it to the field (UX 30, blocker 2).
    const err = screen.getByTestId('hub-goal-co2-error')
    expect(err.getAttribute('role')).toBe('status')
    expect(screen.getByTestId('hub-goal-co2').getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByTestId('hub-goal-co2').getAttribute('aria-describedby')).toBe(err.id)
    expect(err.id).not.toBe('')
    expect(screen.queryByTestId('hub-goal-error')).toBeNull()
    expect((screen.getByTestId('hub-goal-save') as HTMLButtonElement).disabled).toBe(true)
  })

  it('with Reliability off the limit and "Save goal" stay', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity'], source: 'project', preset_id: 'eh_datacenter',
        options: { capacity: ['sizing'], grid: [], control: [], reliability: [], commercial: [], handoff: [] } },
      cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study'],
        sections: ['assets', 'scenarios'], chip: 'Reliability',
        options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null }] }],
      preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub',
      preset: { version: 1, groups: [], options: {} },
    })
    const user = mount()
    await screen.findByTestId('hub-goal-out-of-scope-add')
    expect(screen.queryByTestId('hub-goal-lole')).toBeNull()
    expect(screen.queryByTestId('hub-goal-advanced')).toBeNull()
    await user.type(input('hub-goal-co2'), '500')
    await user.click(screen.getByTestId('hub-goal-save'))
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ co2_limit_t_per_yr: 500 })
  })
})

describe('GoalCard CO₂ limit with Reliability out of scope (UX 29)', () => {
  const scope = (reliability: string[]) => ({
    scope: { version: 1, groups: reliability.length ? ['capacity', 'reliability'] : ['capacity'], source: 'project',
      preset_id: 'eh_datacenter',
      options: { capacity: ['sizing'], grid: [], control: [], reliability, commercial: [], handoff: [] } },
    cards: [{ id: 'reliability', label: 'Reliability', locked_reason: null, intended: ['goal_study'],
      sections: ['assets', 'scenarios'], chip: 'Reliability',
      options: [{ id: 'goal_study', label: 'Reliability goal & study', status: 'available', reason: null }] }],
    preset_id: 'eh_datacenter', preset_label: 'Data Center Energy Hub',
    preset: { version: 1, groups: [], options: {} },
  })
  it('saves the CO₂ limit only: a hidden field\'s edit is never sent and its error never blocks', async () => {
    getFlowScope.mockResolvedValue(scope(['goal_study']))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><GoalCard /></QueryClientProvider>)
    const user = userEvent.setup()
    await waitFor(() => expect(input('hub-goal-lole').disabled).toBe(false))
    await user.clear(input('hub-goal-lole'))
    await user.type(input('hub-goal-lole'), '-1')
    expect(screen.getByTestId('hub-goal-error')).toBeTruthy()
    // The user takes Reliability out of scope: its block hides with the bad edit in it.
    getFlowScope.mockResolvedValue(scope([]))
    await act(async () => { await client.invalidateQueries({ queryKey: flowScopeKey('Demo') }) })
    await screen.findByTestId('hub-goal-out-of-scope-add')
    expect(screen.queryByTestId('hub-goal-lole')).toBeNull()
    expect(screen.queryByTestId('hub-goal-error')).toBeNull()
    await user.type(input('hub-goal-co2'), '50000')
    const save = screen.getByTestId('hub-goal-save') as HTMLButtonElement
    expect(save.disabled).toBe(false)
    await user.click(save)
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ co2_limit_t_per_yr: 50000 })
  })
})

it('an invalid CO₂ limit says why Save goal is off, never "No changes to save"', async () => {
  const user = mount()
  await waitFor(() => expect(input('hub-goal-co2').disabled).toBe(false))
  await user.type(input('hub-goal-co2'), '-5')
  expect(screen.getByTestId('hub-goal-co2-error')).toBeTruthy()
  expect(screen.queryByTestId('hub-goal-no-changes')).toBeNull()
})

describe('GoalCard carbon-free energy target (DC study chain 24)', () => {
  it('names the field with the catalogue label and "%" (UX 39 parity with settings.py)', () => {
    expect(CFE_TARGET_LABEL).toBe((MODEL_NAMES as Record<string, Record<string, string>>).reliability.min_cfe_share)
    expect(CFE_TARGET_UNIT).toBe('%')
  })

  it('a set target shows the "matched each hour" help line; an error shows only the error', async () => {
    const user = mount()
    await waitFor(() => expect(input('hub-goal-cfe').disabled).toBe(false))
    await user.type(input('hub-goal-cfe'), '80')
    expect(screen.getByTestId('hub-goal-cfe-note').textContent).toBe(CFE_TARGET_HELP)
    await user.type(input('hub-goal-cfe'), '0')
    expect(screen.getByTestId('hub-goal-cfe-error')).toBeTruthy()
    expect(screen.queryByTestId('hub-goal-cfe-note')).toBeNull()
  })

  it('a request for the field (the Issues link) focuses it and is consumed', async () => {
    mount()
    await waitFor(() => expect(input('hub-goal-cfe')).toBeTruthy())
    useUIStore.setState({ solverBlockRequest: 'cfe' })
    await waitFor(() => expect(useUIStore.getState().solverBlockRequest).toBeNull())
    expect(document.activeElement).toBe(input('hub-goal-cfe'))
  })

  it('empty reads "no target" with its hint; a typed % saves as a fraction', async () => {
    const user = mount()
    await waitFor(() => expect(input('hub-goal-cfe').value).toBe(''))
    expect(screen.getByTestId('hub-goal-cfe-note').textContent).toBe(CFE_TARGET_HINT)
    expect(screen.getByText(`${CFE_TARGET_LABEL} (${CFE_TARGET_UNIT})`)).toBeTruthy()
    await user.type(input('hub-goal-cfe'), '80')
    await user.click(screen.getByTestId('hub-goal-save'))
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ min_cfe_share: 0.8 })
  })

  it('a stored target shows in %; clearing it saves no target (null)', async () => {
    vi.mocked(simulationApi.getSolverConfig).mockResolvedValue({ voll: 5000, min_cfe_share: 0.35 } as never)
    const user = mount()
    await waitFor(() => expect(input('hub-goal-cfe').value).toBe('35'))
    await user.clear(input('hub-goal-cfe'))
    await user.click(screen.getByTestId('hub-goal-save'))
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ min_cfe_share: null })
  })

  it('a share above 100 % is named under the field and cannot be saved', async () => {
    const user = mount()
    await waitFor(() => expect(input('hub-goal-cfe').disabled).toBe(false))
    await user.type(input('hub-goal-cfe'), '120')
    const err = screen.getByTestId('hub-goal-cfe-error')
    expect(err.textContent).toBe(CFE_TARGET_ERROR)
    expect(err.getAttribute('role')).toBe('status')
    expect(screen.getByTestId('hub-goal-cfe').getAttribute('aria-describedby')).toBe(err.id)
    expect(screen.queryByTestId('hub-goal-error')).toBeNull()
    expect((screen.getByTestId('hub-goal-save') as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('GoalCard: what this study must meet (DC chain 40b)', () => {
  it('a study-chain template shows the study basis card', async () => {
    const spy = vi.spyOn(studyBasisApi, 'get').mockResolvedValue({ basis: null, default: false, problem: 'unreadable' })
    mount()
    expect(await screen.findByTestId('study-basis-card')).toBeTruthy()
    await waitFor(() => expect(spy).toHaveBeenCalledWith('Demo'))
    spy.mockRestore()
  })
  it('another template shows none and reads nothing', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({ ...DC_TEMPLATE, id: 'eh_hospital' })
    const spy = vi.spyOn(studyBasisApi, 'get')
    mount()
    await screen.findByTestId('hub-goal-run-hint')
    await act(async () => {})
    expect(screen.queryByTestId('study-basis-card')).toBeNull()
    expect(spy).not.toHaveBeenCalled()
    spy.mockRestore()
  })
})
