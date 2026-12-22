// Guided-mode spec §5.3 (Site): readiness in words — grid connection, the
// load that must stay on, grid strength, outage data — each gap with a fix
// that hands a §5.7 request to the assistant; the one choice is the site type.
// P24-BE gate N4: on an off-grid site the (normally open) tie is not
// presented as a grid connection gap or as missing outage data.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi } from '../../../api/simulation'
import { useChatStore } from '../../../store/chatStore'
import { useUIStore } from '../../../store/uiStore'
import { HUB_DESIGN_INITIAL, useHubDesignStore } from '../hubDesignStore'
import { siteFixText } from '../delegate'
import { DC_TEMPLATE, MG_TEMPLATE, SITE_TEMPLATE, readiness } from '../testFixtures'
import { goal } from '../../../test/fixtures/reliabilityGoal'
import { SiteCard, foldedNames } from './SiteCard'
import { nk } from '../../../utils/queryKeys'
import { campusApi, type GridReadiness } from '../../../api/campusElectrical'
import { networkApi } from '../../../api/network'
import { useScorecardOpen } from '../../../components/gridReadiness/GridReadinessScorecard'
import { countFixture } from '../../../components/gridReadiness/countFixture'

vi.mock('../../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: vi.fn(), getEhReadiness: vi.fn(), getEhTemplate: vi.fn(),
      getFmeaModes: vi.fn(),
    },
    simulationApi: { ...actual.simulationApi, updateSolverConfig: vi.fn() },
  }
})

// The site type is the stored reliability goal's (W3b-R).
const getReliabilityGoal = vi.fn()
// A staged site's schedule (template-e2e 02b), as the flow's connection row reads it; none by default.
const flowRow = vi.hoisted(() => ({ energization: undefined as unknown }))
vi.mock('../../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getLinks: vi.fn().mockResolvedValue([]) } }
})
vi.mock('../../../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/flow')>()
  // The connection limit the server reads from the network (template-e2e 02): the template's 40 MW.
  return { ...actual, getReliabilityGoal: (...a: unknown[]) => getReliabilityGoal(...a),
    getProjectFlow: async () => ({ run_ready: true, notes: [],
      sections: [{ section: 'connection', connection_limit: { mw: 40, refusal: null, links: ['grid_import'] },
        energization: flowRow.energization }] }) }
})

vi.mock('../../../api/campusElectrical', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, gridReadiness: vi.fn() } }
})

beforeEach(() => {
  // No scorecard unless a test gives one: the rows above stay as they were.
  vi.mocked(campusApi.gridReadiness).mockRejectedValue(new Error('no network'))
  useScorecardOpen.setState({ open: {} })
  useUIStore.setState({ currentProject: 'Demo', assistantDockOpen: false })
  useChatStore.setState({ composerSeed: null, requestQueue: [], lastRequest: null })
  useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project: 'Demo', ready: true, step: 'site' })
  getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'template'] }))
  vi.mocked(simulationApi.updateSolverConfig).mockResolvedValue({} as never)
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(DC_TEMPLATE)
  vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness())
  vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: null } as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><SiteCard /></QueryClientProvider>)
  return userEvent.setup()
}

const text = (id: string) => screen.getByTestId(id).textContent ?? ''

