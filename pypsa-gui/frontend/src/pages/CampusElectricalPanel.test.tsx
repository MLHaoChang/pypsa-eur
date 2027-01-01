// CampusElectricalPanel (plan C6). The panel is thin: everything it shows is
// read from `GET /api/campus-electrical/{name}`, and every action is one
// request. These tests hold it to that:
// - the refusals render inline;
// - each button sends the right request;
// - each result table shows what the backend sent;
// - the "stale" warning appears when the backend says so.
import { criticalHourWords } from './criticalHourWords'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { parse } from 'yaml'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NOT_CALCULATED } from '../api/campusElectrical'
import type { CampusRunJob, CampusState, InfiniteValue, InvestmentRow, MilpJobRecord } from '../api/campusElectrical'
import CampusElectricalPanel from './campusTestParts'
import OnePart, { CampusResultsPanel as ResultsOnly, CampusStudyPanel as StudyOnly } from './CampusElectricalPanel'
import { useCampusRunNotice, useCampusSettingsDraft } from '../store/campusSettingsDraft'

const store = vi.hoisted(() => ({ currentProject: 'Hub A' as string | null, requestRunSolve: (() => {}) as () => void,
  requestProjectRun: (() => {}) as () => void,
  activeSlidePanel: null as string | null,
  panelSectionRequest: null as { panel: string; section: string } | null }))
vi.mock('../store/uiStore', () => ({
  // improvePrefill subscribes to the store at import (#1757).
  useUIStore: Object.assign((sel: (s: Record<string, unknown>) => unknown) =>
    sel({ currentProject: store.currentProject, requestRunSolve: () => store.requestRunSolve(),
          requestProjectRun: () => store.requestProjectRun(),
          setSlidePanel: (p: string | null) => { store.activeSlidePanel = p },
          panelSectionRequest: store.panelSectionRequest,
          clearPanelSectionRequest: () => { store.panelSectionRequest = null } }), { subscribe: () => () => {} }),
}))

const api = vi.hoisted(() => ({
  state: vi.fn(), draft: vi.fn(), save: vi.fn(), run: vi.fn(), gridCodes: vi.fn(),
  gridCodeSetting: vi.fn(), setGridCodeSetting: vi.fn(),
  library: vi.fn(), saveLibrary: vi.fn(), resetLibrary: vi.fn(),
  startMilp: vi.fn(), milpStatus: vi.fn(), cancelMilp: vi.fn(),
  island: vi.fn(), islandReport: vi.fn(), equipmentSchedule: vi.fn(),
}))
const queue = vi.hoisted(() => ({ abort: vi.fn() }))
vi.mock('../api/solveQueue', async () => {
  const real = await vi.importActual<typeof import('../api/solveQueue')>('../api/solveQueue')
  return { ...real, solveQueueApi: { ...real.solveQueueApi, abort: queue.abort } }
})

const commercial = vi.hoisted(() => ({ getCommercial: vi.fn() }))
vi.mock('../api/commercial', async () => {
  const real = await vi.importActual<typeof import('../api/commercial')>('../api/commercial')
  return { ...real, commercialApi: { ...real.commercialApi, getCommercial: commercial.getCommercial } }
})

vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const YAML = 'campus:\n  pcc: {bus: GRID}\n'
const PCC_TAPS = "PCC transformer taps held by the grid operator (at the campus file's position)"

const empty: CampusState = {
  campus_yaml: null, skipped: [], profiles: { eu_rfg_dcc_ce: 'EU RfG (2016/631) and DCC (2016/1388), Continental Europe' },
  settings: null, results: null, stale: false, hub_cost: null, hub_cost_reason: 'no study has run yet',
}

const sized = (): CampusState => ({
  ...empty,
  campus_yaml: YAML,
  skipped: ['storage unit bess_new: built at 0 MW'],
  settings: { k: 3, pf: 0.95, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: false,
              pcc_switchgear_by_operator: false, pcc_tap_control: 'campus' },
  results: {
    selection: [{ period: 2030, hour: 158, reasons: ['max_consumption_mw', 'max_trafo_SITE_TRANSFO_mw'] }],
    transformers: [{
      group: 'GRID_IMPORT', units: 1, unit_rating_mva: 50, max_s_intact_mva: 43.15, max_s_n1_mva: 0,
      required_unit_mva: 51.78, recommended_unit_mva: 63, adequate: false, worst_period: 2030, worst_hour: 158,
      unconverged_hours: 0, margin: 0.2, n_minus_1: false,
    }],
    compensation: [
      { direction: 'capacitive', required_mvar: 3.4, recommended_mvar: 5, worst_period: 2030, worst_hour: 112, margin: 0.2 },
      { direction: 'inductive', required_mvar: 0, recommended_mvar: 0, worst_period: null, worst_hour: null, margin: 0.2 },
    ],
    short_circuit: [{ period: 2030, bus: 'IT_BUS', vn_kv: 11, ikss_max_ka: 23.41, ip_max_ka: 41.65, ikss_min_ka: 7.12,
                      rated_ka: 25, rating_source: 'datasheet', adequate: true, detail: 'within' }],
    compliance: [
      { check: 'pcc_reactive', status_as_is: 'fail', status_with_measures: 'pass', value: 16.75, limit: 13.15,
        unit: 'Mvar', worst_period: 2030, worst_hour: 158, clause: 'study connection agreement: power factor 0.95',
        source: 'assumed', detail: 'compensation recommended: 5 Mvar capacitive, 0 Mvar inductive' },
      { check: 'pcc_voltage', status_as_is: 'pass', status_with_measures: 'not_rechecked', value: 1.0, limit: 0.9,
        unit: 'pu', worst_period: 2030, worst_hour: 0, clause: 'DCC Annex II (first table)', source: 'code', detail: 'x' },
    ],
    requirement: { q_limit_mvar: 13.15, clause: 'study connection agreement: power factor 0.95', source: 'assumed',
                   profile: 'eu_rfg_dcc_ce', pf: 0.95, p_ref_mw: 40, p_ref_from: 'peak |import| over every hour' },
    investment: null, cost: null, compliance_invested: null, history: null, unresolved: null, scope: null,
  },
})

// The site type heads the inputs (W3b-R): the stored reliability goal's.
const goalApi = vi.hoisted(() => ({ getReliabilityGoal: vi.fn() }))
vi.mock('../api/flow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/flow')>()),
  getReliabilityGoal: (...a: unknown[]) => goalApi.getReliabilityGoal(...a),
}))

const buy = (need: string, library_id: string, units: number): InvestmentRow => ({
  need, library_id, kind: 'transformer', units, length_km: null, invest_period: 2030, capex_eur: 1,
  opex_eur_per_a: 0, annualised_eur_per_a: 0, existing: false, status: 'chosen', reason: null,
  action: 'buy', purchase: 1, build_year: 2030,
})

function renderPanel(Panel: typeof CampusElectricalPanel = CampusElectricalPanel) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><Panel /></QueryClientProvider>)
}

beforeEach(() => {
  store.currentProject = 'Hub A'
  store.panelSectionRequest = null
  useCampusSettingsDraft.setState({ drafts: {} })
  useCampusRunNotice.setState({ notices: {} })
  vi.clearAllMocks()
  api.state.mockResolvedValue(empty)
  goalApi.getReliabilityGoal.mockResolvedValue({
    target_lole_h: { value: null, source: 'default' }, ens_cap_permyriad: { value: null, source: 'default' },
    mc_draws: { value: 500, source: 'default' }, site_archetype: { value: 'off_grid', source: 'stored' } })
  commercial.getCommercial.mockResolvedValue({ poc_link: 'grid_import' })
  api.gridCodes.mockResolvedValue({ shipped: {}, published: [], drafts: [], documents: [], extraction_available: false })
  api.gridCodeSetting.mockResolvedValue({ id: 'eu_rfg_dcc_ce', title: 'EU', source: 'default', missing: false, unreadable: null, process: null, trgc: false })
  api.milpStatus.mockResolvedValue(null)
  api.equipmentSchedule.mockResolvedValue({ rows: [], assumptions: [], missing: [], stale: false })
  api.library.mockResolvedValue({ yaml: 'discount_rate: {value: 0.07, source: assumed}\n', is_default: true })
})
afterEach(() => cleanup())

