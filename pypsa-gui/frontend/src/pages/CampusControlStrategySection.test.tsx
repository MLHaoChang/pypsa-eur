// The grid-connected control proposal in the Grid-forming tab (DC 12c). It holds the section to:
// - each non-ready state shows one sentence naming the precondition or action (UX (aa), (ag));
// - Guided says one plain-word line per converter (no ESCR/GFM/GFL), the connection point line
//   and the fixed screening line; Expert adds the table, the notes and the ledger, says one screening
//   line naming EMT/RMS in place of Guided's, and shows every other text Guided shows (parity);
// - Review → Apply posts the card's digest, shows the receipt and the re-solve line with Solve;
// - a unit name links to its properties with Back naming the Grid-forming tab;
// - the asset form's Controls block says "Proposed: " with the panel row's own words.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ControlStrategyRow, ControlStrategyState, LossVerdict } from '../api/campusElectrical'
import { useUIStore } from '../store/uiStore'
import CampusControlStrategySection, { PREVIEW_STALE } from './CampusControlStrategySection'
import { CAMPUS_KEY } from './CampusElectricalPanel'
import { ISLAND_REPORT_KEY } from './CampusIslandSection'
import ControlsBlock, { _resetDrafts } from '../layout/properties/ControlsBlock'
import { SCREENING_LINE, SCREENING_LINE_EXPERT, guidedAction } from './controlStrategyWords'

const api = vi.hoisted(() => ({
  controlStrategy: vi.fn(), controlStrategyCard: vi.fn(), applyControlStrategy: vi.fn(), island: vi.fn(),
}))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: { ...real.campusApi, ...api } }
})

const row = (over: Partial<ControlStrategyRow>): ControlStrategyRow => ({
  unit: 'U1', bus: 'B1', escr_worst: 2.43, band: 'weak', near_edge: false, mode: 'gfm_droop', q_mode: 'inherent_qv',
  q_droop_pct: 4, gfm_droop_pct_range: [2, 12], h_s_range: [0.5, 10], i_max_pu: 1.2, rules: ['R5', 'R8', 'R9', 'R10'],
  sources: ['generic engineering reference'], note: 'remote GFM not credited (no rerun); same-bus GFM credited at k_gfm_min; screening; confirm in EMT/RMS',
  ...over,
})
const READY: ControlStrategyState = {
  state: 'ready', reason: '', cause: null, label: 'screening; confirm in EMT/RMS',
  rows: [
    row({ unit: 'BESS1' }),
    row({ unit: 'PV1', bus: 'B2', escr_worst: 4.2, band: 'moderate', mode: 'gfl_qu', q_mode: null, q_droop_pct: null,
          gfm_droop_pct_range: null, h_s_range: null, i_max_pu: null, rules: ['R2', 'R4'] }),
  ],
  poc: { bus: 'PCC', escr_eff_before: 2.1, escr_eff_after: 3.6, gfm_units: ['BESS1'], note: '' },
  escr_eff: { B1: 3.41, B2: 5.0 }, reachable: true, ledger: ['bands on the worst-case ESCR (generic)'], missing: [],
  k_gfm_assumed: [],
  cut_off: [], loss: null, applied: null,
}
const NOT_READY: Record<string, ControlStrategyState> = {
  not_run: { ...READY, state: 'not_run', rows: [], poc: null, reason: 'Run the campus study first: …' },
  stale: { ...READY, state: 'stale', rows: [], poc: null, reason: '…' },
  unknown: { ...READY, state: 'unknown', rows: [], poc: null, reason: '…' },
  not_evaluated: { ...READY, state: 'not_evaluated', rows: [], poc: null, cause: 'failed', reason: '…' },
  incomplete: { ...READY, state: 'incomplete', rows: [], poc: null, missing: ['MV2'], reason: '…' },
}
const STATE_TEXT: Record<string, string> = {
  not_run: 'Not yet available: run the campus study first.',
  stale: 'Out of date: the inputs changed after the last run. Run again to see the figures.',
  unknown: 'Not yet available: the last campus run kept no record of its inputs. Run the campus study again.',
  not_evaluated: 'Not available: the grid-strength study failed in the last campus run. The reason is in the grid readiness list.',
  incomplete: 'Not yet available: the grid-strength study gave no fault level at bus MV2, so their control cannot be proposed.',
}

