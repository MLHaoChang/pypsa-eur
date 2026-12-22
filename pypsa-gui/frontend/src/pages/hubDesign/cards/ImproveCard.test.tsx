// Guided-mode spec §5.3 / §5.7 (Improve): only high and medium findings;
// "Why" shows the evidence; "Let the assistant do this" / "Ask" hand the exact
// §5.7 texts to the assistant; Check risks starts the lifted FMEA sweep hook;
// the FMEA tab opens through requestResultsTab.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi } from '../../../api/simulation'
import { useChatStore } from '../../../store/chatStore'
import { useUIStore } from '../../../store/uiStore'
import { useStartFmeaSweep } from '../../../hooks/useStartFmeaSweep'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { actionLabel, actionText, actionTexts, askText, stressScenarioText } from '../delegate'
import { DC_TEMPLATE, REPORT, review } from '../testFixtures'
import { goal } from '../../../test/fixtures/reliabilityGoal'
import { ImproveCard, RISK_CHECK_EDIT_NOTE } from './ImproveCard'
import { nk } from '../../../utils/queryKeys'

vi.mock('../../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhTemplate: vi.fn(),
      getFmeaModes: vi.fn(), getEhLevers: vi.fn(), getEhReferenceDesign: vi.fn(),
    },
  }
})
const sweep = { mutate: vi.fn(), reset: vi.fn(), isPending: false, isSuccess: false }
// The real `fmeaModesRefetchInterval` (A5): only the mutation is stubbed.
// The site type is the stored reliability goal's (W3b-R).
vi.mock('../../../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/flow')>()
  return { ...actual, getReliabilityGoal: vi.fn(async () => goal({ site_archetype: ['weak_flexible', 'template'] })) }
})

vi.mock('../../../hooks/useStartFmeaSweep', async (orig) => ({
  ...(await orig<typeof import('../../../hooks/useStartFmeaSweep')>()),
  useStartFmeaSweep: vi.fn(() => sweep),
}))

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', activeSlidePanel: 'hubDesign',
    resultsTabRequest: null, assistantDockOpen: false })
  useChatStore.setState({ composerSeed: null, requestQueue: [], lastRequest: null })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'improve' })
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'done', report: REPORT })
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(review())
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(DC_TEMPLATE)
  vi.mocked(resultsApi.getEhLevers).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null)
  sweep.mutate.mockReset()
  sweep.reset.mockReset()
  sweep.isSuccess = false
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><ImproveCard /></QueryClientProvider>)
  return userEvent.setup()
}

const F = review().findings