describe('SiteCard rows', () => {
  it('four rows from the readiness body, no fix buttons when nothing is missing', async () => {
    mount()
    await screen.findByTestId('hub-site-grid')
    // Plain names, never the raw ids (UX S6, G1).
    expect(text('hub-site-grid')).toContain('Grid import (40 MW)')
    expect(text('hub-site-critical')).toContain('IT bus')
    expect(text('hub-site-grid')).not.toContain('grid_import')
    expect(text('hub-site-critical')).not.toContain('it_bus')
    // A colon, not an em dash, between the bus and what it means (UX 2 on #1688).
    expect(text('hub-site-critical')).toContain('IT bus: everything on this bus keeps power')
    expect(text('hub-site-strength')).toContain('data present')
    expect(text('hub-site-outage')).toContain('9 units')
    for (const k of ['grid', 'critical', 'strength', 'outage']) {
      expect(screen.queryByTestId(`hub-site-fix-${k}`)).toBeNull()
    }
    // the readiness call carries the template's recommended overrides
    expect(resultsApi.getEhReadiness).toHaveBeenCalledWith('weak_flexible', undefined, undefined,
      { stages: undefined, pack_overrides: { import_p_nom_mw: 40 } })
  })

  it('a connection energized in steps shows what is firm until it is', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      import: { rule: 'eh_role', links: ['grid_import'], applied: true },
      import_p_nom_mw: 40, import_firm_mw: 20,
    }))
    mount()
    await waitFor(() => expect(text('hub-site-grid')).toContain('20 MW until fully energized'))
    expect(text('hub-site-grid')).toContain('40 MW')
  })

  it('names the period of the smallest import, and a size the run has not decided yet', async () => {
    const grid = { import: { rule: 'eh_role', links: ['grid_import'], applied: true }, import_p_nom_mw: 40 }
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      ...grid, import_firm_mw: 20, import_firm_period: '2027' }))
    mount()
    await waitFor(() => expect(text('hub-site-grid')).toContain('20 MW in 2027, until fully energized'))
    cleanup()
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      ...grid, import_firm_mw: null, import_unsized: ['grid_import'] }))
    mount()
    await waitFor(() => expect(text('hub-site-grid')).toContain('Its size is not known yet: the run decides it'))
  })

  it('each gap has a fix button with its §5.7 request', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      import: { rule: 'eh_role', links: [], applied: false },
      import_p_nom_mw: null,
      critical_buses: [],
      scr: { status: 'not_established', note: 'no eh_sk_mva on the PoC bus', min_scr: null },
      outage_units: { count: 5, by_class: { Generator: 3, Link: 0, StorageUnit: 2 },
        missing: [{ class: 'Generator', name: 'g1' }, { class: 'Link', name: 'grid_import' }] },
    }))
    const user = mount()
    await screen.findByTestId('hub-site-fix-grid')
    expect(text('hub-site-strength')).toContain('no eh_sk_mva on the PoC bus')
    expect(text('hub-site-outage')).toContain('2 without')
    const cases: [string, string][] = [
      ['grid', siteFixText('grid')], ['critical', siteFixText('critical')],
      ['strength', siteFixText('strength')], ['outage', siteFixText('outage', 2)],
    ]
    // P25 (§5.7): a fix button SENDS its request (queued for ChatPanel).
    for (const [k, want] of cases) {
      useChatStore.setState({ composerSeed: null, requestQueue: [] })
      useUIStore.setState({ assistantDockOpen: false })
      await user.click(screen.getByTestId(`hub-site-fix-${k}`))
      expect(useChatStore.getState().requestQueue.map(r => r.text)).toEqual([want])
      expect(useChatStore.getState().composerSeed).toBeNull()
      expect(useUIStore.getState().assistantDockOpen).toBe(true)
    }
  })

  it('no battery-role row when the network uses no roles', async () => {
    mount()
    await screen.findByTestId('hub-site-outage')
    expect(screen.queryByTestId('hub-site-bess_role')).toBeNull()
  })

  it('battery roles: one sentence per role, plain names, no fix when every battery has one (DC 04)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      bess_roles: { units: { ups_battery: 'load_side', bess_new: 'generation_side',
        bess_smoothing_new: 'load_side' }, missing: [], flagged: [] } }))
    mount()
    await screen.findByTestId('hub-site-bess_role')
    expect(text('hub-site-bess_role')).toContain(
      'Load side: UPS battery, BESS smoothing new. They smooth the load and ride through outages.')
    expect(text('hub-site-bess_role')).toContain('Generation side: BESS new. It shifts energy and holds reserve.')
    expect(text('hub-site-bess_role')).not.toContain('bess_new')
    expect(text('hub-site-bess_role')).not.toContain('—')
    expect(screen.queryByTestId('hub-site-fix-bess_role')).toBeNull()
    expect(screen.queryByTestId('hub-site-open-bess_role')).toBeNull()
  })

  it('a battery with no role is a gap: the assistant fix and a link to its own role field (DC 04)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      bess_roles: { units: { ups_battery: 'load_side', added_bess: null }, missing: ['added_bess'], flagged: [] } }))
    const user = mount()
    await screen.findByTestId('hub-site-fix-bess_role')
    expect(text('hub-site-bess_role')).toContain(
      '1 battery without a role: Added BESS. The study treats it as generation side until a role is set.')
    await user.click(screen.getByTestId('hub-site-fix-bess_role'))
    expect(useChatStore.getState().requestQueue.map(r => r.text)).toEqual([siteFixText('bess_role', 1)])
    expect(siteFixText('bess_role', 1)).not.toContain('eh_bess_role')
    expect(siteFixText('bess_role', 1)).toContain('Load side (smoothing, ride-through); Generation side')
    expect(screen.getByTestId('hub-site-open-bess_role').textContent).toBe('Set role ›')
  })

  it('a smoothing-tier store with no role reads as load side, as the study counts it (DC 73b)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      bess_roles: { units: { added_bess: null, tier_bess: null }, missing: ['added_bess', 'tier_bess'],
        flagged: [], derived: ['tier_bess'] } }))
    mount()
    await screen.findByTestId('hub-site-fix-bess_role')
    const row = text('hub-site-bess_role')
    expect(row).toContain(
      '1 battery without a role: Added BESS. The study treats it as generation side until a role is set.')
    expect(row).toContain('1 battery without a role: Tier BESS. '
      + 'It smooths the load, so the study treats it as load side until a role is set.')
    expect(row).not.toMatch(/Tier BESS[^.]*\. The study treats it as generation side/)
    expect(screen.getByTestId('hub-site-open-bess_role').textContent).toBe('Set roles ›')
  })

  it('several smoothing-tier stores with no role read as load side in the plural (DC 73b)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      bess_roles: { units: { tier_a: null, tier_b: null }, missing: ['tier_a', 'tier_b'], flagged: [],
        derived: ['tier_a', 'tier_b'] } }))
    mount()
    await screen.findByTestId('hub-site-fix-bess_role')
    expect(text('hub-site-bess_role')).toContain(
      '2 batteries without a role: Tier a, Tier b. They smooth the load, so the study treats them as load side '
      + 'until a role is set.')
    expect(text('hub-site-bess_role')).not.toContain('generation side')
  })

  it('a store whose role contradicts its smoothing flag is a gap, never shown as set (DC 73d)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      bess_roles: { units: { ups_battery: 'load_side', tier_bess: null }, missing: ['tier_bess'], flagged: [],
        contradicted: ['tier_bess'] } }))
    mount()
    await screen.findByTestId('hub-site-fix-bess_role')
    const row = text('hub-site-bess_role')
    expect(row).toContain('1 battery with a conflicting role: Tier BESS. It smooths the load, but its role does '
      + 'not, so the study stops until the role is changed.')
    expect(row).toContain('Load side: UPS battery.')
    expect(row).not.toContain('Generation side: Tier BESS')
    expect(row).not.toContain('without a role')
    expect(screen.getByTestId('hub-site-open-bess_role').textContent).toBe('Set role ›')
  })

  it('several contradicted stores read in the plural (DC 73d)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      bess_roles: { units: { tier_a: null, tier_b: null }, missing: ['tier_a', 'tier_b'], flagged: [],
        contradicted: ['tier_a', 'tier_b'] } }))
    mount()
    await screen.findByTestId('hub-site-fix-bess_role')
    const row = text('hub-site-bess_role')
    expect(row).toContain('2 batteries with conflicting roles: Tier a, Tier b. They smooth the load, but their roles '
      + 'do not, so the study stops until the roles are changed.')
    expect(row).not.toMatch(/Generation side|Load side|without a role/)
    expect(screen.getByTestId('hub-site-open-bess_role').textContent).toBe('Set roles ›')
  })

  it('folds a long list of names after five', () => {
    expect(foldedNames(['b1', 'b2', 'b3', 'b4', 'b5', 'b6', 'b7'])).toBe('B1, B2, B3, B4, B5 (2 more)')
    expect(foldedNames(['ups_battery'])).toBe('UPS battery')
  })

  it('grid strength waiting on the solve says it fills in after the run, with no fix button (coherence 07, S7)', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      scr: { status: 'not_established', min_scr: 3,
        note: 'Grid strength not confirmed: at grid, UPS battery is not sized yet. This fills in after the run.' } }))
    mount()
    await waitFor(() => expect(text('hub-site-strength')).toContain('final after the run, which sizes the new inverters'))
    expect(screen.queryByTestId('hub-site-fix-strength')).toBeNull()
  })

  it('a strong-grid site does not need grid-strength data', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['strong_grid', 'stored'] }))
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      archetype: 'strong_grid', scr: { status: 'not_required', note: null, min_scr: null } }))
    mount()
    await screen.findByTestId('hub-site-strength')
    await waitFor(() => expect(text('hub-site-strength')).toContain('not needed'))
    expect(screen.queryByTestId('hub-site-fix-strength')).toBeNull()
  })

  it('off-grid: the open tie is not a grid connection and not missing outage data (N4)', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['off_grid', 'template'] }))
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(MG_TEMPLATE)
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      archetype: 'off_grid',
      import: { rule: 'eh_role', links: ['subsea_tie'], applied: true },
      import_p_nom_mw: 20,
      critical_buses: ['hospital'],
      scr: { status: 'not_required', note: null, min_scr: null },
      outage_units: { count: 7, by_class: { Generator: 4, Link: 1, StorageUnit: 2 },
        missing: [{ class: 'Link', name: 'subsea_tie' }] },
    }))
    mount()
    await screen.findByTestId('hub-site-grid')
    await waitFor(() => expect(text('hub-site-grid')).toContain('island'))
    expect(text('hub-site-grid')).not.toContain('20 MW')
    expect(text('hub-site-outage')).toContain('7 units')
    expect(text('hub-site-outage')).not.toMatch(/without/)
    expect(screen.queryByTestId('hub-site-fix-grid')).toBeNull()
    expect(screen.queryByTestId('hub-site-fix-outage')).toBeNull()
  })

  it('site type select saves only the site type and refetches readiness for the new type', async () => {
    const user = mount()
    await screen.findByTestId('hub-site-grid')
    expect(screen.getByTestId('hub-site-type-source').textContent).toMatch(/template's choice/)
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['strong_grid', 'stored'] }))
    await user.selectOptions(screen.getByTestId('hub-site-type'), 'strong_grid')
    await waitFor(() => expect(simulationApi.updateSolverConfig).toHaveBeenCalledTimes(1))
    expect(vi.mocked(simulationApi.updateSolverConfig).mock.calls[0][0]).toEqual({ site_archetype: 'strong_grid' })
    await waitFor(() => expect(resultsApi.getEhReadiness).toHaveBeenCalledWith(
      'strong_grid', undefined, undefined, { stages: undefined, pack_overrides: undefined }))
  })

  it('readiness is paused while a study runs', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running' })
    mount()
    await screen.findByTestId('hub-site-paused')
    expect(screen.getByTestId('hub-site-readiness')).toBeTruthy()
    expect(resultsApi.getEhReadiness).not.toHaveBeenCalled()
  })
})