function renderSection() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><CampusControlStrategySection name="Hub" /></QueryClientProvider>)
}

/** Every text node the render shows, trimmed. */
function texts(container: HTMLElement): string[] {
  const out: string[] = []
  const walk = document.createTreeWalker(container, NodeFilter.SHOW_TEXT)
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const t = n.textContent?.trim()
    if (t) out.push(t)
  }
  return out
}

beforeEach(() => useUIStore.setState({ currentProject: 'Hub', uiMode: 'guided', flowReturn: null }))
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('CampusControlStrategySection states', () => {
  for (const [state, data] of Object.entries(NOT_READY)) {
    for (const mode of ['guided', 'expert'] as const) {
      it(`${state} in ${mode} shows its one sentence and no Review`, async () => {
        useUIStore.setState({ uiMode: mode })
        api.controlStrategy.mockResolvedValue(data)
        renderSection()
        expect((await screen.findByTestId('cs-state')).textContent)
          .toBe(state === 'unknown' && mode === 'guided' ? guidedAction(STATE_TEXT[state]) : STATE_TEXT[state])
        expect(screen.queryByTestId('cs-review')).toBeNull()
        expect(document.body.textContent).not.toMatch(/stale/i)
      })
    }
  }
})

describe('CampusControlStrategySection: the last run has no grid-strength result', () => {
  it.each([
    ['open_connection', 'text-muted'], ['no_converter', 'text-muted'], ['failed', 'text-warn'], ['no_results', 'text-muted'],
  ] as const)('%s is shown in %s', async (cause, colour) => {
    api.controlStrategy.mockResolvedValue({ ...NOT_READY.not_evaluated, cause })
    renderSection()
    expect((await screen.findByTestId('cs-state')).className).toContain(colour)
  })
  it('a failed study links to the grid readiness list, which has its reason, and Back names this place', async () => {
    api.controlStrategy.mockResolvedValue(NOT_READY.not_evaluated)
    renderSection()
    const asked = useUIStore.getState().gridReadinessRequest
    await userEvent.click(await screen.findByRole('button', { name: 'grid readiness list' }))
    expect(useUIStore.getState().gridReadinessRequest).not.toBe(asked)
    expect(useUIStore.getState().flowReturn?.label).toBe('Grid-forming')
  })
  it.each([['guided', 'Run the grid checks again.'], ['expert', 'Run the campus study again.']] as const)(
    'no result in %s names that mode\'s own action', async (uiMode, action) => {
      useUIStore.setState({ uiMode })
      api.controlStrategy.mockResolvedValue({ ...NOT_READY.not_evaluated, cause: 'no_results' })
      renderSection()
      expect((await screen.findByTestId('cs-state')).textContent)
        .toBe(`Not yet available: the last campus run has no grid-strength results. ${action}`)
    })
  it('a state this page does not know is no proposal and never "run the study first"', async () => {
    api.controlStrategy.mockResolvedValue({ ...READY, state: 'new_state' as never })
    renderSection()
    expect((await screen.findByTestId('cs-state')).textContent).toBe('Not available: the state of this proposal could not be read.')
    expect(screen.queryByTestId('cs-proposal')).toBeNull()
    expect(screen.queryByTestId('cs-review')).toBeNull()
  })
})