describe('CampusElectricalPanel', () => {
  it('says what to do without a project', () => {
    store.currentProject = null
    renderPanel(OnePart)
    expect(screen.getByText(/open a solved hub project/i)).toBeTruthy()
  })

  it('renders a project of another kind inline, not as an error toast', async () => {
    api.state.mockRejectedValue({ response: { status: 409, data: { detail: 'is a planning_dynamics project' } } })
    renderPanel(OnePart)
    expect(await screen.findByText(/for capacity-expansion \(hub\) projects/i)).toBeTruthy()
  })

  // Economics and Investment send the user here to set the site connection (audit #13):
  // the editor must not depend on the campus read.
  it('still shows the Site connection editor when the campus read says the project is of another kind', async () => {
    api.state.mockRejectedValue({ response: { status: 409, data: { detail: 'is a planning_dynamics project' } } })
    renderPanel(OnePart)
    expect(await screen.findByText(/for capacity-expansion \(hub\) projects/i)).toBeTruthy()
    expect(await screen.findByTestId('ic-site-connection')).toBeTruthy()
  })

  it('still shows the Site connection editor while the campus read fails or loads', async () => {
    api.state.mockRejectedValue(new Error('boom'))
    renderPanel(OnePart)
    expect(await screen.findByTestId('ic-site-connection')).toBeTruthy()
  })

  it('heads the inputs with the site type, the one Guided\'s Site card sets (W3b-R)', async () => {
    renderPanel(OnePart)
    const select = await screen.findByTestId('campus-site-type') as HTMLSelectElement
    await waitFor(() => expect(select.value).toBe('off_grid'))
    expect(goalApi.getReliabilityGoal).toHaveBeenCalledWith('Hub A')
    // above the Site connection editor: the top of the panel
    const site = await screen.findByTestId('ic-site-connection')
    expect(select.compareDocumentPosition(site) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('does not show the Site connection editor on the study part', async () => {
    renderPanel(StudyOnly)
    await screen.findByText(/Grid study|Study settings|Draft the campus file/i)
    expect(screen.queryByTestId('ic-site-connection')).toBeNull()
  })

  it('drafts the campus from the project, and shows a refusal inline', async () => {
    api.draft.mockRejectedValueOnce({ response: { status: 422, data: { detail: "Project 'Hub A' is not solved — solve it and save, then draft" } } })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Draft from project' }))
    // Guided has no header run button: the refusal is a state with the action (UX review N1).
    expect(await screen.findByTestId('campus-not-solved')).toBeTruthy()
    expect(screen.getByText('Not run yet')).toBeTruthy()
    // The fix starts the project's one run (C#04, C#19), never the plain Run request.
    const requestRunSolve = vi.fn()
    const requestProjectRun = vi.fn()
    store.requestRunSolve = requestRunSolve
    store.requestProjectRun = requestProjectRun
    await userEvent.click(screen.getByRole('button', { name: 'Run the solve' }))
    expect(requestProjectRun).toHaveBeenCalled()
    expect(requestRunSolve).not.toHaveBeenCalled()
    api.draft.mockResolvedValueOnce({ campus_yaml: YAML, skipped: [] })
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    await userEvent.click(screen.getByRole('button', { name: 'Draft from project' }))
    await waitFor(() => expect(api.draft).toHaveBeenLastCalledWith('Hub A', false))
    expect(await screen.findByTestId('campus-file-form')).toBeTruthy()
  })

  it('Form is off, with its reason in view, while the text has no campus description', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: 'campus: [unclosed' })
    renderPanel()
    expect(await screen.findByText(/no readable campus description yet\. Fix it in the Text view\./)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Form' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByLabelText('Campus file')).toBeTruthy()
  })

  it('saves the edited campus file and shows the field a refusal names', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.save.mockRejectedValueOnce({ response: { status: 422, data: { detail: 'pcc: sk_min_mva (9) is above sk_max_mva (5)' } } })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Text' }))
    const editor = await screen.findByLabelText('Campus file')
    await userEvent.type(editor, '# edited')
    await userEvent.click(screen.getByRole('button', { name: 'Save campus file' }))
    await waitFor(() => expect(api.save).toHaveBeenCalledWith('Hub A', `${YAML}# edited`))
    expect(await screen.findByText(/sk_min_mva/)).toBeTruthy()
  })

  it('edits the campus file as a form and saves it as YAML text', async () => {
    const rich = 'campus:\n  pcc:\n    bus: GRID # the grid bus\n    sk_min_mva: {value: 1500, source: datasheet}\n  units:\n    HALL: {kind: load, load_kind: {value: it, source: template}}\n'
    api.state.mockResolvedValue({ ...empty, campus_yaml: rich })
    api.save.mockResolvedValue({ campus_yaml: rich })
    renderPanel()
    const field = await screen.findByLabelText('Minimum short-circuit power (MVA)')
    await userEvent.clear(field)
    await userEvent.type(field, '1234')
    await userEvent.click(screen.getByRole('button', { name: 'Save campus file' }))
    await waitFor(() => expect(api.save).toHaveBeenCalled())
    const saved = String(api.save.mock.calls[0][1])
    expect(saved).toMatch(/value: 1234\b/)
    expect(saved).toMatch(/source: datasheet/)
    expect(saved).toContain('# the grid bus') // a form edit keeps the file's comments
    expect(saved).toContain('load_kind: { value: it, source: template }') // and does not take the draft's kind for the user's
  })

  it('a load kind the project supplies is no unsaved edit; only the load the user picks for is written', async () => {
    const loads = 'campus:\n  units:\n    HALL: {kind: load, pypsa_name: hall}\n    COOL: {kind: load, pypsa_name: cool}\n'
    api.state.mockResolvedValue({ ...empty, campus_yaml: loads, site_load_kinds: { hall: 'it', cool: 'cooling' } })
    api.save.mockResolvedValue({ campus_yaml: loads })
    renderPanel()
    const [hall] = await screen.findAllByLabelText('Load kind')
    expect(screen.getAllByText('from the project')).toHaveLength(2)
    expect((screen.getByRole('button', { name: 'Save campus file' }) as HTMLButtonElement).disabled).toBe(true)
    await userEvent.selectOptions(hall, 'Not stated')
    expect(screen.getAllByText('from the project')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'Save campus file' }))
    await waitFor(() => expect(api.save).toHaveBeenCalled())
    expect(parse(String(api.save.mock.calls[0][1])).campus.units).toEqual({
      HALL: { kind: 'load', pypsa_name: 'hall', load_kind: { value: 'not_stated', source: 'user' } },
      COOL: { kind: 'load', pypsa_name: 'cool' },
    })
  })

  it('drafting again asks before overwriting the edits', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.draft.mockResolvedValue({ campus_yaml: YAML, skipped: [] })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Draft again' }))
    expect(confirm).toHaveBeenCalled()
    await waitFor(() => expect(api.draft).toHaveBeenCalledWith('Hub A', true))
    confirm.mockRestore()
  })

  it('runs with the chosen settings', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.run.mockResolvedValue(sized())
    renderPanel()
    const pf = await screen.findByLabelText('Connection-agreement power factor')
    await userEvent.type(pf, '0.95')
    await userEvent.clear(screen.getByLabelText('Hours per criterion'))
    await userEvent.type(screen.getByLabelText('Hours per criterion'), '2')
    await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('Hub A', {
      k: 2, pf: 0.95, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true,
      invest: true, pcc_switchgear_by_operator: false, pcc_tap_control: 'campus', cable_derating: 0.8,
    }))
  })

  it('leaves the island report to Results › Control: the panel no longer reads it, a run only marks it out of date (I9b, W10 R3)', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.run.mockResolvedValue(sized())
    api.island.mockResolvedValue({ config: null, study: null })
    api.islandReport.mockResolvedValue({ caveat: '', tables: [], missing: [] })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Run study' }))
    await waitFor(() => expect(api.run).toHaveBeenCalledTimes(1))
    expect(api.islandReport).not.toHaveBeenCalled()
  })

  it('buys assets from the library by default, and sends the setting when it is switched off', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.run.mockResolvedValue(sized())
    renderPanel()
    const box = (await screen.findByLabelText('Buy assets from the library (least cost, AC-checked)')) as HTMLInputElement
    expect(box.checked).toBe(true)
    await userEvent.click(box)
    await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('Hub A', expect.objectContaining({ invest: false })))
  })

  it('takes 80 % of a library cable\'s rated current unless the user types another share', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.run.mockResolvedValue(sized())
    renderPanel()
    const share = (await screen.findByLabelText('Usable cable current (% of rated)')) as HTMLInputElement
    expect(share.value).toBe('80')
    await userEvent.clear(share)
    await userEvent.type(share, '72.5')
    await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('Hub A', expect.objectContaining({ cable_derating: 0.725 })))
  })

  it.each(['0', '', '120', 'abc'])('does not start a run with "%s" as the usable cable current, and says why at the field', async typed => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    renderPanel()
    const share = (await screen.findByLabelText('Usable cable current (% of rated)')) as HTMLInputElement
    expect(share.getAttribute('aria-invalid')).toBeNull()
    await userEvent.clear(share)
    if (typed) await userEvent.type(share, typed)
    const why = document.getElementById(share.getAttribute('aria-describedby')!)!
    expect(why.textContent).toBe('Usable cable current must be above 0 and at most 100 %.')
    expect(share.getAttribute('aria-invalid')).toBe('true')
    const run = screen.getByRole('button', { name: 'Run study' }) as HTMLButtonElement
    expect(run.disabled).toBe(true)
    await userEvent.clear(share)
    await userEvent.type(share, '100')
    expect(screen.queryByText(/must be above 0/)).toBeNull()
    expect(run.disabled).toBe(false)
  })

  it('leaves the PCC switchgear to the campus by default, and sends the operator setting when it is ticked', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.run.mockResolvedValue(sized())
    renderPanel()
    const box = (await screen.findByLabelText('Grid operator pays the bay of the grid connection (not costed)')) as HTMLInputElement
    expect(box.checked).toBe(false)
    await userEvent.click(box)
    await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('Hub A', expect.objectContaining({
      invest: true, pcc_switchgear_by_operator: true,
    })))
  })

  it('lets the campus move the PCC transformer taps by default, and sends the operator setting when ticked', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    api.run.mockResolvedValue(sized())
    renderPanel()
    const box = (await screen.findByLabelText(PCC_TAPS)) as HTMLInputElement
    expect(box.checked).toBe(false)
    await userEvent.click(box)
    await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('Hub A', expect.objectContaining({
      invest: true, pcc_tap_control: 'grid_operator',
    })))
  })

  it('takes the PCC tap setting from the last run, and a run saved before it existed means the campus', async () => {
    api.state.mockResolvedValue({
      ...empty, campus_yaml: YAML,
      settings: { k: 3, pf: null, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: true,
                  pcc_switchgear_by_operator: false, pcc_tap_control: 'grid_operator' },
    })
    const first = renderPanel()
    expect(((await screen.findByLabelText(PCC_TAPS)) as HTMLInputElement).checked).toBe(true)
    first.unmount()
    api.state.mockResolvedValue({
      ...empty, campus_yaml: YAML,
      settings: { k: 3, pf: null, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: true,
                  pcc_switchgear_by_operator: false } as never,
    })
    renderPanel()
    expect(((await screen.findByLabelText(PCC_TAPS)) as HTMLInputElement).checked).toBe(false)
  })

  it('takes the checkboxes from the last run, and a run saved before they existed means the defaults', async () => {
    api.state.mockResolvedValue({
      ...empty, campus_yaml: YAML,
      settings: { k: 3, pf: null, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: false, pcc_switchgear_by_operator: true },
    })
    const first = renderPanel()
    expect(((await screen.findByLabelText('Buy assets from the library (least cost, AC-checked)')) as HTMLInputElement).checked).toBe(false)
    expect((screen.getByLabelText('Grid operator pays the bay of the grid connection (not costed)') as HTMLInputElement).checked).toBe(true)
    first.unmount()
    useCampusSettingsDraft.setState({ drafts: {} })
    api.state.mockResolvedValue({
      ...empty, campus_yaml: YAML,
      settings: { k: 3, pf: null, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true } as never,
    })
    renderPanel()
    expect(((await screen.findByLabelText('Buy assets from the library (least cost, AC-checked)')) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText('Grid operator pays the bay of the grid connection (not costed)') as HTMLInputElement).checked).toBe(false)
  })

  it('shows the library section between the grid codes and the settings', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
    renderPanel()
    expect(await screen.findByLabelText('Equipment library')).toBeTruthy()
  })

  it('shows compliance as is and with measures, with the clause and its tag', async () => {
    api.state.mockResolvedValue(sized())
    renderPanel()
    const row = await screen.findByTestId('compliance-pcc_reactive')
    expect(row.textContent).toContain('fail')
    expect(row.textContent).toContain('pass')
    expect(row.textContent).toContain('16.75')
    expect(row.textContent).toContain('13.15')
    expect(row.textContent).toContain('power factor 0.95')
    expect(row.textContent).toContain('assumed')
    expect(screen.getByTestId('compliance-pcc_voltage').textContent).toContain('not re-checked')
  })

  it('checks that rest on two links that may be one connection say so in short, and the reason stands once below', async () => {
    const s = sized()
    const row = { ...s.results!.compliance[0], status_as_is: 'unknown' as const, status_with_measures: 'unknown' as const, detail: 'the long sentence',
      links_note: 'Not judged: two links may be one connection.' }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, compliance_invested: null, links_reason: 'the project does not say whether …',
      compliance: [{ ...row, check: 'pcc_reactive', as_drawn: 'worst at POI' }, { ...row, check: 'transformer_loading', as_drawn: '' }] } })
    renderPanel()
    const first = await screen.findByTestId('compliance-pcc_reactive')
    expect(first.textContent).toContain('Not judged: two links may be one connection. As drawn: worst at POI')
    expect(screen.getByTestId('compliance-transformer_loading').textContent).not.toContain('As drawn')
    expect(document.body.textContent).not.toContain('the long sentence')
    expect(screen.getAllByTestId('compliance-links-reason').map(e => e.textContent)).toEqual(['The project does not say whether …'])
  })

  it('shows a check whose limit the profile does not set as "no limit", never pass or fail', async () => {
    const state = sized()
    state.results!.compliance = [...state.results!.compliance, {
      check: 'pcc_power_factor', status_as_is: 'unknown', status_with_measures: 'unknown', value: NaN, limit: NaN,
      unit: '', worst_period: null, worst_hour: null, clause: '', source: 'assumed', detail: 'The grid code sets no limit for this.',
    } as never]
    api.state.mockResolvedValue(state)
    renderPanel()
    const row = await screen.findByTestId('compliance-pcc_power_factor')
    expect(row.textContent).toContain('Minimum power factor at the PCC')
    expect(row.textContent).toContain('no limit')
    expect(row.textContent).not.toContain('unknown')
    expect(row.textContent).toContain('The grid code sets no limit for this.')
    expect(row.textContent).not.toMatch(/pass|fail/)
    // it assumes nothing, so it carries no source tag
    expect(row.textContent).not.toContain('assumed')
  })

  it('prints a Q band with a negative edge as "−a to b", never with an en dash', async () => {
    const state = sized()
    state.results!.compliance = [...state.results!.compliance, {
      check: 'pcc_q_band', status_as_is: 'fail', status_with_measures: 'fail', value: 0.05, limit: 0.045,
      limit_min: -0.045, limit_max: 0.045, unit: 'Mvar', worst_period: 2030, worst_hour: 1, clause: 'generic clause',
      source: 'code', detail: 'worst at P 1.00 MW (0.500 pu); band \u22120.045 to 0.045 Mvar there',
    } as never]
    api.state.mockResolvedValue(state)
    renderPanel()
    await screen.findByTestId('compliance-pcc_q_band')
    expect(screen.getByTestId('compliance-limit-pcc_q_band').textContent?.trim()).toBe('\u22120.045 to 0.045 Mvar')
  })

  it('prints both negative Q-band edges with the same minus sign', async () => {
    const state = sized()
    state.results!.compliance = [...state.results!.compliance, {
      check: 'pcc_q_band', status_as_is: 'fail', status_with_measures: 'fail', value: -0.05, limit: -0.1,
      limit_min: -0.2, limit_max: -0.1, unit: 'Mvar', worst_period: 2030, worst_hour: 1, clause: 'generic clause',
      source: 'code', detail: 'Q band',
    } as never]
    api.state.mockResolvedValue(state)
    renderPanel()
    expect((await screen.findByTestId('compliance-limit-pcc_q_band')).textContent?.trim()).toBe('−0.2 to −0.1 Mvar')
  })

  it('never prints a unitless row\'s missing unit as "null"', async () => {
    const state = sized()
    // a CSV round trip turns the power factor's empty unit into null
    state.results!.compliance = [...state.results!.compliance, {
      check: 'pcc_power_factor', status_as_is: 'pass', status_with_measures: 'pass', value: 0.97, limit: 0.95,
      unit: null, worst_period: 2030, worst_hour: 1, clause: 'generic clause', source: 'code', detail: 'lagging',
    } as never]
    api.state.mockResolvedValue(state)
    renderPanel()
    const row = await screen.findByTestId('compliance-pcc_power_factor')
    expect(row.textContent).not.toContain('null')
    expect(screen.getByTestId('compliance-limit-pcc_power_factor').textContent?.trim()).toBe('0.950')
  })

  it('says "no limit set" in the Limit cell of a row with neither a limit nor a band', async () => {
    const state = sized()
    state.results!.compliance = [{ ...state.results!.compliance[0], limit: null } as never]
    api.state.mockResolvedValue(state)
    renderPanel()
    await screen.findByTestId('compliance-pcc_reactive')
    expect(screen.getByTestId('compliance-limit-pcc_reactive').textContent?.trim()).toBe('no limit set')
  })

  it('shows an unknown check that lacks an input as "not checked", not "no limit"', async () => {
    const state = sized()
    state.results!.compliance = [...state.results!.compliance, {
      check: 'pcc_q_band', status_as_is: 'unknown', status_with_measures: 'unknown', value: NaN, limit: NaN,
      unit: 'Mvar', worst_period: null, worst_hour: null, clause: 'generic clause', source: 'code',
      detail: 'no PCC active power for the studied hours',
    } as never]
    api.state.mockResolvedValue(state)
    renderPanel()
    const row = await screen.findByTestId('compliance-pcc_q_band')
    expect(row.textContent).toContain('not checked')
    expect(row.textContent).toContain('no PCC active power')
    expect(row.textContent).not.toContain('no limit')
  })

  it('names what needs an RMS study under the compliance table, and says nothing when nothing does', async () => {
    const state = sized()
    state.results!.reported_requirements = [
      { id: 'frt', requirement: 'Fault ride-through', value: 'generic', status: 'reported', detail: '', clause: '', source: 'code' },
      { id: 'fsm', requirement: 'Frequency sensitive mode', value: 'generic', status: 'reported', detail: '', clause: '', source: 'code' },
    ] as never
    api.state.mockResolvedValue(state)
    const { unmount } = renderPanel()
    expect((await screen.findByTestId('compliance-rms')).textContent)
      .toBe('Needs an RMS study (not checked here): Fault ride-through · Frequency sensitive mode')
    unmount()
    api.state.mockResolvedValue(sized())
    renderPanel()
    await screen.findByTestId('compliance-pcc_reactive')
    expect(screen.queryByTestId('compliance-rms')).toBeNull()
  })

  it('a transformer that may be half of one connection reads not judged with the reason, and an undersized one keeps its verdict', async () => {
    const s = sized()
    const why = 'the project does not say whether the links “a” and “b” are one connection.'
    const half = { ...s.results!.transformers[0], recommended_unit_mva: null }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, links_reason: why, transformers: [
      { ...half, group: 'A', adequate: null, note: `Not judged: ${why}`, not_judged: why },
      { ...half, group: 'B', adequate: false, note: `The split of the flow over two links may be the only cause: ${why}` }] } })
    renderPanel()
    const a = await screen.findByTestId('trafo-verdict-A')
    expect(a.textContent).toBe('not judged Two links may be one connection.')
    expect(a.closest('tr')!.textContent).toContain('51.78 MVA—not judged')
    expect(screen.getByTestId('trafo-verdict-B').textContent).toBe('undersized The split of the flow over two links may be the only cause.')
    expect(screen.getByTestId('trafo-links-reason').textContent).toBe('The project does not say whether the links “a” and “b” are one connection.')
  })

  it('labels a transformer group the investment buys as planned, not as a bare verdict', async () => {
    // A drafted rating can pass while the investment still buys the group
    // (a placeholder 1 x 100 MVA beside 3 x 25 MVA bought for N-1): the verdict
    // describes the drafted rating, so it is shown as context, not as the answer.
    const s = sized()
    const site = { ...s.results!.transformers[0], group: 'SITE_TRANSFO', unit_rating_mva: 100, adequate: true,
                   n_minus_1: true, recommended_unit_mva: 50 }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!,
      transformers: [s.results!.transformers[0], site],
      investment: [buy('transformer SITE_TRANSFO', 'TR_33_11_25', 3), buy('transformer GRID_IMPORT', 'TR_132_33_63', 1)],
      cost: [], history: [], unresolved: [] } })
    renderPanel()
    const v = await screen.findByTestId('trafo-verdict-SITE_TRANSFO')
    expect(v.textContent).toMatch(/planned/i)
    expect(v.textContent).toContain('drafted rating adequate')
    expect(v.textContent).toContain('bought as 3 × TR 33 11 25 for N-1')
    const g = screen.getByTestId('trafo-verdict-GRID_IMPORT')
    expect(g.textContent).toMatch(/planned/i)
    expect(g.textContent).toContain('drafted rating undersized')
    expect(g.textContent).toContain('bought as 1 × TR 132 33 63')
    expect(g.textContent).not.toContain('N-1')
  })

  it.each([
    [true, 2, 'not confirmed', '2 hours without a load-flow solution are left out.'],
    [true, 1, 'not confirmed', '1 hour without a load-flow solution is left out.'],
    [false, 1, 'undersized', '1 hour without a load-flow solution is left out.'],
    [true, 0, 'adequate', null],
  ])('a rating (adequate %s) with %i unsolved hour(s) reads %s', async (adequate, unconverged_hours, verdict, said) => {
    const s = sized()
    s.results!.transformers = [{ ...s.results!.transformers[0], adequate, unconverged_hours }]
    api.state.mockResolvedValue(s)
    renderPanel()
    const v = await screen.findByTestId('trafo-verdict-GRID_IMPORT')
    expect(v.textContent).toBe(verdict)
    const tone = { adequate: 'text-success', 'not confirmed': 'text-warn', undersized: 'text-danger' }[verdict]!
    expect(v.firstElementChild!.className).toContain(tone)
    const row = screen.getByTestId('trafo-GRID_IMPORT').textContent
    if (said) expect(row).toContain(`Not confirmed: ${said}`)
    else expect(row).not.toMatch(/not confirmed/i)
  })

  it('does not call the drafted rating of a planned group adequate while an hour is unsolved', async () => {
    const s = sized()
    s.results!.transformers = [{ ...s.results!.transformers[0], adequate: true, unconverged_hours: 1 }]
    s.results!.investment = [{ need: 'transformer GRID_IMPORT', library_id: 'TR_132_33_63', kind: 'transformer', units: 1,
      length_km: null, invest_period: 2030, capex_eur: 1, opex_eur_per_a: 0, annualised_eur_per_a: 0, existing: false,
      status: 'chosen', reason: null, action: 'buy', purchase: 1, build_year: 2030 }]
    api.state.mockResolvedValue(s)
    renderPanel()
    const v = await screen.findByTestId('trafo-verdict-GRID_IMPORT')
    expect(v.textContent).toContain('drafted rating not confirmed · bought as 1 × TR 132 33 63')
  })

  it('keeps the bare verdict when the run bought nothing', async () => {
    api.state.mockResolvedValue(sized())
    renderPanel()
    const v = await screen.findByTestId('trafo-verdict-GRID_IMPORT')
    expect(v.textContent).toBe('undersized')
  })

  it('does not call a size undersized when only the load flow did not converge', async () => {
    const s = sized()
    const t = { ...s.results!.transformers[0], units: 2, adequate: false, utilisation: 0.8, unconverged_hours: 2 }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, transformers: [t, { ...t, group: 'OVER', utilisation: 1.2 }] } })
    renderPanel()
    const v = await screen.findByTestId('trafo-verdict-GRID_IMPORT')
    expect(v.textContent).toBe('not confirmed')
    expect(screen.getByTestId('trafo-verdict-OVER').textContent).toBe('undersized')
    cleanup()
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, transformers: [t], cost: [], history: [], unresolved: [],
      investment: [buy('transformer GRID_IMPORT', 'TR_132_33_63', 1)] } })
    renderPanel()
    const bought = (await screen.findByTestId('trafo-verdict-GRID_IMPORT')).textContent
    expect(bought).toContain('drafted rating not confirmed')
  })

  it('says once which studies a campus with switches does not get, and each says so in its place', async () => {
    const s = sized()
    const all = 'This campus has switches. Not calculated yet: harmonics, purchases, equipment schedule.'
    const closed = { error: NOT_CALCULATED }
    api.state.mockResolvedValue({ ...s, owner_assets_not_calculated: true, results: { ...s.results!, not_calculated: all,
      investment: null, compliance_invested: null, purchases: closed, harmonic_scan: closed as never,
      harmonic_emission: closed as never, dips_restart: closed as never } })
    const { unmount } = renderPanel()
    expect((await screen.findByTestId('campus-not-calculated')).textContent).toBe(all)
    for (const id of ['campus-purchases-closed', 'scan-error', 'emission-error', 'dips-error', 'campus-cases-closed'])
      expect(screen.getByTestId(id).textContent).toBe(NOT_CALCULATED)
    expect(screen.getByTestId('switchgear-closed').textContent).toContain(NOT_CALCULATED)
    expect(screen.getByText(/do not support switches yet\.$/)).toBeTruthy()
    expect(screen.queryByText(/needs a least-cost run first/)).toBeNull()
    unmount()
    api.state.mockResolvedValue(s)
    renderPanel()
    await screen.findByTestId('comp-capacitive')
    for (const id of ['campus-not-calculated', 'campus-purchases-closed', 'campus-cases-closed', 'switchgear-closed'])
      expect(screen.queryByTestId(id)).toBeNull()
  })

  it('says why hours have no result shortly in each row and whole once', async () => {
    const s = sized()
    const why = 'No result in 1 of the 2 studied hours. First one: period 2030, hour 1, intact. No supply: “DC_LOAD”.'
    const row = { ...s.results!.compliance[0], no_result: why, no_result_short: 'No result in 1 of the 2 studied hours.', detail: `${why} At -5.2 Mvar.` }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, compliance_invested: null,
      compliance: [row, { ...row, check: 'switch_loading', value: null, limit: null, limit_min: null, limit_max: null, detail: `${why} “BC”: 0.2 kA.` }] } })
    renderPanel()
    expect((await screen.findByTestId('compliance-no-supply')).textContent).toBe(why)
    const shown = screen.getByTestId('compliance-switch_loading').textContent!
    expect(shown).toContain('Current through switches')
    expect(shown).toContain('No result in 1 of the 2 studied hours. “BC”: 0.2 kA.')
    expect(shown).not.toContain('First one')
    // a limit exists, it is only not known here
    expect(screen.getByTestId('compliance-limit-switch_loading').textContent).toBe('—')
  })

  it('names the switch position of the highest fault current, and a bus without supply', async () => {
    const s = sized()
    const f = s.results!.short_circuit[0]
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, short_circuit: [
      { ...f, bus: 'A', position: 'with “BC” closed and “TR1” out' }, { ...f, bus: 'B', position: '' },
      { ...f, bus: 'C', position: '', ikss_max_ka: null as never, rated_ka: null, adequate: null },
      { ...f, bus: 'D', position: '', rated_ka: 25, adequate: null, detail: 'Not judged: 4 of 8 switch positions are not calculated' }] } })
    renderPanel()
    const text = async (bus: string) => (await screen.findByTestId(`fault-${bus}-${f.period}`)).textContent!
    expect(await text('A')).toContain('Highest with “BC” closed and “TR1” out')
    expect(await text('B')).not.toContain('Highest')
    expect(await text('C')).toContain('No supply')
    expect(await text('D')).toContain('not checkedNot judged: 4 of 8 switch positions are not calculated')
  })

  it('does not call a transformer undersized that switches cut off', async () => {
    const s = sized()
    const t = { ...s.results!.transformers[0], adequate: false, utilisation: null as never,
      not_judged: 'No result in 1 of the 2 studied hours. First one: period 2030, hour 1, intact.',
      not_judged_short: 'No result in 1 of the 2 studied hours.' }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, transformers: [t, { ...t, group: 'OVER', utilisation: 1.2 }] } })
    renderPanel()
    expect((await screen.findByTestId('trafo-verdict-GRID_IMPORT')).textContent)
      .toBe('not confirmedNo result in 1 of the 2 studied hours.')
    expect(screen.getByTestId('trafo-verdict-OVER').textContent).toContain('undersized')
  })

  it('says when the compensation is sized without some of the hours', async () => {
    const s = sized()
    const why = 'The load flow found no solution in 1 of 4 hours, so the size is for the other hours only. First one: period 2030, hour 1.'
    api.state.mockResolvedValue({ ...s, results: { ...s.results!,
      compensation: s.results!.compensation.map(c => ({ ...c, not_judged: why })) } })
    const { unmount } = renderPanel()
    expect((await screen.findByTestId('comp-not-judged')).textContent).toBe(why)
    unmount()
    api.state.mockResolvedValue(s)
    renderPanel()
    await screen.findByTestId('comp-capacitive')
    expect(screen.queryByTestId('comp-not-judged')).toBeNull()
  })

  it('names the units of a group that differ in size', async () => {
    const s = sized()
    const t = { ...s.results!.transformers[0], units: 2, unit_rating_mva: 5 }
    api.state.mockResolvedValue({ ...s, results: { ...s.results!, transformers: [
      { ...t, group: 'UNEQUAL', unit_ratings_mva: '63 + 5' }, { ...t, group: 'EQUAL', unit_ratings_mva: null }] } })
    renderPanel()
    expect((await screen.findByTestId('trafo-UNEQUAL')).textContent).toContain('63 + 5 MVA')
    expect(screen.getByTestId('trafo-EQUAL').textContent).toContain('2 × 5 MVA')
  })

  it('says once what no solution can mean, and that an older run passed beside one', async () => {
    const s = sized()
    const shown = async (unsolved: { out: boolean, older: boolean } | null) => {
      cleanup()
      api.state.mockResolvedValue({ ...s, results: { ...s.results!, unsolved } })
      renderPanel()
      await screen.findByTestId('compliance-pcc_reactive')
      return [screen.queryByTestId('compliance-no-solution'), screen.queryByTestId('compliance-older-run')].map(e => e?.textContent ?? null)
    }
    expect(await shown(null)).toEqual([null, null])
    expect(await shown({ out: false, older: false })).toEqual([null, null])
    expect(await shown({ out: true, older: true })).toEqual([
      'No solution can mean that the remaining equipment cannot carry the load. It is not proof of it.',
      'This run is from before the app checked for hours without a solution. Run the campus study again.'])
  })

  it('shows the transformer and compensation recommendations', async () => {
    api.state.mockResolvedValue(sized())
    renderPanel()
    const tr = await screen.findByTestId('trafo-GRID_IMPORT')
    expect(tr.textContent).toContain('50')
    expect(tr.textContent).toContain('63')
    expect(tr.textContent).toContain('undersized')
    expect(screen.getByTestId('comp-capacitive').textContent).toContain('5')
    expect(screen.getByTestId('fault-IT_BUS-2030').textContent).toContain('23.41')
    expect(screen.getByText(/highest consumption \(with battery charging\)/)).toBeTruthy()
    expect(screen.getByText(/bess_new: built at 0 MW/)).toBeTruthy()
  })

  it('says in words why an hour is in the list, and keeps a name it does not know', () => {
    expect(['max_no_supply_mw', 'max_trafo_TR1+TR2_mw', 'max_new_thing'].map(criticalHourWords)).toEqual(
      ['most power without supply', 'most power through “TR1+TR2”', 'max_new_thing'])
  })

  it('Short circuit: a bus with no declared rating reads "Not declared", and the switchgear chosen sits under it', async () => {
    const st = sized()
    st.results!.short_circuit = [{ ...st.results!.short_circuit[0], rated_ka: null, adequate: null }]
    api.state.mockResolvedValue(st)
    api.equipmentSchedule.mockResolvedValue({ rows: [{
      kind: 'switchgear', kind_label: 'Switchgear', asset: 'IT_BUS switchgear', location: 'IT_BUS (11 kV)', rating: 31.5,
      unit: 'kA', quantity: 3, governing: 'Thermal short-circuit current 21.4 kA', source: 'computed', declared_rating: null,
      declared_unit: null, flag: null, library_id: 'sg', capex_eur: 1 }], assumptions: [], missing: [], stale: false })
    renderPanel()
    const row = await screen.findByTestId('fault-IT_BUS-2030')
    expect(row.textContent).toContain('Not declared')
    expect(row.textContent).not.toContain('—')
    // the Verdict says what follows from it, not "not rated" a second time
    expect(row.querySelector('td:last-child')!.textContent).toBe('nothing to judge against')
    expect((await screen.findByTestId('switchgear-IT_BUS')).textContent).toContain('31.5 kA')
  })

  it('Short circuit: says which minimum is for what, or that an older run has the cables at 80 °C', async () => {
    const st = sized()
    const row = st.results!.short_circuit[0]
    st.results!.short_circuit = [{ ...row, ikss_min_end_ka: 6.4 }, { ...row, bus: 'B2' }]
    api.state.mockResolvedValue(st)
    renderPanel()
    expect((await screen.findByTestId('fault-IT_BUS-2030')).textContent).toContain('6.40 kA')
    // one bus without the value in a new run is not an older run
    expect(screen.getByTestId('fault-B2-2030').textContent).toContain('Not calculated')
    const note = screen.getByTestId('fault-minima-note').textContent
    expect(note).toContain('90 °C')
    expect(note).toContain('Relays are judged with hot cables')
    cleanup()

    // a campus with switches: the run is current, and another one would not calculate it either
    st.results!.short_circuit = [{ ...row, ikss_min_end_ka: null }]
    api.state.mockResolvedValue(st)
    renderPanel()
    expect((await screen.findByTestId('fault-minima-note')).textContent).toBe(
      "Ik'' min has the cables at 90 °C. The minimum with hot cables is not calculated for a campus with switches.")
    cleanup()

    api.state.mockResolvedValue(sized())
    renderPanel()
    expect((await screen.findByTestId('fault-minima-note')).textContent).toBe(
      "This run is from before the change: its Ik'' min has the cables at 80 °C. Run the campus study again to get both minima.")
  })

  it('lets the compliance, transformer and short-circuit tables scroll sideways rather than clip', async () => {
    api.state.mockResolvedValue(sized())
    renderPanel()
    for (const id of ['compliance-pcc_reactive', 'trafo-GRID_IMPORT', 'fault-IT_BUS-2030']) {
      const wrap = (await screen.findByTestId(id)).closest('table')!.parentElement!
      expect(wrap.getAttribute('data-testid')).toBe('campus-table-scroll')
      expect(wrap.className).toContain('overflow-x-auto')
    }
    // the free-text column keeps a readable width: the table scrolls rather than squeezing it
    const cells = screen.getByTestId('compliance-pcc_reactive').querySelectorAll('td')
    expect(cells[cells.length - 1].className).toContain('min-w-[16rem]')
  })

  it('warns when the results are stale', async () => {
    api.state.mockResolvedValue({ ...sized(), stale: true })
    renderPanel()
    expect(await screen.findByText(/^The campus file, the project or the app's own checks have changed since this run\. Run the study again/)).toBeTruthy()
  })

  it('says that an older run judged the chosen hours only', async () => {
    api.state.mockResolvedValue({ ...sized(), stale: true, chosen_hours_only: true })
    renderPanel()
    const banner = await screen.findByTestId('campus-results-stale')
    expect(banner.textContent).toMatch(/judged the chosen hours only, not every hour/)
    expect(banner.textContent).not.toMatch(/has changed/)
  })

  it('says in how many hours a check fails, as is from every hour and with the assets from its own', async () => {
    const results = sized().results!
    const counted = results.compliance.map(c => (
      { ...c, hours_judged: 168, hours_failing: c.check === 'pcc_reactive' ? 41 : 0, hours_unsolved: 0 }))
    const hours = { hours_total: 168, hours_judged: 168, hours_per_period: { 2030: 168 }, ranked: 9, studied_further: 12, rows_kept_of_hours: 50, failing_hours_left_out: {} }
    api.state.mockResolvedValue({ ...sized(), results: { ...results, compliance: counted, hours } })
    renderPanel()
    const cell = (check: string, n: number) => screen.getByTestId(`compliance-${check}`).querySelectorAll('td')[n].textContent
    await screen.findByTestId('compliance-pcc_reactive')
    expect(cell('pcc_reactive', 1)).toContain('Fails in 41 of 168 hours')
    expect(cell('pcc_voltage', 1)).toContain('168 hours judged')
    expect(screen.getByTestId('compliance-hours').textContent).toBe('The checks as is cover all 168 hours of the run.')
    cleanup()
    const lower = { case: 'lower', check: 'pcc_voltage', status: 'pass', unsolved: 0 }
    api.state.mockResolvedValue({ ...sized(), results: { ...results, compliance: counted, hours, load_pf: { rows: [lower], loads: [] } } as never })
    renderPanel()
    expect((await screen.findByTestId('compliance-hours')).textContent).toMatch(/The checks at other load power factors judged chosen hours only\.$/)
    cleanup()
    // the investment's own table read the chosen hours: 2 of 12 as is, and one of them without a solution after
    const invested = counted.map(c => ({ ...c, status_as_is: 'pass' as const, hours_judged: 12, hours_failing: 0, value_with_measures: 1,
      limit_with_measures: 99, detail_with_measures: 'Worst at the bus. Judged at the chosen hours only, 11 of 168.', hours_judged_with_measures: 11, hours_failing_with_measures: 0, hours_unsolved_with_measures: 1 }))
    api.state.mockResolvedValue({ ...sized(), results: { ...results, compliance: counted, compliance_invested: invested, hours: { ...hours, hours_judged: 165 } } })
    renderPanel()
    await screen.findByTestId('compliance-pcc_reactive')
    expect(cell('pcc_reactive', 1)).toMatch(/fail.*Fails in 41 of 168 hours/i)
    expect(cell('pcc_reactive', 2)).toContain('11 of 168 hours judged, 1 without a solution')
    // each verdict stands with its own worst value, and the reason is not told again in the detail
    expect(cell('pcc_reactive', 1)).toMatch(/Worst [\d.]+ Mvar, limit [\d.]+/)
    expect(cell('pcc_reactive', 5)).toMatch(/^Worst at the bus\.(?!.*chosen hours)/)
    expect(screen.getByText('Worst with the assets')).toBeTruthy()
    expect(screen.getByTestId('compliance-hours').textContent).toMatch(
      /cover the 168 hours of the run; 3 of them have no load-flow solution\. .*judged 12 chosen hours/)
  })

  it('names the values of the project that are infinite and so not used, five at most', async () => {
    const values: InfiniteValue[] = [
      { what: 'reactive_demand', name: 'odd' }, { what: 'size', name: 'pv' }, { what: 'hours', name: 'bess' },
      { what: 'fault_level', name: 'grid' }, { what: 'demand', name: 'cooling' }, { what: 'reactance', name: 'ln' }, { what: 'size', name: 'g2' },
    ]
    const lines = async (site_infinite: InfiniteValue[]) => {
      api.state.mockResolvedValue({ ...sized(), site_infinite })
      renderPanel()
      return [...(await screen.findByTestId('campus-infinite-values')).children].map(p => p.textContent)
    }
    expect(await lines(values)).toEqual([
      'The reactive demand of “odd” is infinite, so it is not used here. Correct it in the project.',
      'The size of “pv” is infinite, so it is not used here. Correct it in the project.',
      'The storage hours of “bess” are infinite, so they are not used here. Correct them in the project.',
      'The grid’s fault level at “grid” is infinite, so it is not used here. Correct it in the project.',
      'The power demand of “cooling” is infinite, so it is not used here. Correct it in the project.',
      'and 2 more infinite values are not used here.',
    ])
    cleanup()
    expect((await lines(values.slice(0, 6))).at(-1)).toBe('and 1 more infinite value is not used here.')
    cleanup()
    expect(await lines([{ what: 'efficiency', name: 'fc' }, { what: 'lowest_limit', name: 'out' }, { what: 'voltage', name: 'site' }])).toEqual([
      'The efficiency of “fc” is infinite, so it is not used here. Correct it in the project.',
      'The minimum flow of “out” is infinite, so it is not used here. Correct it in the project.',
      'The voltage of bus “site” is infinite, so it is not used here. Correct it in the project.',
    ])
  })

  it('names what the island settings and the campus file hold differently, and why a run is out of date', async () => {
    const why = 'The island settings have changed since this run. Run the study again before using these numbers.'
    api.state.mockResolvedValue({ ...sized(), stale: true, island_out_of_date: why, island_notes: [
      { unit: 'bess', field: 'droop_pct', settings: 5, campus: 4 },
      { unit: 'requirements', field: 'frequency_limits.transition.rocof_hz_per_s', settings: 0.5, campus: 1 },
      { unit: 'requirements', field: 'pickup_blocks', settings: [2, 2], campus: null },
      { unit: 'g', field: null, settings: null, campus: null },
      { unit: 'chp', field: 'droop_pct', settings: 5, campus: 3 },
      { unit: 'pv', field: 'i_max_pu', settings: 1.2, campus: 1.1 },
      { unit: null, reason: 'The last change of the island settings did not reach the campus file.' },
    ] })
    renderPanel()
    const box = await screen.findByTestId('campus-island-notes')
    expect([...box.querySelectorAll('li')].map(li => li.textContent)).toEqual([
      'BESS, frequency droop (%): 5 in the island settings, 4 in the campus file.',
      'Island requirements, transition: rate of change (Hz/s): 0.5 in the island settings, 1 in the campus file.',
      'Island requirements, pickup blocks: 2 / 2 in the island settings, nothing in the campus file.',
      'G: the campus file keeps its own control block, which was edited by hand.',
      expect.stringMatching(/: 5 in the island settings, 3 in the campus file\.$/),
      'and 1 more',
    ])
    expect(box.textContent).toContain('Set each to the same value in both and run the study again.')
    expect([...box.querySelectorAll('p')].map(p => p.textContent)).toEqual([
      'The last change of the island settings did not reach the campus file.',
    ])
    expect(screen.getByTestId('campus-results-stale').textContent).toBe(why)
  })

  it('says the grid code changed since the run in the results banner, once', async () => {
    api.state.mockResolvedValue({ ...sized(), grid_code_changed: true })
    renderPanel()
    const banner = await screen.findByTestId('campus-results-stale')
    expect(banner.textContent).toBe('Grid code changed since the last campus study run. Rerun the study to update.')
    expect(screen.getAllByText(/Grid code changed since/)).toHaveLength(1)
  })

  it('says which transformers and cables the campus file and the project have in different years', async () => {
    const note = 'In service in other periods in the campus file than in the project: “NEW” (from 2030 until 2080 in the campus file, from 2040 until 2090 in the project). The study follows the campus file.'
    const run = sized()
    api.state.mockResolvedValue({ ...run, results: { ...run.results!, branch_years: [note] } })
    renderPanel()
    expect((await screen.findByTestId('campus-branch-years')).textContent).toBe(note)
  })

  it('says nothing about years when the campus file and the project agree', async () => {
    api.state.mockResolvedValue(sized())
    renderPanel()
    await screen.findByTestId('compliance-pcc_reactive')
    expect(screen.queryByTestId('campus-branch-years')).toBeNull()
  })

  it('shows the harmonic scan after the PCC compliance, and an empty state for a run without one', async () => {
    api.state.mockResolvedValue(sized())
    renderPanel()
    const empty = await screen.findByTestId('scan-not-computed')
    // After the PCC compliance table, in document order.
    const compliance = screen.getByTestId('compliance-pcc_reactive')
    expect(compliance.compareDocumentPosition(empty) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByText('Not computed for this run. Rerun the study to add the scan.')).toBeTruthy()
    expect(screen.queryByTestId('scan-chart')).toBeNull()
  })

  it('shows the unit reactive capability between the PCC compliance and the scan, and hides it without a curve', async () => {
    const results = sized().results
    api.state.mockResolvedValue({ ...sized(), results: { ...results, ibr_q_curve: [{
      unit: 'BESS1', kind: 'bess', p_pu: 1, p_mw: 20, s_mva: 21, q_min_req_mvar: -6, q_max_req_mvar: 6,
      available_mvar: 6.4, shortfall_mvar: 0, status: 'pass', detail: 'BESS1 covers it', clause: 'generic test clause',
      source: 'code', basis: 'screening at unit terminals' }] } })
    renderPanel()
    const row = await screen.findByTestId('qcurve-BESS1-1')
    const compliance = screen.getByTestId('compliance-pcc_reactive')
    expect(compliance.compareDocumentPosition(row) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(row.compareDocumentPosition(screen.getByTestId('scan-not-computed')) & Node.DOCUMENT_POSITION_FOLLOWING)
      .toBeTruthy()
    cleanup()
    api.state.mockResolvedValue(sized())
    renderPanel()
    await screen.findByTestId('scan-not-computed')
    expect(screen.queryByText('Unit reactive capability')).toBeNull()
  })

  it('says plainly that this is a steady-state study', async () => {
    renderPanel()
    const intro = await screen.findByTestId('campus-intro')
    expect(within(intro).getByText(/steady-state/i)).toBeTruthy()
  })

  describe('a run that gets no answer (it timed out or the connection dropped)', () => {
    const TIMEOUT = { code: 'ECONNABORTED', message: 'timeout of 900000ms exceeded' }
    const asked = { k: 3, pf: 0.95, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: false,
                    pcc_switchgear_by_operator: false, pcc_tap_control: 'campus' as const, cable_derating: 0.8 }

    it('re-reads the state and never shows the previous results as the new run while the backend runs it', async () => {
      api.state.mockResolvedValue(sized())
      api.run.mockRejectedValue(TIMEOUT)
      renderPanel()
      await screen.findByTestId('compliance-pcc_reactive')
      expect(screen.queryByTestId('campus-run-pending')).toBeNull()
      const reads = api.state.mock.calls.length
      api.state.mockResolvedValue({ ...sized(), run_in_progress: true })
      await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
      await waitFor(() => expect(api.state.mock.calls.length).toBeGreaterThan(reads))
      expect((await screen.findByTestId('campus-run-lost')).textContent).toMatch(/no answer.*timeout of 900000ms exceeded/i)
      const pending = await screen.findByTestId('campus-run-pending')
      expect(pending.textContent).toMatch(/previous run/)
      expect((screen.getByRole('button', { name: 'Run study' }) as HTMLButtonElement).disabled).toBe(true)
      // the backend finishes: the next read has the new run, saved with the settings asked for
      const done = sized()
      done.results!.compliance[0] = { ...done.results!.compliance[0], value: 12.5 }
      api.state.mockResolvedValue({ ...done, settings: asked, run_in_progress: false })
      await waitFor(() => expect(screen.queryByTestId('campus-run-pending')).toBeNull(), { timeout: 5000 })
      expect(screen.getByTestId('compliance-pcc_reactive').textContent).toContain('12.5')
      expect(screen.queryByTestId('campus-run-lost')).toBeNull()
      expect(screen.getByTestId('campus-run-outcome').textContent).toMatch(/finished the run/)
    })

    it('says when the backend saved no run with the settings asked for', async () => {
      api.state.mockResolvedValue(sized())
      api.run.mockRejectedValue({ code: 'ERR_NETWORK', message: 'Network Error' })
      renderPanel()
      await screen.findByTestId('compliance-pcc_reactive')
      await userEvent.clear(screen.getByLabelText('Hours per criterion'))
      await userEvent.type(screen.getByLabelText('Hours per criterion'), '5')
      await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
      // the backend is not running it (it failed, or never got it): the earlier run's settings stand
      const outcome = await screen.findByTestId('campus-run-outcome', {}, { timeout: 5000 })
      expect(outcome.textContent).toMatch(/no results for the run asked for/)
      expect(outcome.textContent).toMatch(/earlier run/)
    })

    it('keeps reading while the backend cannot be reached, until it answers', async () => {
      api.state.mockResolvedValue(sized())
      api.run.mockRejectedValue({ code: 'ERR_NETWORK', message: 'Network Error' })
      renderPanel()
      await screen.findByTestId('compliance-pcc_reactive')
      api.state.mockRejectedValue({ code: 'ERR_NETWORK', message: 'Network Error' })
      await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
      expect(await screen.findByTestId('campus-run-lost')).toBeTruthy()
      const reads = api.state.mock.calls.length
      await waitFor(() => expect(api.state.mock.calls.length).toBeGreaterThan(reads + 1), { timeout: 5000 })
      expect(screen.getByTestId('campus-run-pending')).toBeTruthy()
      api.state.mockResolvedValue({ ...sized(), settings: asked })
      expect((await screen.findByTestId('campus-run-outcome', {}, { timeout: 5000 })).textContent).toMatch(/finished the run/)
    }, 15000)  // it waits for three real reads, 4.5 s

    it('keeps a refusal the backend answered as a refusal, without re-reading', async () => {
      api.state.mockResolvedValue(sized())
      api.run.mockRejectedValue({ code: 'ERR_BAD_REQUEST', response: { status: 422, data: { detail: 'k is too big' } } })
      renderPanel()
      await screen.findByTestId('compliance-pcc_reactive')
      const reads = api.state.mock.calls.length
      await userEvent.click(screen.getByRole('button', { name: 'Run study' }))
      expect(await screen.findByText('k is too big')).toBeTruthy()
      expect(screen.queryByTestId('campus-run-lost')).toBeNull()
      expect(api.state.mock.calls.length).toBe(reads)
    })

    it('shows the pending warning whenever the backend says a run is going on', async () => {
      api.state.mockResolvedValue({ ...sized(), run_in_progress: true })
      renderPanel()
      expect((await screen.findByTestId('campus-run-pending')).textContent).toMatch(/previous run/)
    })
  })

  describe('the joint optimisation (MILP) job', () => {
    const MILP = 'Joint optimisation (MILP, slow — minutes)'
    const bought: InvestmentRow = {
      need: 'transformer GRID_IMPORT', library_id: 'TR63', kind: 'transformer', units: 1, length_km: null,
      invest_period: 2030, capex_eur: 2e6, opex_eur_per_a: 3e4, annualised_eur_per_a: 95_000, existing: false,
      status: 'chosen', reason: null,
    }
    const leastCost = (): CampusState => {
      const s = sized()
      return { ...s, results: { ...s.results!, investment: [bought], cost: [], history: [], unresolved: [] } }
    }
    const record = (over: Partial<MilpJobRecord> = {}): MilpJobRecord => ({
      state: 'running', project: 'Hub A', started_at: 1, finished_at: null, iteration: 2, max_iter: 20,
      best_cost: 80_000, c8_cost: 95_000, stop: null, error: null, message: 'iteration 2 of 20', ...over,
    })

    it('is disabled until a least-cost run has bought assets, and says why', async () => {
      api.state.mockResolvedValue(sized())
      renderPanel()
      const btn = (await screen.findByRole('button', { name: MILP })) as HTMLButtonElement
      expect(btn.disabled).toBe(true)
      expect(screen.getByText(/needs a least-cost run first/)).toBeTruthy()
      expect(screen.getByText(/takes minutes/)).toBeTruthy()
    })

    it('starts with the run settings, then shows the iteration and the best cost against the least cost', async () => {
      api.state.mockResolvedValue(leastCost())
      api.startMilp.mockResolvedValue(record({ iteration: null, max_iter: null, best_cost: null,
                                               message: 'the least-cost run first' }))
      api.milpStatus.mockResolvedValue(null)
      renderPanel()
      const btn = (await screen.findByRole('button', { name: MILP })) as HTMLButtonElement
      expect(btn.disabled).toBe(false)
      api.milpStatus.mockResolvedValue(record())
      await userEvent.click(btn)
      await waitFor(() => expect(api.startMilp).toHaveBeenCalledWith('Hub A', {
        k: 3, pf: 0.95, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: false,
        pcc_switchgear_by_operator: false, pcc_tap_control: 'campus', cable_derating: 0.8,
      }))
      const line = await screen.findByTestId('milp-progress')
      await waitFor(() => expect(line.textContent).toContain('Iteration 2 of 20 · best €80,000/a vs least cost €95,000/a'))
      expect((screen.getByRole('button', { name: MILP }) as HTMLButtonElement).disabled).toBe(true)
      expect((screen.getByRole('button', { name: 'Run study' }) as HTMLButtonElement).disabled).toBe(true)
    })

    it('names the warm start rather than counting it as iteration 0', async () => {
      api.state.mockResolvedValue(leastCost())
      api.milpStatus.mockResolvedValue(record({ iteration: 0, best_cost: 95_000 }))
      renderPanel()
      const line = await screen.findByTestId('milp-progress')
      expect(line.textContent).toContain('Warm start solved, 0 of 20 iterations · best €95,000/a vs least cost €95,000/a')
      expect(line.textContent).not.toContain('Iteration 0')
    })

    it('says a finished result is out of date once the least-cost run it came from has changed', async () => {
      const s = leastCost()
      for (const [state, stop] of [['done', 'converged'], ['cancelled', 'cancelled']] as const) {
        api.state.mockResolvedValue({ ...s, milp: { status: null, results: null, stale: true } })
        api.milpStatus.mockResolvedValue(record({ state, stop, finished_at: 2 }))
        const view = renderPanel()
        const line = await screen.findByTestId('milp-progress')
        await waitFor(() => expect(line.textContent).toMatch(/out of date/))
        expect(line.textContent).not.toMatch(/shown under/)
        view.unmount()
      }
    })

    it('does not start with a usable cable current that is not a share', async () => {
      api.state.mockResolvedValue(leastCost())
      renderPanel()
      const start = (await screen.findByRole('button', { name: MILP })) as HTMLButtonElement
      await waitFor(() => expect(start.disabled).toBe(false))
      const share = screen.getByLabelText('Usable cable current (% of rated)')
      await userEvent.clear(share)
      await userEvent.type(share, '120')
      expect(start.disabled).toBe(true)
    })

    it('says where a fresh result is shown', async () => {
      api.state.mockResolvedValue({ ...leastCost(), milp: { status: null, results: null, stale: false } })
      api.milpStatus.mockResolvedValue(record({ state: 'done', stop: 'converged', finished_at: 2 }))
      renderPanel()
      expect((await screen.findByTestId('milp-progress')).textContent).toMatch(/shown under Joint optimisation/)
    })

    it('says what it is doing before the first iteration', async () => {
      api.state.mockResolvedValue(leastCost())
      api.milpStatus.mockResolvedValue(record({ iteration: null, max_iter: null, best_cost: null,
                                                message: 'the least-cost run first' }))
      renderPanel()
      expect((await screen.findByTestId('milp-progress')).textContent).toContain('the least-cost run first')
    })

    it('cancels through the API and says it is cancelling', async () => {
      api.state.mockResolvedValue(leastCost())
      api.milpStatus.mockResolvedValue(record())
      api.cancelMilp.mockResolvedValue({ state: 'running', cancelling: true })
      renderPanel()
      await screen.findByTestId('milp-progress')
      await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
      await waitFor(() => expect(api.cancelMilp).toHaveBeenCalledWith('Hub A'))
      expect(await screen.findByText(/cancelling…/)).toBeTruthy()
    })

    it('re-reads the state when the job ends, and says how it ended', async () => {
      api.state.mockResolvedValue(leastCost())
      api.startMilp.mockResolvedValue(record())
      renderPanel()
      const btn = await screen.findByRole('button', { name: MILP })
      api.milpStatus.mockResolvedValue(record())
      await userEvent.click(btn)
      await waitFor(() => expect(screen.getByTestId('milp-progress').textContent).toContain('Iteration 2 of 20'))
      const reads = api.state.mock.calls.length
      api.milpStatus.mockResolvedValue(record({ state: 'cancelled', stop: 'cancelled', finished_at: 2 }))
      // the next poll sees the job ended
      await waitFor(() => expect(screen.getByTestId('milp-progress').textContent).toMatch(/was cancelled/), { timeout: 4000 })
      await waitFor(() => expect(api.state.mock.calls.length).toBeGreaterThan(reads))
    })

    it('re-reads the job and the state when its start gets no answer: it may have started', async () => {
      api.state.mockResolvedValue(leastCost())
      api.milpStatus.mockResolvedValue(null)
      api.startMilp.mockRejectedValue({ code: 'ECONNABORTED', message: 'timeout of 900000ms exceeded' })
      renderPanel()
      const btn = await screen.findByRole('button', { name: MILP })
      const reads = { state: api.state.mock.calls.length, milp: api.milpStatus.mock.calls.length }
      api.milpStatus.mockResolvedValue(record({ iteration: null, max_iter: null, best_cost: null,
                                                message: 'the least-cost run first' }))
      await userEvent.click(btn)
      expect(await screen.findByText(/no answer from the backend to the start of the joint optimisation/i)).toBeTruthy()
      await waitFor(() => expect(api.milpStatus.mock.calls.length).toBeGreaterThan(reads.milp))
      await waitFor(() => expect(api.state.mock.calls.length).toBeGreaterThan(reads.state))
      expect((await screen.findByTestId('milp-progress')).textContent).toContain('the least-cost run first')
    })

    it('shows a failed job with its reason and a refused start inline', async () => {
      api.state.mockResolvedValue(leastCost())
      api.milpStatus.mockResolvedValue(record({ state: 'failed', error: 'the MILP solver gave up' }))
      api.startMilp.mockRejectedValue({ response: { status: 409, data: { detail: 'a joint optimisation (MILP) is already running' } } })
      renderPanel()
      expect((await screen.findByTestId('milp-progress')).textContent).toContain('failed: the MILP solver gave up')
      await userEvent.click(screen.getByRole('button', { name: MILP }))
      expect(await screen.findByText(/already running/)).toBeTruthy()
    })
  })
})


describe('the run is a solve-queue job (E2E demo plan 2026-10-14, D1)', () => {
  it('says how many hours of the sizing are done', async () => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ stage: 'size', stage_done: 4, stage_total: 12, hours_done: 17, hours_total: 168 }) })
    renderPanel()
    expect((await screen.findByTestId('campus-run-status')).textContent).toMatch(/step 5 of 12, 17 of 168 hours/)
  })

  const job = (over: Partial<CampusRunJob>): CampusRunJob => ({
    id: 'j1', kind: 'campus', status: 'running', position: null, error: null, enqueued_at: 1, started_at: Date.now() / 1000 - 75,
    finished_at: null, stage: 'island_checks', stage_done: 2, stage_total: 5, ...over,
  })

  it('says it is running, at which stage, asks the user to wait, and aborts through the queue', async () => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ hours_done: 120, hours_total: 504 }) })
    queue.abort.mockResolvedValue({})
    renderPanel()
    const status = await screen.findByTestId('campus-run-status')
    expect(status.textContent).toMatch(/island checks: the frequency check at every hour/)
    expect(status.textContent).toMatch(/step 3 of 5, 120 of 504 hours judged \(equal hours count once\)/)
    expect(status.textContent).toMatch(/a few hours for a plan of a whole year/)
    expect(status.textContent).toMatch(/1:1[45]/)
    const runBtn = screen.getByRole('button', { name: /Running…/ }) as HTMLButtonElement
    expect(runBtn.disabled).toBe(true)
    await userEvent.click(within(status).getByRole('button', { name: /Abort/ }))
    await waitFor(() => expect(queue.abort).toHaveBeenCalledWith('j1'))
  })

  it('names the cuts as their own step', async () => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ stage: 'cuts', stage_done: 3, stage_total: 6 }) })
    renderPanel()
    const status = await screen.findByTestId('campus-run-status')
    expect(status.textContent).toMatch(/the frequency cuts/)
    expect(status.textContent).toMatch(/step 4 of 6/)
  })

  it('says a queued run is waiting, with its place', async () => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ status: 'queued', position: 2, started_at: null, stage: null }) })
    renderPanel()
    const status = await screen.findByTestId('campus-run-status')
    expect(status.textContent).toMatch(/waiting for the solve queue \(#2\)/)
  })

  it('says why the last run failed and that the results are older', async () => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ status: 'failed', error: 'HTTPException: no PCC' }) })
    renderPanel()
    const status = await screen.findByTestId('campus-run-status')
    expect(status.textContent).toMatch(/failed in .* after \d+:\d\d: HTTPException: no PCC/)
    expect(status.textContent).toMatch(/earlier run/)
    expect((screen.getByRole('button', { name: 'Run study' }) as HTMLButtonElement).disabled).toBe(false)
  })

  // #303 review: a GFM-settings job is a campus job, but not a run: the campus
  // results stay current whatever becomes of it.
  it.each<['running' | 'failed' | 'aborted', RegExp]>([
    ['running', /Recommending grid-forming settings.*campus results below are current/],
    ['failed', /grid-forming settings search failed: ContractError: no units.*campus run's results are unchanged/],
    ['aborted', /grid-forming settings search was stopped.*campus run's results are unchanged/],
  ])('a %s GFM-settings job says the campus results are unchanged', async (status, want) => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ status, stage: 'gfm_settings',
                                                             error: status === 'failed' ? 'ContractError: no units' : null }) })
    renderPanel()
    const el = await screen.findByTestId('campus-run-status')
    expect(el.textContent).toMatch(want)
    expect(el.textContent).not.toMatch(/earlier run|previous run/)
  })

  it('shows nothing for a finished run: its results are what shows', async () => {
    api.state.mockResolvedValue({ ...sized(), run_job: job({ status: 'completed', stage: 'done' }) })
    renderPanel()
    await screen.findByTestId('trafo-GRID_IMPORT')
    expect(screen.queryByTestId('campus-run-status')).toBeNull()
  })
})