// P26 walkthrough: after reading the Site card a first-time user had no
// forward button — only the numbered rail. "Next: Goal" moves the rail there,
// as a manual move (like a rail click).
describe('SiteCard connection limit on a staged site (template-e2e 02b)', () => {
  beforeEach(() => {
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'grid_import', eh_role: 'grid_import', p_nom: 35 }] as never)
    flowRow.energization = [{ link: 'grid_import', by_period: { '2035': { min: 30, max: 40 }, '2027': 15 } }]
  })
  afterEach(() => {
    flowRow.energization = undefined; vi.mocked(networkApi.getLinks).mockResolvedValue([])
    useUIStore.setState({ readOnly: false, readOnlyReason: 'writable' })
  })

  it('reads the limit per period in order, with an Edit into the drawer', async () => {
    mount()
    await waitFor(() => expect(text('hub-site-connection-limit-2027')).toBe('2027: 15'))
    expect(text('hub-site-connection-limit-2035')).toBe('2035: varies 30–40')
    // exactly one row per period, and the energization schedule is not a second line
    expect(screen.getAllByTestId(/^hub-site-connection-limit-\d{4}$/)).toHaveLength(2)
    expect(screen.queryByText(/Energization schedule/)).toBeNull()
    expect(text('hub-site-connection-limit')).toMatch(/^✓Connection limit \(MW\):/)
    expect(screen.getByTestId('hub-site-connection-limit-edit')).toBeTruthy()
  })

  it('has no Edit while the project is read-only', async () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'locked-by-user' })
    mount()
    await waitFor(() => expect(text('hub-site-connection-limit-2027')).toBe('2027: 15'))
    expect(screen.queryByTestId('hub-site-connection-limit-edit')).toBeNull()
  })
})