describe('CampusControlStrategySection ready', () => {
  it('Guided: one plain line per converter, the connection point and the screening line, no engine terms', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    const { container } = renderSection()
    expect((await screen.findByTestId('cs-line-BESS1')).textContent)
      .toBe('BESS1: grid-forming (droop). Grid strength at its bus goes from 2.4 to 3.4 when it is grid-forming.')
    expect(screen.getByTestId('cs-line-PV1').textContent)
      .toBe('PV1: grid-following with voltage control. The grid is moderate at its bus. The vendor confirms the control tuning.')
    expect(screen.getByTestId('cs-poc').textContent)
      .toBe('At the connection point: grid strength 2.1 → 3.6 with 1 grid-forming unit.')
    expect(screen.getByTestId('cs-screening').textContent).toBe(SCREENING_LINE)
    expect(screen.queryByTestId('cs-expert')).toBeNull()
    expect(container.textContent).not.toMatch(/ESCR|GFM|GFL/)
  })

  const CUT = [{ bus: 'HUB', outages: ['GRID-HUB-1'] }]
  const lossOf = (verdict: LossVerdict['verdict'], cause: LossVerdict['cause'], reason: string): ControlStrategyState['loss'] =>
    ({ verdict, cause, reason, outages: ['GRID-HUB-1'], current: { verdict, cause, reason } })

  it.each(['guided', 'expert'] as const)('%s: a bus that an outage cuts off is named with the verdict on it', async uiMode => {
    useUIStore.setState({ uiMode })
    api.controlStrategy.mockResolvedValue({ ...READY, cut_off: CUT, loss: lossOf('passes', 'passes', 'The screening passes.') })
    renderSection()
    const line = await screen.findByTestId('cs-cut-off')
    expect(line.textContent).toBe('The outage of GRID-HUB-1 cuts bus HUB off from the grid. The screening passes.')
    expect(line.className).toContain('text-muted')
    expect(line.closest('details')).toBeNull()
    expect(line.previousElementSibling).toBe(screen.getByTestId(uiMode === 'guided' ? 'cs-screening' : 'cs-screening-expert'))
    expect(screen.queryByTestId('cs-island')).toBeNull()
    expect(screen.queryByTestId('cs-applied')).toBeNull()
  })

  it.each([
    ['fails', 'fails', true], ['not_judged', 'gaps', true], ['not_judged', 'settings', false],
  ] as const)('%s (%s): the link to the island results is there: %s', async (verdict, cause, linked) => {
    api.controlStrategy.mockResolvedValue({ ...READY, cut_off: CUT, loss: lossOf(verdict, cause, 'Why.') })
    renderSection()
    const line = await screen.findByTestId('cs-cut-off')
    expect(screen.getByTestId('cs-loss').className).toBe(verdict === 'fails' ? 'text-warn' : '')
    const link = screen.queryByTestId('cs-island')
    expect(!!link).toBe(linked)
    if (!link) return
    await userEvent.click(link)
    expect(useUIStore.getState().activeSlidePanel).toBe('results')
    expect(useUIStore.getState().resultsTabRequest).toBe('island')
  })

  it.each(['guided', 'expert'] as const)('%s: a known fail of the settings in use stands on the page, before the proposed ones', async uiMode => {
    useUIStore.setState({ uiMode })
    const loss = lossOf('not_judged', 'settings', 'Not judged for the proposed settings.')!
    const current: LossVerdict = { verdict: 'fails', cause: 'fails', reason: 'It fails.' }
    api.controlStrategy.mockResolvedValue({ ...READY, cut_off: CUT, loss: { ...loss, current } })
    renderSection()
    expect((await screen.findByTestId('cs-cut-off')).textContent).toBe(
      'The outage of GRID-HUB-1 cuts bus HUB off from the grid. With the settings in use now, the island screening fails for this loss. ' +
      'Open the island results Not judged for the proposed settings.')
    expect(screen.getByTestId('cs-in-use-fails').className).toBe('text-warn')
    expect(screen.getByTestId('cs-loss').className).toBe('')
    expect(screen.getAllByTestId('cs-island')).toHaveLength(1)
  })

  it.each(['guided', 'expert'] as const)('%s: after an apply whose study fails, the values from before stand there', async uiMode => {
    useUIStore.setState({ uiMode })
    api.controlStrategy.mockResolvedValue({
      ...READY, cut_off: CUT, loss: lossOf('fails', 'fails', 'It fails.'),
      applied: {
        at: 1798130768, before: { verdict: 'passes', cause: 'passes' },
        rows: [{ component_class: 'Settings', name: 'BESS1', field: 'control', label: 'Control mode', old: 'gfl_qu', new: 'gfm_droop', unit: '', role: 'typed' },
          { component_class: 'Settings', name: 'PV1', field: 'qu_points', label: 'Q(V) points', old: null, new: [[0.9, 0.33], [1.1, -0.33]] as never, unit: '', role: 'typed' }],
      },
    })
    renderSection()
    const box = await screen.findByTestId('cs-applied')
    expect(box.textContent).toMatch(/fails with the settings applied on 24 December\. Before, it passed\. The values before were:/)
    expect([...box.querySelectorAll('th')].map(h => h.textContent)).toEqual(['Asset', 'Field', 'Before', 'In use now', 'Unit'])
    expect(box.textContent).toContain('(0.9, 0.33) (1.1, -0.33)')
    expect(screen.getByTestId('cs-go-back').textContent).toBe('To go back, enter them in the Controls block of the unit, then run the '
      + (uiMode === 'guided' ? 'grid checks' : 'campus study') + ' again.')
    if (uiMode === 'guided') expect(box.textContent).not.toMatch(/gfl_qu|gfm_droop/)
  })

  it('no such line when no outage cuts a bus off', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    renderSection()
    await screen.findByTestId('cs-screening')
    expect(screen.queryByTestId('cs-cut-off')).toBeNull()
  })

  it('Expert: the same lines plus the table, the notes, the ledger and one EMT/RMS screening line', async () => {
    useUIStore.setState({ uiMode: 'expert' })
    api.controlStrategy.mockResolvedValue(READY)
    const { container } = renderSection()
    expect(await screen.findByTestId('cs-table')).toBeTruthy()
    expect(screen.queryByTestId('cs-screening')).toBeNull()
    expect(screen.getByTestId('cs-screening-expert').textContent).toBe(SCREENING_LINE_EXPERT)
    expect(SCREENING_LINE_EXPERT).toBe('Screening only: confirm it in a detailed grid study (EMT/RMS).')
    expect(container.textContent!.match(/Screening only/g)).toHaveLength(1)
    expect(screen.getByTestId('cs-ledger').textContent).toContain('bands on the worst-case ESCR')
    const head = screen.getByTestId('cs-table').querySelector('thead')!.textContent
    for (const h of ['ESCR', 'band', 'near edge', 'mode', 'Q mode', 'Q droop %', 'droop range %', 'H range s',
      'current limit pu']) expect(head).toContain(h)
    expect(head).not.toContain('rules')
    // one line per row: the long notes and sources sit under the table, the engine's "; " chain split into lines
    expect(screen.getByTestId('cs-table').className).toContain('whitespace-nowrap')
    expect(screen.getByTestId('cs-table').textContent).not.toContain('generic engineering reference')
    const notes = screen.getByTestId('cs-notes-BESS1')
    expect(notes.textContent).toContain('Sources: generic engineering reference')
    expect(notes.textContent).toContain('Rules: R5, R8, R9, R10')
    // the engine's notes in words; the screening label is dropped (the screening line says it once)
    expect(notes.textContent).toContain('A grid-forming unit at another bus is not counted')
    expect(notes.textContent).not.toMatch(/k_gfm_min|EMT\/RMS|screening/)
    expect(notes.querySelectorAll('li')).toHaveLength(3)
    expect(notes.textContent).not.toContain('; ')
  })

  it('parity: every text Guided shows, Expert shows too, in each state', async () => {
    for (const data of [READY, ...Object.values(NOT_READY)]) {
      api.controlStrategy.mockResolvedValue(data)
      useUIStore.setState({ uiMode: 'guided' })
      const g = renderSection()
      await screen.findByTestId(data.state === 'ready' ? 'cs-proposal' : 'cs-state')
      const guided = texts(g.container)
      cleanup()
      useUIStore.setState({ uiMode: 'expert' })
      const e = renderSection()
      await screen.findByTestId(data.state === 'ready' ? 'cs-proposal' : 'cs-state')
      const expert = new Set(texts(e.container))
      // Expert's one screening line stands in for Guided's: the same words, naming the study kind
      // and each mode names the action as its own button does
      const inExpert = (t: string) => (t === SCREENING_LINE ? SCREENING_LINE_EXPERT
        : t.replace('Run the grid checks again.', 'Run the campus study again.'))
      for (const t of guided) expect(expert.has(inExpert(t)), `${data.state}: "${t}"`).toBe(true)
      if (data.state === 'ready') expect(expert.has(SCREENING_LINE_EXPERT)).toBe(true)
      cleanup()
    }
  })

  it('a unit with its project element links to its properties, Back naming the Grid-forming tab', async () => {
    api.controlStrategy.mockResolvedValue({ ...READY, rows: [row({ unit: 'BESS1', pypsa_name: 'bess A', component: 'StorageUnit' })] })
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: 'BESS1' }))
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('guided')
    expect(ui.selectedComponent).toEqual({ type: 'StorageUnit', name: 'bess A' })
    expect(ui.flowReturn?.label).toBe('Grid-forming')
  })

  it('a unit without its project element is plain text, not a link', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    renderSection()
    await screen.findByTestId('cs-line-BESS1')
    expect(screen.queryByRole('button', { name: 'BESS1' })).toBeNull()
  })
})