describe('the study split over three panels (3 → 8 → 10)', () => {
  const YAML_ = 'campus:\n  pcc: x\n'
  beforeEach(() => { api.state.mockResolvedValue({ ...empty, campus_yaml: YAML_ }) })

  it('section 3 holds the grid code, power factor and PCC ownership; the settings and run are not there', async () => {
    renderPanel(OnePart)
    expect(await screen.findByLabelText('Grid code')).toBeTruthy()
    expect(screen.getByLabelText('Connection-agreement power factor')).toBeTruthy()
    expect(screen.getByLabelText('Grid operator pays the bay of the grid connection (not costed)')).toBeTruthy()
    expect(screen.queryByLabelText('Hours per criterion')).toBeNull()
    expect(screen.queryByRole('button', { name: /Run study/ })).toBeNull()
  })

  it('section 8 holds the study settings and the run, not the grid code', async () => {
    renderPanel(StudyOnly)
    expect(await screen.findByLabelText('Hours per criterion')).toBeTruthy()
    expect(screen.getByRole('button', { name: /Run study/ })).toBeTruthy()
    expect(screen.queryByLabelText('Grid code')).toBeNull()
  })

  it('a grid code chosen in section 3 is the project setting, which the run in section 8 takes (GRID-04)', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML_ })
    api.gridCodes.mockResolvedValue({ shipped: { eu_rfg_dcc_ce: 'EU', other_code: 'Other' }, published: [], drafts: [], documents: [], extraction_available: false })
    api.setGridCodeSetting.mockResolvedValue({ id: 'other_code', title: 'Other', source: 'set', missing: false, unreadable: null, process: null, trgc: false })
    api.run.mockResolvedValue(undefined)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><OnePart /><StudyOnly /></QueryClientProvider>)
    expect((await screen.findByTestId('grid-code-source')).textContent).toBe('Default: EU')
    const pick = await screen.findByLabelText('Grid code')
    await waitFor(() => expect((pick as HTMLSelectElement).disabled).toBe(false))
    await userEvent.selectOptions(pick, 'other_code')
    await waitFor(() => expect(api.setGridCodeSetting).toHaveBeenCalledWith('Hub A', 'other_code'))
    await waitFor(() => expect(screen.getByTestId('grid-code-source').textContent).toBe('Set for this project'))
    await userEvent.click(await screen.findByRole('button', { name: /Run study/ }))
    await waitFor(() => expect(api.run).toHaveBeenCalled())
  })

  it('results show only in section 10, and each part links to the next', async () => {
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML_, results: { ...(empty.results ?? {}) } as never })
    renderPanel(OnePart)
    fireEvent.click(await screen.findByTestId('campus-next-inputs'))
    expect(store.activeSlidePanel).toBe('campusStudy')
    cleanup()
    renderPanel(StudyOnly)
    fireEvent.click(await screen.findByTestId('campus-next-study'))
    expect(store.activeSlidePanel).toBe('campusResults')
  })

  it('section 10 without results says so and holds no inputs', async () => {
    renderPanel(ResultsOnly)
    expect(await screen.findByTestId('campus-no-results')).toBeTruthy()
    expect(screen.queryByLabelText('Hours per criterion')).toBeNull()
  })
})