describe('SiteCard next step', () => {
  it('"Next: Goal" moves the rail to Goal as a user move', async () => {
    const user = mount()
    await screen.findByTestId('hub-site-grid')
    const next = screen.getByTestId('hub-next-site')
    expect(next.textContent).toContain('Next: Goal')
    await user.click(next)
    expect(useHubDesignStore.getState().step).toBe('goal')
    expect(useHubDesignStore.getState().userMovedRail).toBe(true)
  })
})

// template-e2e 59 (2), UX: the risk check runs on a copy of the network, so
// the Site card no longer waits for it (the A1-FE gate is retired): its fix
// buttons stay enabled and there is no note, whatever the sweep is doing.
describe('SiteCard while a risk check runs (gate retired)', () => {
  it('keeps the fix buttons and the footer enabled while a sweep runs', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(readiness({
      import: { rule: 'eh_role', links: [], applied: false }, import_p_nom_mw: null,
    }))
    vi.mocked(resultsApi.getFmeaModes).mockResolvedValue({ per_mode: [], sweep_status: 'running' } as never)
    mount()
    const fix = await screen.findByTestId('hub-site-fix-grid') as HTMLButtonElement
    expect(fix.disabled).toBe(false)
    expect((screen.getByTestId('hub-delegate-site') as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByTestId('hub-live-study-note')).toBeNull()
  })
})