describe('ImproveCard', () => {
  it('lists only the high and medium findings', async () => {
    mount()
    await screen.findByTestId('hub-improve-certification_fail')
    expect(screen.getByTestId('hub-improve-not_established_frontier')).toBeTruthy()
    expect(screen.queryByTestId('hub-improve-budget_tight')).toBeNull()
    expect(screen.queryByTestId('hub-improve-frontier_knee')).toBeNull()
    expect(screen.getByTestId('hub-improve-list').children.length).toBe(2)
  })

  it('Why toggles the evidence, labelled as technical', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-why-certification_fail'))
    const ev = screen.getByTestId('hub-improve-evidence-certification_fail')
    expect(ev.textContent).toMatch(/technical evidence/i)
    expect(ev.textContent).toContain('lole_h_per_year')
    expect(ev.textContent).toContain('12.38')
    await user.click(screen.getByTestId('hub-improve-why-certification_fail'))
    expect(screen.queryByTestId('hub-improve-evidence-certification_fail')).toBeNull()
  })

  // P25 (§5.7, §6.1): Do SENDS the request — it is queued for ChatPanel,
  // not seeded in the composer.
  const queued = () => useChatStore.getState().requestQueue.map(r => r.text)

  it('Do → sends the §5.7 text with JSON.stringify(args); no Do without an action', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-do-certification_fail'))
    expect(queued()).toEqual([actionText(F[0])])
    expect(queued()[0]).toContain(JSON.stringify(F[0].actions[0].args))
    expect(useChatStore.getState().requestQueue[0].source).toBe('hub-design')
    expect(useChatStore.getState().requestQueue[0].label).toBe(actionLabel(F[0]))
    expect(useChatStore.getState().composerSeed).toBeNull()
    expect(useUIStore.getState().assistantDockOpen).toBe(true)
    expect(screen.queryByTestId('hub-improve-do-not_established_frontier')).toBeNull()
  })

  it('Do on a finding with two actions → two messages, in order', async () => {
    const two = { ...F[0], actions: [F[0].actions[0],
      { tool: 'update_solver_config', args: { partial: { voll: 5000 } }, effect: 'set the price' }] }
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: [two] }))
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-do-certification_fail'))
    expect(queued()).toEqual(actionTexts(two))
    expect(queued()).toHaveLength(2)
    // one card click = one group (a denial drops the rest), each labelled
    const q = useChatStore.getState().requestQueue
    expect(q[0].group).toBeTruthy()
    expect(q[1].group).toBe(q[0].group)
    expect(q.map(r => r.label)).toEqual([actionLabel(two), `${actionLabel(two)} (step 2 of 2)`])
    // P25 gate B1: true in both modes — no claim that each step is confirmed
    const line = screen.getByTestId('hub-improve-certification_fail').textContent
    expect(line).toContain('then 1 more step, one at a time')
    expect(line).not.toContain('confirmed separately')
  })

  it('Ask → the explain text', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-ask-not_established_frontier'))
    expect(useChatStore.getState().composerSeed).toBe(askText(F[1]))
  })

  it('Check risks (FMEA) runs the lifted sweep hook', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-fmea'))
    expect(useStartFmeaSweep).toHaveBeenCalled()
    expect(sweep.mutate).toHaveBeenCalledTimes(1)
  })

  it('open FMEA → Results with the fmea tab requested', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-open-fmea'))
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('fmea')
  })

  it('Add a stress scenario → the registry request with the site context', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-add-stress'))
    expect(queued()).toEqual(
      [stressScenarioText('a weak-grid site like the Data Center Energy Hub example')])
  })

  // P24-FE gate B3 (spec §5.8): engine prose — stage ids, ‱, attribute
  // names, LOLE / ENS / N+1 — appears only inside the "Why" evidence list.
  const ENGINE = [
    { id: 'certification_fail', severity: 'high' as const,
      title: 'Not certified: LOLE 12.38 h/yr exceeds the 3 h/yr target — outage-driven',
      evidence: { lole_h_per_year: 12.383928571428568,
        lole_ci_per_horizon: [7.68316774385459, 17.084689399002553], draws: 500 },
      recommendation: 'The plan (achieved ENS 0 ‱) already serves demand; add an N+1 unit or a higher p_nom_min. Sizing islanded operation (dtc_planning) shows how much.',
      actions: [{ tool: 'run_eh_study', args: {}, effect: 'size the local capacity that islanded operation needs (dtc_stress + dtc_planning)' }] },
    { id: 'not_established_frontier', severity: 'medium' as const, title: 'frontier: not established',
      evidence: { section: 'frontier' }, recommendation: 'The frontier stage needs VOLL > 0.',
      actions: [] },
    { id: 'fmea_dominant_mode', severity: 'medium' as const,
      title: 'site_transformer carries 93% of ranked Link risk',
      evidence: {}, recommendation: 'The redundancy stage prices GENERIC N+1 options.',
      actions: [{ tool: 'run_eh_study', args: {}, effect: 'price generic N / N+1 / storage scenarios (indicative)' }] },
    { id: 'ens_target_missed', severity: 'high' as const, title: 'ENS target missed: 12 ‱ vs 10 ‱',
      evidence: {}, recommendation: 'Raise p_nom_max.', actions: [] },
  ]
  const FORBIDDEN = ['‱', 'dtc_', 'p_nom', 'stage', 'LOLE', 'ENS', 'N+1',
    'ranked', 'Link risk', 'generic', 'indicative', 'scenarios']

  function outsideEvidence(): string {
    const card = screen.getByTestId('hub-card-improve').cloneNode(true) as HTMLElement
    card.querySelectorAll('[data-testid^="hub-improve-evidence-"]').forEach(e => e.remove())
    return card.textContent ?? ''
  }

  it('no engine terms outside the Why evidence (B3)', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: ENGINE }))
    const user = mount()
    await screen.findByTestId('hub-improve-certification_fail')
    for (const f of ENGINE) await user.click(screen.getByTestId(`hub-improve-why-${f.id}`))
    const text = outsideEvidence()
    for (const w of FORBIDDEN) expect({ w, found: text.includes(w) }).toEqual({ w, found: false })
    // the plain title and effect are on the card
    expect(screen.getByTestId('hub-improve-certification_fail').textContent)
      .toContain('Not certified: expected shortfall 12.38 h/yr exceeds the 3 h/yr target')
    expect(screen.getByTestId('hub-improve-not_established_frontier').textContent)
      .toContain('Cost versus reliability could not be worked out')
    expect(screen.getByTestId('hub-improve-fmea_dominant_mode').textContent)
      .toContain('Site transformer accounts for 93% of the outage risk from links')
    expect(screen.getByTestId('hub-improve-fmea_dominant_mode').textContent)
      // P26 gate friction 4: the button runs the study; the effect is its aim.
      .toContain('This change: run the reliability study again. Aim: compare the cost with and without a spare unit or extra storage (rough estimate).')
    // the engine prose moved into Why, verbatim
    const ev = screen.getByTestId('hub-improve-evidence-certification_fail').textContent ?? ''
    expect(ev).toContain(ENGINE[0].recommendation)
    expect(ev).toContain(ENGINE[0].actions[0].effect)
  })

  it('Why rounds long decimals', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: ENGINE }))
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-why-certification_fail'))
    const ev = screen.getByTestId('hub-improve-evidence-certification_fail').textContent ?? ''
    expect(ev).toContain('12.38')
    expect(ev).toContain('[7.683, 17.08]')
    expect(ev).not.toContain('12.383928571428568')
    expect(ev).toContain('500')
  })

  it('no stand-alone hover: the stress-scenario term labels its button row', async () => {
    mount()
    await screen.findByTestId('hub-improve-add-stress')
    const term = screen.getByTestId('term-stress_scenario')
    expect(term.closest('[data-testid="hub-improve-stress-row"]')).not.toBeNull()
    expect(screen.getByTestId('hub-improve-stress-row')
      .querySelector('[data-testid="hub-improve-add-stress"]')).not.toBeNull()
  })

  it('no high or medium finding: says so', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: [F[2], F[3]] }))
    mount()
    expect((await screen.findByTestId('hub-improve-none')).textContent)
      .toBe('Nothing urgent: the study found no important or worthwhile change.')
  })
})

