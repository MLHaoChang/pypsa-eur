// DC grid readiness 02, PR B: the scorecard panel (UX review of the placement).
// A verdict is a word and an icon; an unknown row says what is missing; Expert
// jumps to the field, Guided asks the assistant and says where Expert edits
// it; dynamic requirements collapse; open/closed state survives a remount.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render as rtlRender, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'

// The scorecard asks whether the grid code puts Grid compliance in force (07b), so it needs a client.
const render = (ui: ReactElement) => rtlRender(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)
import userEvent from '@testing-library/user-event'
import type { GridReadiness, GridReadinessRow } from '../../api/campusElectrical'
import { useChatStore } from '../../store/chatStore'
import { useUIStore } from '../../store/uiStore'
import { returnToOrigin } from '../../layout/flowNavigation'
import { fmt, GridReadinessScorecard, summaryText, useScorecardOpen } from './GridReadinessScorecard'
import { withLedgerWords } from '../../catalogue/fieldWords'
import { countFixture } from './countFixture'

const readiness = vi.hoisted(() => ({ ready: true as boolean | undefined }))
vi.mock('../../hooks/useChatProfiles', () => ({
  useChatReadiness: () => ({ effectiveProfileId: 'p', ready: readiness.ready, settled: true }),
}))

const target = (section: string, component: string | null, entity: string | null, field: string | null,
  panel: string | null = null) => ({ section, panel, component, entity, field })

function row(over: Partial<GridReadinessRow>): GridReadinessRow {
  return { id: 'x', requirement: 'R', limit: null, unit: null, source: 's', project_value: null,
    verdict: 'unknown', assumed: true, note: null, section: 'connection',
    target: target('connection', null, null, null), ...over }
}

const DATA: GridReadiness = {
  schema: 1, profile: { id: 'eu_rfg_dcc_ce', title: 'EU RfG and DCC', error: null },
  template_id: 'eh_datacenter', envelope: true,
  basis: 'advisory',
  summary: { pass: 1, warn: 1, fail: 1, unknown: 2, assumed: 3, red_flags: 2 },
  count: countFixture(),
  rows: [
    row({ id: 'ramp_rate', requirement: 'Load ramp rate at the PoC within the connection ramp limit',
      limit: 4, unit: 'MW/min', project_value: 1404, verdict: 'fail',
      source: 'template ledger (assumed): 10 % of the connection per minute',
      note: 'before UPS/BESS smoothing (DC 03)', target: target('connection', 'Link', 'grid_import', 'connection_ramp') }),
    row({ id: 'scr', requirement: 'Short-circuit ratio at the connection point', limit: 3, unit: 'SCR', project_value: 8.3,
      verdict: 'pass', target: target('connection', 'Bus', 'grid', 'eh_sk_mva') }),
    row({ id: 'reactive_range', requirement: 'Reactive power range at the PoC', verdict: 'warn',
      section: 'assets', target: target('assets', null, null, 'control') }),
    row({ id: 'lole', requirement: 'Loss of load expectation within the reliability goal', limit: 3,
      unit: 'h/yr', note: 'no reliability study for this project in this session', section: 'scenarios',
      target: target('scenarios', null, null, 'target_lole_h', 'simparams') }),
    row({ id: 'dynamic:frt', requirement: 'Fault ride-through', limit: 'TSO profile', section: 'assets',
      assumed: false, note: 'dynamic (EMT) study needed', target: target('assets', null, null, 'preset') }),
  ],
}

beforeEach(() => {
  readiness.ready = true
  useScorecardOpen.setState({ open: {} })
  useUIStore.setState({ assistantDockOpen: false })
  useChatStore.setState({ composerSeed: null })
})
afterEach(() => cleanup())