describe('SiteCard for a generic site (G2)', () => {
  beforeEach(() => { vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(SITE_TEMPLATE) })

  it('shows the load and connection schedule read-only, never asking for them again', async () => {
    mount()
    await screen.findByTestId('hub-site-schedule')
    expect(text('hub-site-kind')).toBe('Site type: Hospital')
    expect(text('hub-site-stage-2030')).toBe('203058')         // year | peak | available
    expect(text('hub-site-stage-2035')).toBe('2035610')
    expect(text('hub-site-connection')).toContain('Connection limit')
    expect(text('hub-site-connection')).toContain('10')
    expect(screen.getByTestId('hub-site-schedule').querySelectorAll('input')).toHaveLength(0)
    expect(text('hub-site-schedule')).toContain('power factor 0.98')
  })

  it('says the must-stay-on load as entered, not a bus name', async () => {
    mount()
    await screen.findByTestId('hub-site-critical')
    expect(text('hub-site-critical')).toContain('3 MW in 2035 · 50 % of peak')
  })

  it('"Start a new project from these values" says so, and seeds the Start form', async () => {
    const user = mount()
    const btn = await screen.findByTestId('hub-site-new-from-values')
    expect(btn.textContent).toBe('Start a new project from these values')
    await (await user).click(btn)
    const st = useHubDesignStore.getState()
    expect(st.step).toBe('start')
    expect(st.siteSeed?.params.connection_mw).toBe(10)
    expect(st.siteSeed?.entered).toEqual(SITE_TEMPLATE.entered)
  })

  it('an example template shows no schedule', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(DC_TEMPLATE)
    mount()
    await screen.findByTestId('hub-site-grid')
    expect(screen.queryByTestId('hub-site-schedule')).toBeNull()
  })
})