// P26 (coordinator item 7): a sweep started here was polled by no mounted
// panel (FmeaTab re-reads /simulation/status only if it is open when the sweep
// ends), so the greeting / status bar kept "Not solved yet.". Once a sweep has
// started, the card follows it on FmeaTab's own query and re-reads the status
// when it leaves running.
describe('ImproveCard follows the sweep it started (P26)', () => {
  it('sweep running → done invalidates simulationStatus', async () => {
    sweep.isSuccess = true
    vi.mocked(resultsApi.getFmeaModes)
      .mockResolvedValueOnce({ sweep_status: 'running' } as never)
      .mockResolvedValue({ sweep_status: 'done' } as never)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const spy = vi.spyOn(client, 'invalidateQueries')
    render(<QueryClientProvider client={client}><ImproveCard /></QueryClientProvider>)
    await vi.waitFor(() => expect(spy).toHaveBeenCalledWith(
      { queryKey: ['simulationStatus', 'Demo'] }), { timeout: 5000 })
    expect(vi.mocked(resultsApi.getFmeaModes).mock.calls.length).toBeGreaterThanOrEqual(2)
  })

  it('a check that ranked nothing says why, not that the table fills in', async () => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue(
      { per_mode: [], sweep_status: 'done', no_rows: 'None of the links could be checked.' } as never)
    sweep.isSuccess = true
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-improve-fmea-started').textContent)
      .toBe('None of the links could be checked.'))
    expect(screen.queryByTestId('hub-improve-fmea-error')).toBeNull()
  })

  it.each([false, true])('a stopped check says what to do next, not to a viewer (%s)', async (viewer) => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: 'aborted',
      no_rows: 'The check was stopped.', no_rows_next: 'Run the check again.' } as never)
    sweep.isSuccess = true
    useUIStore.setState({ readOnly: viewer, readOnlyReason: viewer ? 'viewer' : 'writable' })
    mount()
    await waitFor(() => expect(screen.getByTestId('hub-improve-fmea-started').textContent)
      .toBe(`The check was stopped.${viewer ? '' : ' Run the check again.'}`))
    useUIStore.setState({ readOnly: false, readOnlyReason: 'writable' })
  })

  it('a failed check links to the tab that shows its error', async () => {
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: 'failed',
      no_rows: 'The check failed, so there is no ranking.' } as never)
    sweep.isSuccess = true
    mount()
    const link = await screen.findByTestId('hub-improve-fmea-error')
    expect(screen.getByTestId('hub-improve-fmea-started').textContent)
      .toBe('The check failed, so there is no ranking. The error is on the Stress & FMEA tab ›')
    act(() => link.click())
    expect(useUIStore.getState().resultsTabRequest).toBe('fmea')
  })

  // template-e2e 59 (2): the A1-FE gate's one read is retired with the gate,
  // so with no sweep started here the modes are not read at all.
  it('no sweep started from here → the modes are not polled', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: 'done' } as never)
      mount()
      await screen.findByTestId('hub-improve-fmea')
      await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
      expect(vi.mocked(resultsApi.getFmeaModes).mock.calls.length).toBe(0)
    } finally { vi.useRealTimers() }
  })
})