it('words the bought transformer id and retains its raw identity in the tooltip', async () => {
  const state = sized()
  state.results!.investment = [{ need: 'transformer GRID_IMPORT', library_id: 'campus:TR_110_20_63',
    kind: 'transformer', units: 1, length_km: null, invest_period: 2030,
    capex_eur: 0, opex_eur_per_a: 0, annualised_eur_per_a: 0, existing: false, status: 'chosen', reason: null }]
  api.state.mockResolvedValue(state)
  renderPanel()
  const verdict = await screen.findByTestId('trafo-verdict-GRID_IMPORT')
  const asset = within(verdict).getByTitle('campus:TR_110_20_63')
  expect(asset.textContent).toBe('TR 110 20 63')
})

// LC-14 item 5: chat's panel_section scrolls a campus panel to a named section once its data is on screen.
describe('campus panel_section', () => {
  const scrolled: string[] = []
  beforeEach(() => {
    scrolled.length = 0
    Element.prototype.scrollIntoView = function scroll(this: Element) {
      scrolled.push(this.getAttribute('data-panel-section') ?? '')
    }
    api.state.mockResolvedValue({ ...empty, campus_yaml: YAML })
  })

  it.each([
    ['campusElectrical', 'grid_codes', OnePart], ['campusElectrical', 'connection_limits', OnePart],
    ['campusElectrical', 'campus_file', OnePart], ['campusElectrical', 'grid_connection', OnePart],
    ['campusElectrical', 'library', OnePart], ['campusStudy', 'island', StudyOnly], ['campusStudy', 'study_settings', StudyOnly],
  ] as const)('%s scrolls to %s and clears the request', async (panel, section, Panel) => {
    store.panelSectionRequest = { panel, section }
    renderPanel(Panel)
    await waitFor(() => expect(scrolled).toEqual([section]))
    expect(store.panelSectionRequest).toBeNull()
  })

  it('clears a request for a section that is not rendered, without scrolling', async () => {
    api.state.mockResolvedValue(empty)  // no results yet
    store.panelSectionRequest = { panel: 'campusResults', section: 'grid_code_results' }
    renderPanel(ResultsOnly)
    await waitFor(() => expect(store.panelSectionRequest).toBeNull())
    expect(scrolled).toEqual([])
  })

  it('leaves a request for another panel alone', async () => {
    store.panelSectionRequest = { panel: 'gridspine', section: 'readback' }
    renderPanel(StudyOnly)
    await screen.findByText('Island')
    expect(store.panelSectionRequest).not.toBeNull()
    expect(scrolled).toEqual([])
  })
})