// Owner decision D1 (UX template audit): "Site type" is the generic template's
// category, so this control is "Grid connection"; the read-out row it would
// collide with is the "Connection point". Labels only — ids unchanged.
describe('SiteCard labels', () => {
  it('names the control Connection type, with strong / weak or limited / none', async () => {
    mount()
    await screen.findByTestId('hub-site-grid')
    const select = screen.getByTestId('hub-site-type') as HTMLSelectElement
    expect(screen.getByRole('combobox', { name: /Connection type/ })).toBe(select)
    expect(Array.from(select.options).map(o => [o.value, o.textContent])).toEqual([
      ['strong_grid', 'Strong: import whenever needed'],
      ['weak_flexible', 'Weak or limited'],
      ['off_grid', 'None: the site runs as an island'],
    ])
    expect(screen.queryByText('Site type')).toBeNull()
  })

  it('calls the read-out row the connection point, so no two labels say Grid connection', async () => {
    mount()
    await screen.findByTestId('hub-site-grid')
    expect(text('hub-site-grid')).toMatch(/Connection point:/)
    expect(screen.getAllByText('Grid connection')).toHaveLength(1)
  })
})

// DC grid readiness 02, PR B (UX review): the scorecard in Guided, collapsed
// under the Site rows, in plain words, with no jump out of Guided.
const SCORECARD: GridReadiness = {
  schema: 1, profile: { id: 'eu_rfg_dcc_ce', title: 'EU RfG and DCC', error: null },
  template_id: 'eh_datacenter', envelope: false, basis: 'advisory',
  summary: { pass: 1, warn: 0, fail: 0, unknown: 1, assumed: 2, red_flags: 0 },
  count: countFixture({ text: { guided: '0 things to look at · 1 not yet known' } }),
  rows: [
    { id: 'scr', requirement: 'Short-circuit ratio at the connection point', limit: 3, unit: 'SCR', source: 'rule',
      project_value: 8.3, verdict: 'pass', assumed: true, note: 'min SCR at grid', section: 'connection',
      target: { section: 'connection', panel: null, component: 'Bus', entity: 'grid', field: 'eh_sk_mva' } },
    { id: 'ramp_rate', requirement: 'Load ramp rate at the PoC', limit: 4, unit: 'MW/min', source: 'assumed',
      project_value: null, verdict: 'unknown', assumed: true, note: 'no AI-training load envelope',
      section: 'connection',
      target: { section: 'connection', panel: null, component: 'Link', entity: 'grid_import', field: 'connection_ramp' } },
  ],
}

describe('SiteCard grid readiness', () => {
  it('a collapsed plain-words summary that opens to the scorecard, with Ask and no jump', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue(SCORECARD)
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({ ...DC_TEMPLATE, ledger: [
      { item: 'fault_level', label: 'Fault level at the connection point', value: 250, unit: 'MVA', source: 'assumed',
        field: 'eh_sk_mva', entity: 'grid', component: 'Bus', section: 'connection', panel: null }] })
    const user = mount()
    const toggle = await screen.findByTestId('hub-site-grid-readiness-toggle')
    expect(toggle.textContent).toContain('Scorecard')
    expect(screen.getByTestId('gc-card-verdict').textContent).toContain('0 things to look at · 1 not yet known')
    expect(screen.queryByTestId('grid-readiness-scorecard')).toBeNull()
    await user.click(toggle)
    expect(screen.getByTestId('grid-readiness-scorecard')).toBeTruthy()
    expect(screen.queryByTestId('gr-jump-scr')).toBeNull()
    expect(screen.getByTestId('gr-ask-scr')).toBeTruthy()
    await user.click(screen.getByTestId('gr-more-scr'))
    expect(screen.getByTestId('gr-editable-scr').textContent)
      .toBe('Editable in Expert: Connection & grid › grid › Fault level at the connection point')
  })

  it('is paused while the study runs, like the Site rows', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue(SCORECARD)
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'running' })
    mount()
    await screen.findByTestId('hub-site-paused')
    expect(screen.queryByTestId('hub-site-grid-readiness')).toBeNull()
  })
})