describe('GridReadinessScorecard', () => {
  describe('Set PoC X/R link (AS-18)', () => {
    const xrData = { ...DATA, rows: [
      row({ id: 'rapid_voltage_change', requirement: 'Rapid voltage change', xr_assumed: true }),
      row({ id: 'scr', requirement: 'SCR', assumed: false }),
    ] }
    it('shows only on the row that assumes the X/R', () => {
      render(<GridReadinessScorecard data={xrData} mode="expert" />)
      expect(screen.getByTestId('gr-set-xr-rapid_voltage_change').textContent).toBe('Set point-of-connection X/R ›')
      expect(screen.queryByTestId('gr-set-xr-scr')).toBeNull()
    })
    it('Expert: opens Project info with the field requested, and Back returns to the readiness view', async () => {
      useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'issues', activeSection: 'readiness', pocXrRequest: false })
      render(<GridReadinessScorecard data={xrData} mode="expert" />)
      await userEvent.click(screen.getByTestId('gr-set-xr-rapid_voltage_change'))
      const s = useUIStore.getState()
      expect(s.uiMode).toBe('expert')
      expect(s.activeSlidePanel).toBe('overview')
      expect(s.pocXrRequest).toBe(true)
      expect(s.flowReturn?.panel).toBe('issues')
      returnToOrigin()
      expect(useUIStore.getState().activeSlidePanel).toBe('issues')
    })
    it('Guided: opens the field in place, stays in Guided, and Back restores the card', async () => {
      useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'hubDesign', activeSection: 'connection',
        fieldDrawer: null, pocXrRequest: false })
      render(<GridReadinessScorecard data={xrData} mode="guided" />)
      await userEvent.click(screen.getByTestId('gr-set-xr-rapid_voltage_change'))
      const s = useUIStore.getState()
      expect(s.uiMode).toBe('guided')
      expect(s.fieldDrawer?.field).toBe('poc_xr')
      expect(s.pocXrRequest).toBe(true)
      expect(s.flowReturn).not.toBeNull()
      returnToOrigin()
      expect(useUIStore.getState().fieldDrawer).toBeNull()
      expect(useUIStore.getState().uiMode).toBe('guided')
    })
  })

  describe('the grid code since the last campus run (SCORECARD-STALE-1)', () => {
    const since = (status: 'same' | 'changed' | 'other_profile') => ({
      ...DATA, profile: { ...DATA.profile, since_run: { run_profile: 'pq_x', run_profile_title: 'Project code', status } },
    })
    for (const mode of ['guided', 'expert'] as const) {
      it(`says the code changed since the run, once, in ${mode}`, () => {
        render(<GridReadinessScorecard data={since('changed')} mode={mode} />)
        expect(screen.getAllByTestId('gr-since-run').map(e => e.textContent)).toEqual([
          'Grid code changed since the last campus study run. Rerun the study to update.'])
      })
    }
    it('names the run\'s grid code when the scorecard screens against another one', () => {
      render(<GridReadinessScorecard data={since('other_profile')} mode="expert" />)
      expect(screen.getByTestId('gr-since-run').textContent).toBe(
        'The last campus study run used Project code. Rerun the study with this grid code to update.')
    })
    it('says nothing when the code is the run\'s, or no run kept it', () => {
      render(<GridReadinessScorecard data={since('same')} mode="expert" />)
      expect(screen.queryByTestId('gr-since-run')).toBeNull()
      cleanup()
      render(<GridReadinessScorecard data={{ ...DATA, profile: { ...DATA.profile, since_run: null } }} mode="guided" />)
      expect(screen.queryByTestId('gr-since-run')).toBeNull()
    })
  })

  it('shows each verdict as a word, the assumed badge and the profile by name', () => {
    render(<GridReadinessScorecard data={DATA} mode="expert" />)
    expect(screen.getByTestId('gr-profile').textContent).toBe('EU RfG and DCC')
    const ramp = screen.getByTestId('gr-row-ramp_rate')
    expect(within(ramp).getByTestId('gr-verdict').textContent).toContain('Fail')
    expect(within(ramp).getByTestId('gr-assumed')).toBeTruthy()
    expect(ramp.textContent).toContain('4\u00A0MW/min')
    expect(ramp.textContent).toContain('1404\u00A0MW/min')
    expect(screen.getByText('Advisory: nothing here blocks Run.')).toBeTruthy()
    // grouped by the flow's section labels
    expect(screen.getByTestId('gr-group-connection').textContent).toContain('Connection & grid')
    expect(screen.getByTestId('gr-group-scenarios').textContent).toContain('Scenarios & optimisation')
  })

  it('an unknown row says first what is missing', () => {
    render(<GridReadinessScorecard data={DATA} mode="expert" />)
    expect(within(screen.getByTestId('gr-row-lole')).getByTestId('gr-missing').textContent)
      .toContain('no reliability study')
  })

  it('collapses the dynamic requirements into one closed group', async () => {
    const user = userEvent.setup()
    render(<GridReadinessScorecard data={DATA} mode="expert" />)
    const group = screen.getByTestId('gr-group-dynamic')
    expect(group.textContent).toContain('Needs a dynamic (EMT) study')
    expect(screen.queryByTestId('gr-row-dynamic:frt')).toBeNull()
    await user.click(within(group).getByRole('button', { expanded: false }))
    expect(screen.getByTestId('gr-row-dynamic:frt')).toBeTruthy()
  })

  it('Expert: "Go to field" jumps to the row target', async () => {
    const user = userEvent.setup()
    const onJump = vi.fn()
    render(<GridReadinessScorecard data={DATA} mode="expert" onJump={onJump} />)
    await user.click(screen.getByTestId('gr-jump-ramp_rate'))
    expect(onJump).toHaveBeenCalledWith('Link', 'grid_import')
    expect(screen.queryByTestId('gr-jump-reactive_range')).toBeNull()   // no entity to open
    expect(screen.queryByTestId('gr-ask-ramp_rate')).toBeNull()
  })

  it('Guided: no jump; Ask prefills the assistant and the detail names the Expert field', async () => {
    const user = userEvent.setup()
    render(<GridReadinessScorecard data={DATA} mode="guided"
      fieldWords={withLedgerWords([{ field: 'eh_sk_mva', label: 'Fault level at the connection point' }])} />)
    expect(screen.queryByTestId('gr-jump-ramp_rate')).toBeNull()
    await user.click(screen.getByTestId('gr-ask-scr'))
    expect(useChatStore.getState().composerSeed).toContain('Short-circuit ratio at the connection point')
    expect(useChatStore.getState().composerSeed).not.toContain('can you do it for me')
    await user.click(screen.getByTestId('gr-ask-lole'))
    expect(useChatStore.getState().composerSeed)
      .toContain('It is not known yet (no reliability study for this project in this session)')
    await user.click(screen.getByTestId('gr-more-scr'))
    expect(screen.getByTestId('gr-editable-scr').textContent)
      .toBe('Editable in Expert: Connection & grid › grid › Fault level at the connection point')
    // a ledger item that is not yet an Expert field gets no such line
    await user.click(screen.getByTestId('gr-more-ramp_rate'))
    expect(screen.queryByTestId('gr-editable-ramp_rate')).toBeNull()
  })

  it('Guided without an assistant: Ask is disabled, the row stays readable', () => {
    readiness.ready = false
    render(<GridReadinessScorecard data={DATA} mode="guided" />)
    const btn = screen.getByTestId('gr-ask-scr') as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    expect(btn.title).toContain('not set up')
    expect(screen.getByTestId('gr-row-scr').textContent).toContain('Short-circuit ratio')
  })

  it('keeps the open rows and groups across a remount', async () => {
    const user = userEvent.setup()
    const { unmount } = render(<GridReadinessScorecard data={DATA} mode="expert" />)
    await user.click(screen.getByTestId('gr-more-scr'))
    unmount()
    render(<GridReadinessScorecard data={DATA} mode="expert" />)
    expect(screen.getByTestId('gr-detail-scr')).toBeTruthy()
  })

  it('names each row button for a screen reader, and keeps open rows per mode', async () => {
    const user = userEvent.setup()
    const { unmount } = render(<GridReadinessScorecard data={DATA} mode="guided" />)
    expect(screen.getByRole('button', { name: 'Ask the assistant about Short-circuit ratio at the connection point' }))
      .toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Show the source of Short-circuit ratio at the connection point' }))
    expect(screen.getByTestId('gr-detail-scr')).toBeTruthy()
    unmount()
    render(<GridReadinessScorecard data={DATA} mode="expert" />)
    expect(screen.queryByTestId('gr-detail-scr')).toBeNull()       // Expert keeps its own state
  })

  it('words the summary per mode', () => {
    expect(summaryText(DATA.count, 'expert')).toBe('2 red flags · 2 unknown · 3 assumed · grid checks fill in after the run')
    expect(summaryText(DATA.count, 'guided')).toBe('2 things to look at · 2 not yet known · grid checks fill in after the run')
  })

  // DC 03: the value after the battery/UPS sits beside the before-mitigation verdict.
  const AFTER: GridReadiness = {
    ...DATA,
    summary: { ...DATA.summary, pass_after_mitigation: 1 },
    count: countFixture({ text: { headline: 'h', guided: '2 things to look at · 2 not yet known · 1 pass with the battery or UPS · grid checks fill in after the run',
      expert: '2 red flags · 2 unknown · 3 assumed · 1 pass with the battery or UPS · grid checks fill in after the run' } }),
    rows: DATA.rows.map(r => r.id === 'ramp_rate'
      ? { ...r, after_battery: { value: 4, verdict: 'pass' as const, rule: {}, units: ['ups_battery'],
          note: 'the UPS covers the 23.4 MW step' } }
      : r),
  }

  it('shows the after-battery value under the row, the row verdict unchanged', async () => {
    const user = userEvent.setup()
    render(<GridReadinessScorecard data={AFTER} mode="expert" />)
    const line = screen.getByTestId('gr-after-ramp_rate')
    expect(line.textContent).toContain("After battery “UPS battery”: 4\u00A0MW/min")
    expect(line.querySelector('[data-testid="gr-after-verdict"]')?.getAttribute('data-verdict')).toBe('pass')
    expect(line.textContent).toContain('Pass')
    expect(screen.getByTestId('gr-row-ramp_rate').querySelector('[data-testid="gr-verdict"]')
      ?.getAttribute('data-verdict')).toBe('fail')
    expect(screen.queryByTestId('gr-after-scr')).toBeNull()
    await user.click(screen.getByTestId('gr-more-ramp_rate'))
    expect(screen.getByTestId('gr-after-note-ramp_rate').textContent).toContain('covers the 23.4 MW step')
  })

  it('names several units together, and an unknown after-value is never a pass', () => {
    const data: GridReadiness = { ...AFTER, rows: AFTER.rows.map(r => r.id === 'ramp_rate'
      ? { ...r, after_battery: { ...r.after_battery!, value: null, verdict: 'unknown' as const,
          units: ['a', 'b'] } } : r) }
    render(<GridReadinessScorecard data={data} mode="expert" />)
    expect(screen.getByTestId('gr-after-ramp_rate').textContent)
      .toBe('After battery/UPS: not known yet (run the study)')
  })

  it('Guided: the Ask carries the after value, and the summary counts it', async () => {
    const user = userEvent.setup()
    render(<GridReadinessScorecard data={AFTER} mode="guided" />)
    await user.click(screen.getByTestId('gr-ask-ramp_rate'))
    expect(useChatStore.getState().composerSeed)
      .toContain("After battery “UPS battery” it reads 4\u00A0MW/min (pass): explain that number too.")
    expect(summaryText(AFTER.count, 'expert')).toBe('2 red flags · 2 unknown · 3 assumed · 1 pass with the battery or UPS · grid checks fill in after the run')
    expect(summaryText(AFTER.count, 'guided'))
      .toBe('2 things to look at · 2 not yet known · 1 pass with the battery or UPS · grid checks fill in after the run')
  })

  // DC 03 slice 5: each unit's assumed latency, its name a link to the asset.
  const UPS_UNIT = { unit: 'ups_battery', kind: 'ups', latency_s: null, walk_in_s: 15,
    basis: 'UPS, walks in over 15 s',
    target: target('assets', 'StorageUnit', 'ups_battery', null) }
  const LAT: GridReadiness = { ...AFTER, rows: AFTER.rows.map(r => r.id === 'ramp_rate'
    ? { ...r, after_battery: { ...r.after_battery!, unit_detail: [UPS_UNIT] } } : r) }

  it('names a single UPS as a UPS and links it from its latency line', async () => {
    const user = userEvent.setup()
    const onJump = vi.fn()
    render(<GridReadinessScorecard data={LAT} mode="expert" onJump={onJump} />)
    expect(screen.getByTestId('gr-after-ramp_rate').textContent).toContain("After the UPS battery: 4\u00A0MW/min")
    await user.click(screen.getByTestId('gr-more-ramp_rate'))
    expect(screen.getByTestId('gr-latency-ramp_rate').textContent)
      .toBe("'ups_battery' walks in over 15 s (UPS, assumed)")
    await user.click(screen.getByTestId('gr-latency-unit-ups_battery'))
    expect(onJump).toHaveBeenCalledWith('StorageUnit', 'ups_battery')
  })

  it('lists several units in one line', async () => {
    const user = userEvent.setup()
    const data: GridReadiness = { ...LAT, rows: LAT.rows.map(r => r.id === 'ramp_rate'
      ? { ...r, after_battery: { ...r.after_battery!, units: ['bess_1', 'ups_battery'], unit_detail: [
        { unit: 'bess_1', kind: 'bess', latency_s: 0.02, basis: 'grid forming',
          target: target('assets', 'StorageUnit', 'bess_1', null) }, UPS_UNIT] } } : r) }
    render(<GridReadinessScorecard data={data} mode="expert" />)
    expect(screen.getByTestId('gr-after-ramp_rate').textContent).toContain('After batteries/UPS')
    await user.click(screen.getByTestId('gr-more-ramp_rate'))
    expect(screen.getByTestId('gr-latency-ramp_rate').textContent)
      .toBe("'bess_1' 0.02 s (grid forming), 'ups_battery' walks in over 15 s (UPS); all assumed")
  })

  it('the harmonic row (issue 17) shows its verdict and names the unit field Expert edits', async () => {
    const user = userEvent.setup()
    const harmonic = row({ id: 'harmonic_distortion', verdict: 'warn', section: 'assets', limit: 3, unit: '% THD',
      requirement: "Harmonic voltage distortion at the PoC from the site's drives and heaters",
      project_value: 3.21, note: 'demo default spectrum for compressor (no vendor spectrum entered)',
      target: target('assets', 'Link', 'compressor', 'harmonic_spectrum'),
      harmonics: { sk_mva: 1400, thd_pct: 3.21, worst_order: 5, worst_u_h_pct: 2.14, failing_orders: [5],
        no_input_units: [], demo_spectrum_units: ['compressor'] } })
    render(<GridReadinessScorecard data={{ ...DATA, rows: [harmonic] }} mode="guided" />)
    await user.click(screen.getByTestId('gr-more-harmonic_distortion'))
    expect(screen.getByTestId('gr-editable-harmonic_distortion').textContent)
      .toBe('Editable in Expert: Assets & sizing › compressor › Harmonic spectrum')
  })

  it('the flicker row (issue 17) shows its verdict and names the unit field Expert edits', async () => {
    const user = userEvent.setup()
    const flicker = row({ id: 'flicker', verdict: 'unknown', section: 'assets', limit: 0.8, unit: 'Pst',
      requirement: "Flicker severity at the PoC from the site's stepping loads", project_value: null,
      note: 'heater: Largest power step is not set', target: target('assets', 'Link', 'heater', 'flicker_step_mva'),
      flicker: { sk_mva: 1000, pst: null, plt: null, pst_limit: 0.8, plt_limit: 0.6, no_input_units: ['heater'],
        outside_range_units: [] } })
    render(<GridReadinessScorecard data={{ ...DATA, rows: [flicker] }} mode="guided" />)
    await user.click(screen.getByTestId('gr-more-flicker'))
    expect(screen.getByTestId('gr-editable-flicker').textContent)
      .toBe('Editable in Expert: Assets & sizing › heater › Largest power step')
  })
})