// P26 gate friction 4: the description said "the assistant would size the
// local capacity…" while the button opens a "Run the reliability study" card.
// For a study re-run the text now says so; the effect becomes its aim. Other
// tools read "This change: <effect>".
describe('Improve description matches the action (P26 gate)', () => {
  it('run_eh_study → "run the reliability study again. Aim: …"', async () => {
    mount()
    const li = await screen.findByTestId('hub-improve-certification_fail')
    expect(li.textContent).toContain('This change: run the reliability study again. Aim: size the local capacity.')
  })

  it('another tool reads "This change: <effect>"', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: [
      { id: 'voll_missing', severity: 'high', title: 'frontier: not established', evidence: {},
        recommendation: 'Set VOLL.', actions: [{ tool: 'update_solver_config',
          args: { partial: { voll: 5000 } }, effect: 'set VOLL to 5000 €/MWh' }] },
    ] }))
    mount()
    const li = await screen.findByTestId('hub-improve-voll_missing')
    expect(li.textContent).toContain('This change: set the price of undelivered energy to 5000 €/MWh.')
  })
})

// A5 (deferred spec 2026-09-28 §2.2): the poll stopped at the first sample
// after `running`, which could still carry the partial rows — the risk table
// read stale for a moment after a sweep (smoke settle loop). One extra read
// now follows. And a sweep started here belongs to its project: after a
// switch the card neither follows nor polls the new project's modes.
describe('ImproveCard sweep follow-up (A5)', () => {
  afterEach(() => { vi.useRealTimers() })
  const modesCalls = () => vi.mocked(resultsApi.getFmeaModes).mock.calls.length

  it('one extra poll after the sweep ends (running → done: 3 reads, not 2)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    sweep.isSuccess = true
    vi.mocked(resultsApi.getFmeaModes)
      .mockResolvedValueOnce({ sweep_status: 'running' } as never)
      .mockResolvedValue({ sweep_status: 'done' } as never)
    mount()
    await vi.waitFor(() => expect(modesCalls()).toBe(1))
    await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
    await vi.waitFor(() => expect(modesCalls()).toBe(2))
    await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
    await vi.waitFor(() => expect(modesCalls()).toBe(3))
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(modesCalls()).toBe(3)
  })

  it('a project switch resets the sweep state: no "Started" line, no poll of the new project', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    sweep.isSuccess = true
    // The backend answers for its current project: Demo's sweep runs, Other has none.
    vi.mocked(resultsApi.getFmeaModes).mockImplementation(async () =>
      (useUIStore.getState().currentProject === 'Demo'
        ? { sweep_status: 'running' } : { sweep_status: null }) as never)
    mount()
    await screen.findByTestId('hub-improve-fmea-started')
    await act(async () => { useUIStore.setState({ currentProject: 'Other' }) })
    expect(sweep.reset).toHaveBeenCalled()
    expect(screen.queryByTestId('hub-improve-fmea-started')).toBeNull()
    const other = () => vi.mocked(resultsApi.getFmeaModes).mock.calls.length
    const at = other()
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    // No read at all: the live-study probe (A1-FE) is retired.
    expect(other() - at).toBe(0)
  })
})