describe('a switchgear pass on an assumed highest fault level (E6-24)', () => {
  const ASSUMED = 'The highest grid fault level is assumed (3000 MVA). Enter your grid operator\'s figure in '
    + '“Maximum short-circuit power (MVA)”.'
  const HOLDS = 'This rating holds up to 4100 MVA.'
  const SAID = `${ASSUMED} ${HOLDS}`

  it('never reads as a bare pass, in the scorecard or the short-circuit table', async () => {
    const st = sized()
    st.results!.compliance = [{ check: 'switchgear', status_as_is: 'pass', status_with_measures: 'pass', value: 23.4,
      limit: 25, unit: 'kA', worst_period: 2030, worst_hour: null, clause: 'equipment rating', source: 'assumed',
      detail: `${SAID} every rated bus within its rating`, on_assumed: SAID, on_assumed_with_measures: SAID }]
    st.results!.short_circuit = [{ ...st.results!.short_circuit[0], on_assumed: SAID }]
    st.results!.requirement = { ...st.results!.requirement, assumed_fault_said: ASSUMED }
    api.state.mockResolvedValue(st)
    renderPanel()
    const row = await screen.findByTestId('compliance-switchgear')
    expect(row.textContent!.match(/pass, on 1 assumed value/g)).toHaveLength(2)
    expect(row.textContent).toContain(SAID)
    expect(screen.getByTestId('fault-IT_BUS-2030').querySelector('td:last-child')!.textContent)
      .toBe(`within rating at the assumed level${HOLDS}`)
    expect(screen.getByTestId('fault-assumed').textContent).toBe(ASSUMED)
  })

  it('keeps a failing rating failing, and says it is at the assumed level', async () => {
    const st = sized()
    st.results!.requirement = { ...st.results!.requirement, assumed_fault_rule: 'assumed-fault-level-1',
      assumed_fault_said: ASSUMED }
    st.results!.short_circuit = [{ ...st.results!.short_circuit[0], adequate: false, on_assumed: null }]
    st.results!.compliance = [{ check: 'switchgear', status_as_is: 'fail', status_with_measures: 'fail', value: 43.4,
      limit: 25, unit: 'kA', worst_period: 2030, worst_hour: null, clause: 'equipment rating', source: 'assumed',
      detail: `${ASSUMED} over rating`, on_assumed: ASSUMED, on_assumed_with_measures: ASSUMED }]
    api.state.mockResolvedValue(st)
    renderPanel()
    const row = await screen.findByTestId('fault-IT_BUS-2030')
    expect(row.querySelector('td:last-child')!.textContent).toBe('over rating at the assumed level')
    expect(screen.getByTestId('compliance-switchgear').textContent!.match(/fail, on 1 assumed value/g)).toHaveLength(2)
    expect(screen.getByTestId('compliance-switchgear').textContent).toContain(ASSUMED)
    expect(screen.getByTestId('fault-assumed').textContent).toBe(ASSUMED)
  })
})