describe('the P–V/Q–V rows (study harness 18)', () => {
  const vs = (excluded?: GridReadiness['excluded']): GridReadiness => ({ ...DATA, excluded, rows: [
    ...DATA.rows,
    row({ id: 'voltage_stability_pv', requirement: 'Voltage stability margin (P–V)', limit: 5,
      unit: '% of planned load', project_value: 812.4, verdict: 'pass', project_value_is_lower_bound: true }),
    row({ id: 'voltage_stability_qv', requirement: 'Voltage stability margin (Q–V)', limit: 0,
      unit: 'Mvar', project_value: 120, verdict: 'pass' }),
  ] })

  it('shows a lower bound as "≥ x" and a found margin as it is', () => {
    render(<GridReadinessScorecard data={vs()} mode="expert" />)
    expect(screen.getByTestId('gr-row-voltage_stability_pv').textContent).toContain('Project:\u00A0≥\u00A0812.4\u00A0% of planned load')
    expect(screen.getByTestId('gr-row-voltage_stability_qv').textContent).toContain('Project:\u00A0120\u00A0Mvar')
    expect(screen.queryByTestId('gr-excluded')).toBeNull()
  })

  it.each(['expert', 'guided'] as const)('lists the rows that do not apply with their reason, without a verdict (%s)',
    mode => {
      const reason = 'off-grid, so there is no grid connection to check'
      const data = { ...DATA, excluded: [
        { id: 'voltage_stability_pv', requirement: 'Voltage stability margin (P–V)', reason },
        { id: 'voltage_stability_qv', requirement: 'Voltage stability margin (Q–V)', reason }] }
      render(<GridReadinessScorecard data={data} mode={mode} />)
      const box = screen.getByTestId('gr-excluded')
      expect(within(box).getByText('Not applicable to this project')).toBeTruthy()
      expect(screen.getByTestId('gr-excluded-voltage_stability_pv').textContent)
        .toBe(`Voltage stability margin (P–V): ${reason}`)
      expect(screen.getByTestId('gr-excluded-voltage_stability_qv').textContent).toContain(reason)
      expect(screen.queryByTestId('gr-row-voltage_stability_pv')).toBeNull()
    })
})

describe('fmt', () => {
  it('joins a value and its unit with a non-breaking space, so Guided never breaks them apart', () => {
    expect(fmt(4.95, '% of positive sequence')).toBe('4.95 % of positive sequence')
    expect(fmt(4, 'MW/min')).toBe('4 MW/min')
    expect(fmt(4, null)).toBe('4')
    expect(fmt({ lole_h_per_year: 2.5, horizon_years: 10 } as never, null)).toBe('2.5 h/yr over 10 years')
    // DC COH 03: a period count summed from snapshot weights prints whole.
    expect(fmt({ lole_h_per_year: 0, horizon_years: 4.000000000000004 } as never, null)).toBe('0 h/yr over 4 years')
    expect(fmt({ lole_h_per_year: 0, horizon_years: 1 } as never, null)).toBe('0 h/yr over 1 year')
    expect(fmt({ lole_h_per_year: 0 } as never, null)).toBe('0 h/yr')
  })
})