// template-e2e 59 (2), UX: the risk check runs on a copy, so nothing waits
// for it (the A1-FE gate is retired). The one muted line sits with the running
// check and says what an edit does to its result.
describe('ImproveCard while a risk check runs (gate retired)', () => {
  it('buttons stay enabled; one muted line while the check runs, gone after', async () => {
    sweep.isSuccess = true
    vi.mocked(resultsApi.getFmeaModes)
      .mockResolvedValueOnce({ per_mode: [], sweep_status: 'running' } as never)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><ImproveCard /></QueryClientProvider>)
    const note = await screen.findByTestId('hub-improve-fmea-edit-note')
    expect(note.textContent).toBe(RISK_CHECK_EDIT_NOTE)
    expect(RISK_CHECK_EDIT_NOTE).toBe("An edit now puts this risk check's result out of date.")
    expect(note.className).toContain('text-muted')
    const doBtn = await screen.findByTestId('hub-improve-do-certification_fail') as HTMLButtonElement
    expect(doBtn.disabled).toBe(false)
    expect((screen.getByTestId('hub-delegate-improve') as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByTestId('hub-live-study-note')).toBeNull()
    await act(async () => {
      client.setQueryData(nk('Demo', 'results', 'fmea_modes'), { per_mode: [], sweep_status: 'done' })
    })
    await waitFor(() => expect(screen.queryByTestId('hub-improve-fmea-edit-note')).toBeNull())
  })
})

describe('Improve on the only feeder to a must-stay-on bus (asset-walk 2026-11-17, issue 04)', () => {
  it('states the share with its scope and a feeder remedy, with no re-run button', async () => {
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: [
      { id: 'fmea_dominant_mode', severity: 'medium',
        title: 'hospital_feeder carries 100% of ranked Link risk (42% of all ranked risk)',
        evidence: { mode: 'hospital_feeder', share: 1.0, share_of_all_ranked: 0.42,
          feeds_critical_buses: ['hospital'] },
        recommendation: 'hospital_feeder is the only path to the must-stay-on bus hospital.',
        actions: [] },
    ] }))
    mount()
    const li = await screen.findByTestId('hub-improve-fmea_dominant_mode')
    expect(li.textContent).toContain('Hospital feeder: 42% of the outage risk, and all of the risk from links')
    expect(screen.getByTestId('hub-improve-advice-fmea_dominant_mode').textContent)
      .toBe('Add a second feeder or backup supply at Hospital. A spare unit or storage elsewhere cannot supply Hospital while Hospital feeder is out.')
    expect(li.textContent).not.toContain('spare unit or extra storage (rough estimate)')
    expect(screen.queryByTestId('hub-improve-do-fmea_dominant_mode')).toBeNull()
  })
})