describe('CampusControlStrategySection apply', () => {
  const card = {
    version: 1, kind: 'settings_edit', tool: 'campus_apply_control_strategy', complete: true, digest: 'd1',
    says: 'Set BESS1 control to grid-forming droop',
    rows: [{ component_class: 'Settings', name: 'BESS1', field: 'control', label: 'Control mode', old: 'gfl_qu',
             new: 'gfm_droop', unit: '', role: 'typed' }],
  }
  const receipt = { version: 1, digest: 'd1', outcome: 'verified', says: card.says, results_stale: false,
    undo: { tool: 'undo_last', available: false }, rows: card.rows }

  it('Review shows the card, Apply posts its digest, then the receipt and the re-solve line with Solve', async () => {
    const requestRunSolve = vi.fn()
    useUIStore.setState({ requestRunSolve })
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockResolvedValue(card)
    api.applyControlStrategy.mockResolvedValue({ changes: [{ unit: 'BESS1', pypsa_name: 'b', field: 'control', from: 'gfl_qu',
      to: 'gfm_droop' }], hub_resolve_needed: true, ledger: [], receipt })
    renderSection()
    await userEvent.click(await screen.findByTestId('cs-review'))
    expect(await screen.findByTestId('cs-card')).toBeTruthy()
    expect(api.applyControlStrategy).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('cs-apply'))
    await waitFor(() => expect(api.applyControlStrategy).toHaveBeenCalledWith('Hub', 'd1'))
    expect(await screen.findByTestId('cs-resolve')).toBeTruthy()
    expect(screen.getByTestId('cs-resolve').textContent).toContain('Applied (1 setting). Re-solve the hub')
    expect(screen.queryByTestId('cs-card')).toBeNull()
    expect(screen.getByTestId('chat-edit-receipt')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /Solve/ }))
    expect(requestRunSolve).toHaveBeenCalled()
  })

  it('a card made before the values changed is refused: Review again, and the card closes', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockResolvedValue(card)
    api.applyControlStrategy.mockRejectedValue({ response: { status: 422, data: { detail: {
      error_kind: 'edit_preview_stale', message: 'The values changed since the card was shown; nothing was applied.' } } } })
    renderSection()
    await userEvent.click(await screen.findByTestId('cs-review'))
    await userEvent.click(await screen.findByTestId('cs-apply'))
    expect((await screen.findByTestId('cs-refusal')).textContent).toBe(PREVIEW_STALE)
    expect(screen.queryByTestId('cs-card')).toBeNull()
  })

  it('a busy project (409) shows the reason and keeps the card to apply later', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockResolvedValue(card)
    api.applyControlStrategy.mockRejectedValue({ response: { status: 409, data: {
      detail: 'A study runs; wait for it before applying the control strategy' } } })
    renderSection()
    await userEvent.click(await screen.findByTestId('cs-review'))
    await userEvent.click(await screen.findByTestId('cs-apply'))
    expect((await screen.findByTestId('cs-refusal')).textContent).toMatch(/wait for it before applying/)
    expect(screen.getByTestId('cs-card')).toBeTruthy()
  })

  it('the card table follows the mode: Expert names the engine field, Guided does not', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockResolvedValue(card)
    for (const mode of ['expert', 'guided'] as const) {
      useUIStore.setState({ uiMode: mode })
      renderSection()
      await userEvent.click(await screen.findByTestId('cs-review'))
      const cell = await screen.findByTitle('control').catch(() => null)
      expect(cell !== null).toBe(mode === 'expert')
      cleanup()
    }
  })

  // Each read the apply can change: the proposal, the island settings, the GFM settings, the campus state
  // and the island report the Control chapter reads.
  const REFRESHED = [
    ['campusElectrical', 'controlStrategy', 'Hub'], ['campusElectrical', 'island', 'Hub'],
    ['campusElectrical', 'gfmSettings', 'Hub'], [...CAMPUS_KEY('Hub')], [...ISLAND_REPORT_KEY('Hub')],
  ]
  for (const fails of [false, true]) {
    it(`an apply${fails ? ' refused' : ''} refreshes exactly the reads it can change`, async () => {
      api.controlStrategy.mockResolvedValue(READY)
      api.controlStrategyCard.mockResolvedValue(card)
      if (fails) api.applyControlStrategy.mockRejectedValue({ response: { status: 409, data: { detail: 'busy' } } })
      else api.applyControlStrategy.mockResolvedValue({ changes: [], hub_resolve_needed: false, ledger: [], receipt: null })
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      const spy = vi.spyOn(qc, 'invalidateQueries')
      render(<QueryClientProvider client={qc}><CampusControlStrategySection name="Hub" /></QueryClientProvider>)
      await userEvent.click(await screen.findByTestId('cs-review'))
      expect(spy).not.toHaveBeenCalled()
      await userEvent.click(await screen.findByTestId('cs-apply'))
      await waitFor(() => expect(spy).toHaveBeenCalledTimes(REFRESHED.length))
      expect(spy.mock.calls.map(c => [...(c[0] as { queryKey: readonly unknown[] }).queryKey])).toEqual(REFRESHED)
    })
  }

  // A refusal served as #2685's dict detail shows its message, at each place a refusal is worded.
  const refusal = (message: string) => ({ response: { status: 422, data: { detail: { error_kind: 'contract', message } } } })

  it('a refused proposal read shows the message of a dict detail', async () => {
    api.controlStrategy.mockRejectedValue(refusal('The campus file has no units.'))
    renderSection()
    expect((await screen.findByTestId('cs-error')).textContent).toBe('The campus file has no units.')
  })

  it('a refused Review shows the message of a dict detail', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockRejectedValue(refusal('No converter needs a change.'))
    renderSection()
    await userEvent.click(await screen.findByTestId('cs-review'))
    expect((await screen.findByTestId('cs-refusal')).textContent).toBe('No converter needs a change.')
  })

  it('a refused Apply shows the message of a dict detail', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockResolvedValue(card)
    api.applyControlStrategy.mockRejectedValue(refusal('The island settings are not valid.'))
    renderSection()
    await userEvent.click(await screen.findByTestId('cs-review'))
    await userEvent.click(await screen.findByTestId('cs-apply'))
    expect((await screen.findByTestId('cs-refusal')).textContent).toBe('The island settings are not valid.')
  })
})