// Template-e2e 22 (IMPROVE-MANUAL-1, KEY-LATER-1): every finding has a manual
// way in that needs no assistant.
describe('ImproveCard — Open in Expert', () => {
  it('every finding has it, before the assistant button, naming its destination', async () => {
    mount()
    await screen.findByTestId('hub-improve-certification_fail')
    for (const id of ['certification_fail', 'not_established_frontier']) {
      const li = screen.getByTestId(`hub-improve-${id}`)
      const open = screen.getByTestId(`hub-improve-open-${id}`) as HTMLButtonElement
      expect(open.disabled).toBe(false)
      expect(open.getAttribute('aria-label')).toMatch(/^Open in Expert: /)
      const buttons = [...li.querySelectorAll('button')].map(b => b.dataset.testid)
      const doBtn = buttons.indexOf(`hub-improve-do-${id}`)
      if (doBtn >= 0) expect(buttons.indexOf(`hub-improve-open-${id}`)).toBeLessThan(doBtn)
    }
    expect(screen.getByTestId('hub-improve-open-certification_fail').getAttribute('aria-label'))
      .toBe('Open in Expert: Results › Adequacy')
  })

  it('opens Expert with a way back and hands the change over, writing nothing', async () => {
    const { default: client } = await import('../../../api/client')
    const writes = (['post', 'put', 'patch', 'delete'] as const).map(m => vi.spyOn(client, m))
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-open-certification_fail'))
    await new Promise(r => setTimeout(r, 0))
    for (const w of writes) expect(w).not.toHaveBeenCalled()
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('expert')
    expect(ui.activeSlidePanel).toBe('results')
    expect(ui.resultsTabRequest).toBe('adequacy')
    expect(ui.flowReturn?.label).toBe('Improve')
    const { useImprovePrefillStore } = await import('../improvePrefill')
    expect(useImprovePrefillStore.getState().prefill?.pack?.stages)
      .toEqual(['dtc_stress', 'dtc_planning'])
    expect(useChatStore.getState().requestQueue).toEqual([])
  })
})

describe('ImproveCard — way back and the stress scenarios (UX 2 on #1757)', () => {
  it('the Back pill names the Improve card', async () => {
    const user = mount()
    await user.click(await screen.findByTestId('hub-improve-open-certification_fail'))
    expect(useUIStore.getState().flowReturn?.label).toBe('Improve')
  })

  it('"Open the hard conditions" opens the Goal card’s editor in Guided, with Back to Improve', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    const user = mount()
    const btn = await screen.findByTestId('hub-improve-open-stress')
    expect(btn.textContent).toContain('Open the hard conditions')
    await user.click(btn)
    expect(useHubDesignStore.getState().goalAdvancedRequested).toBe(true)
    expect(useUIStore.getState().uiMode).not.toBe('expert')
    expect(useUIStore.getState().flowReturn?.label).toBe('Improve')
  })
})