describe('Controls block line', () => {
  const STATE = {
    config: null, study: null, revision: 'r1', controls: ['gfl_qu', 'gfm_droop'], control_fields: { gfl_qu: [], gfm_droop: [] },
    pf_choice: [], presets: {},
    unit_controls: { bess_a: { kind: 'bess', control: 'gfl_qu', preset_scope: null, values: {}, sources: {} } },
  }
  // The block is opened by the project element name, which differs from the campus unit id.
  const NAMED: ControlStrategyState = { ...READY, rows: READY.rows.map(r => r.unit === 'BESS1' ? { ...r, pypsa_name: 'bess_a' } : r) }
  for (const mode of ['guided', 'expert'] as const) {
    it(`${mode}: "Proposed: " with the panel row's own words`, async () => {
      _resetDrafts()
      useUIStore.setState({ uiMode: mode })
      api.island.mockResolvedValue(STATE)
      api.controlStrategy.mockResolvedValue(NAMED)
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      render(<QueryClientProvider client={qc}><ControlsBlock name="bess_a" /></QueryClientProvider>)
      const line = (await screen.findByTestId('controls-proposed')).textContent!
      cleanup()
      renderSection()
      const panel = (await screen.findByTestId('cs-words-BESS1')).textContent!
      expect(line).toBe(`Proposed: ${panel}`)
    })
  }

  it.each([
    ['stale', NOT_READY.stale], ['not_evaluated', NOT_READY.not_evaluated],
    ['not known to this page', { ...NAMED, state: 'new_state' as never }],
  ])('no line when the proposal is %s', async (_, data) => {
    _resetDrafts()
    api.island.mockResolvedValue(STATE)
    api.controlStrategy.mockResolvedValue(data)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><ControlsBlock name="bess_a" /></QueryClientProvider>)
    expect(await screen.findByTestId('controls-block')).toBeTruthy()
    await waitFor(() => expect(api.controlStrategy).toHaveBeenCalled())
    expect(screen.queryByTestId('controls-proposed')).toBeNull()
  })
})

describe('CampusControlStrategySection card words', () => {
  it('Guided shows the control modes in the Controls block words, and posts the card digest unchanged', async () => {
    api.controlStrategy.mockResolvedValue(READY)
    api.controlStrategyCard.mockResolvedValue({
      version: 1, kind: 'settings_edit', tool: 'campus_apply_control_strategy', complete: true, digest: 'd9', says: '',
      rows: [{ component_class: 'Settings', name: 'BESS1', field: 'control', label: 'Control mode', old: 'gfl_qu',
               new: 'gfm_droop', unit: '', role: 'typed' }],
    })
    api.applyControlStrategy.mockResolvedValue({ changes: [], hub_resolve_needed: false, ledger: [], receipt: null })
    renderSection()
    await userEvent.click(await screen.findByTestId('cs-review'))
    const card = await screen.findByTestId('cs-card')
    expect(card.textContent).toContain('Grid-forming, droop')
    expect(card.textContent).not.toContain('gfm_droop')
    await userEvent.click(screen.getByTestId('cs-apply'))
    await waitFor(() => expect(api.applyControlStrategy).toHaveBeenCalledWith('Hub', 'd9'))
    expect((await screen.findByTestId('cs-resolve')).textContent).toBe('Nothing changed: the controls already match the proposal.')
  })
})