// WALK-IMPROVE-1: the Results card's cheaper battery duration, repeated as one
// row without a link.
describe('ImproveCard cheaper battery duration', () => {
  const SENTENCE = 'A 24 h battery also meets the energy-not-served cap at a system cost of € 3.1 m a year (design: 4 h, € 3.5 m)'
  function withLevers(meets: boolean | null = true) {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'done', report: { ...REPORT,
      sections: { ...REPORT.sections, sizing: { status: 'ok', payload: { assets: [
        { component: 'StorageUnit', name: 'battery', carrier: 'battery', built_mw: 2, built_mwh: 8, max_hours: 4 },
      ] } } } } })
    const rv = review()
    vi.mocked(resultsApi.getEhReview).mockResolvedValue({ ...rv, findings: [...rv.findings,
      { id: 'levers_best_option', severity: 'info', title: 'Cheapest lever option',
        evidence: { kind: 'storage_duration', value: 24, cost_at_target_eur: 3_100_000, spread_eur: 400_000 },
        recommendation: '', actions: [] }] })
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue({ kind: 'storage_duration', options: [
      { kind: 'storage_duration', value: 4, unit: 'h', status: 'ok', cost_at_target_eur: 3_500_000, meets_target: true },
      { kind: 'storage_duration', value: 24, unit: 'h', status: 'ok', cost_at_target_eur: 3_100_000, meets_target: meets },
    ] })
  }

  it('shows the sentence as one row, without a link', async () => {
    withLevers()
    mount()
    const row = await screen.findByTestId('hub-improve-cheaper-duration')
    expect(row.textContent?.replace(/\u00a0/g, ' ')).toBe(SENTENCE)
    expect(row.querySelector('button, a')).toBeNull()
    // an info finding: still not in the findings list
    expect(screen.queryByTestId('hub-improve-levers_best_option')).toBeNull()
  })

  it('nothing urgent and a cheaper option: the top line leads into the row', async () => {
    withLevers()
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(review({ findings: [F[2], F[3],
      { id: 'levers_best_option', severity: 'info', title: 'Cheapest lever option',
        evidence: { kind: 'storage_duration', value: 24, cost_at_target_eur: 3_100_000, spread_eur: 400_000 },
        recommendation: '', actions: [] }] }))
    mount()
    await screen.findByTestId('hub-improve-cheaper-duration')
    expect(screen.getByTestId('hub-improve-none').textContent).toBe('Nothing urgent. One cheaper option:')
  })

  it('nothing when the levers table does not say the option meets the cap', async () => {
    withLevers(false)
    mount()
    await screen.findByTestId('hub-improve-certification_fail')
    await waitFor(() => expect(resultsApi.getEhLevers).toHaveBeenCalled())
    expect(screen.queryByTestId('hub-improve-cheaper-duration')).toBeNull()
  })

  it('nothing when the levers table leaves meets_target unknown (null)', async () => {
    withLevers(null)
    mount()
    await screen.findByTestId('hub-improve-certification_fail')
    await waitFor(() => expect(resultsApi.getEhLevers).toHaveBeenCalled())
    expect(screen.queryByTestId('hub-improve-cheaper-duration')).toBeNull()
  })
})

// DC chain 31 PR B (UX (41) Q1, 9): "Three futures", the bundle's one Guided
// entry, on a study-chain template only; it opens in place, never in Expert.
describe('ImproveCard: Three futures', () => {
  it('opens the manager in a Guided drawer, with Back to the card', async () => {
    useUIStore.setState({ uiMode: 'guided', currentProject: 'site', fieldDrawer: null, flowReturn: null })
    const user = mount()
    const link = await screen.findByTestId('hub-improve-open-futures')
    expect(link.textContent).toBe('Three futures ›')
    expect(screen.getByTestId('hub-improve-futures-row').textContent).toContain('Compare the plan under three futures')
    await user.click(link)
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('guided')
    expect(ui.fieldDrawer).toMatchObject({ section: 'scenarios', field: 'scenario_bundle', entityLabel: 'Three futures' })
    expect(ui.flowReturn?.label).toBe('Improve')
  })
  it('shows nothing on a template without a study chain', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({ ...DC_TEMPLATE, id: 'eh_site' })
    mount()
    await screen.findByTestId('hub-improve-stress-row')
    await waitFor(() => expect(resultsApi.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('hub-improve-futures-row')).toBeNull()
  })
})
