import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import {
  buildEhStudyBody,
  COMPLETENESS_ORDER,
  EMPTY_PACK_FORM,
  certificationPayload,
  completenessRows,
  dtcPlanningCsvRows,
  dtcStressCsvRows,
  reportSummaryCsvRows,
  formFromTemplate,
  leverKeysFor,
  EhReferenceDesignPanel,
  fmeaImportRankingNote,
  fmeaTopCsvRows,
  fmeaTopModes,
  frontierCsvRows,
  frontierPoints,
  hasCertificationBlock,
  hasMultiEnergyBlock,
  gridAreasSummary,
  commonModeLines,
  coptImportSummary,
  fmeaCoptNotes,
  importModelLabel,
  normalisedVerdict,
  lcohChip,
  leverCsvRows,
  leverNote,
  multiEnergyCarrierEntries,
  multiEnergyLoadEntries,
  notEstablishedNotes,
  redundancyCsvRows,
  scrTone,
  statusTone,
  verdictTone,
} from './EhReferenceDesignPanel'
import { ownerWord } from '../../catalogue/fieldWords'
import { downloadCSV, downloadJSON } from './shared'
import { goal } from '../../test/fixtures/reliabilityGoal'

// The site type, targets and draws are the project's one stored goal (W3b-R):
// the panel shows them read-only and sends none of them.
const getReliabilityGoal = vi.fn()
vi.mock('../../api/flow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/flow')>()
  return { ...actual, getReliabilityGoal: (...a: unknown[]) => getReliabilityGoal(...a) }
})

vi.mock('./shared', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./shared')>()
  return { ...actual, downloadCSV: vi.fn(), downloadJSON: vi.fn() }
})

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: vi.fn(),
      startEhStudy: vi.fn(),
      abortEhStudy: vi.fn(),
      getEhReferenceDesign: vi.fn(),
      getEhRedundancy: vi.fn(),
      getEhLevers: vi.fn(),
      getEhDtc: vi.fn(),
      getEhDtcPlanning: vi.fn(),
      getEhReadiness: vi.fn(),
      getEhTemplate: vi.fn(),
    },
  }
})

const REPORT = {
  archetype: 'strong_grid' as const,
  pack_hash: 'abc',
  assumptions_hash: 'def',
  ens_cap_permyriad: 10,
  achieved_ens_permyriad: 8.5,
  cost_at_target_eur: 1_250_000,
  excludes_shed_cost: true,
  completeness: {
    target: 'ok' as const,
    certification: 'skipped' as const,
    cost: 'ok' as const,
    frontier: 'skipped' as const,
    sizing: 'ok' as const,
    redundancy: 'skipped' as const,
    levers: 'skipped' as const,
    dtc: 'skipped' as const,
    fmea_top: 'skipped' as const,
    tea: 'ok' as const,
    gates: 'not_established' as const,
    multi_energy: 'skipped' as const,
  },
  tea: { lcoe_eur_per_mwh: 42, lcoh_eur_per_kg: null, notes: null },
}

const READINESS = {
  archetype: 'weak_flexible',
  pack_values: {
    import_p_nom_mw: 40, import_energy_mwh_per_year: null, mc_seed: 7, dsr_buses: [],
    levers: { storage_duration: true, import_cap: false, import_energy: false, redundancy: false },
  },
  import: { rule: 'eh_role', links: ['import'], applied: true },
  critical_buses: ['hub'],
  dtc: { derivable: true, reason: null },
  scr: { status: 'not_established', note: null, min_scr: null },
  storage_units: 1,
  class_b: { k: 5, closed_import_links: [], error: null },
  mc_boundary: { ok: false, error: 'tag eh_role/eh_poc to certify' },
  budget_solves: 30,
  estimated_solves: 14,
  stages: [
    { stage: 'fmea_top', prediction: 'skipped_budget', solves: 0, basis: 'exact',
      reason: 'needs 21 solves, 9 left' },
    { stage: 'ens_solve', prediction: 'run', solves: 1, basis: 'exact', reason: null },
  ],
  warnings: [],
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <EhReferenceDesignPanel />
    </QueryClientProvider>,
  )
}

async function openPanel() {
  const user = userEvent.setup()
  renderPanel()
  await user.click(screen.getByTestId('eh-reference-design-toggle'))
  return user
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  getReliabilityGoal.mockReset().mockResolvedValue(goal())
  vi.mocked(resultsApi.getEhStudy).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.startEhStudy).mockReset()
    .mockResolvedValue({ status: 'running', study: 'eh_study', archetype: 'strong_grid' })
  vi.mocked(resultsApi.abortEhStudy).mockReset()
    .mockResolvedValue({ status: 'running', aborting: true })
  vi.mocked(resultsApi.getEhReferenceDesign).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhRedundancy).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhLevers).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhDtc).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhDtcPlanning).mockReset().mockResolvedValue(null)
  vi.mocked(resultsApi.getEhReadiness).mockReset().mockResolvedValue(READINESS as never)
  vi.mocked(resultsApi.getEhTemplate).mockReset().mockResolvedValue(null)
  vi.mocked(downloadCSV).mockReset()
  vi.mocked(downloadJSON).mockReset()
})

afterEach(() => { cleanup(); vi.clearAllMocks() })

// UX-flow #16: Reports opens from the sidebar row and the Adequacy tab only.
describe('Reports button (WP7a, removed)', () => {
  it('the reference-design panel has no Reports button of its own', async () => {
    await openPanel()
    expect(screen.queryByTestId('eh-open-reports')).toBeNull()
  })
})

describe('completenessRows', () => {
  it('keeps REPORT_SECTIONS order and appends unknowns', () => {
    const rows = completenessRows({
      gates: 'not_established',
      target: 'ok',
      extra: 'skipped',
    })
    expect(rows.map(r => r.name)).toEqual(['target', 'gates', 'extra'])
    expect(COMPLETENESS_ORDER[0]).toBe('target')
  })

  it('tones ok / skipped / not_established differently', () => {
    // Guided-mode spec §2.9: 'ok' moved from the brand accent to the success token.
    expect(statusTone('ok')).toContain('success')
    expect(statusTone('skipped')).toContain('muted')
    expect(statusTone('not_established')).toContain('warn')
  })
})

describe('frontier / fmea CSV rows', () => {
  it('flattens frontier points and FMEA rows', () => {
    const rep = {
      ...REPORT,
      sections: {
        frontier: { status: 'ok' as const, note: null, payload: { points: [
          { target_permyriad: 10, status: 'ok',
            point: { total_system_cost_eur: 1500, achieved_ens_mwh: 2 } },
          { target_permyriad: 5, status: 'infeasible', point: null },
        ] } },
        fmea_top: { status: 'ok' as const, note: null, payload: { rows: [
          { mode_id: 'a', name: 'a', criticality_eur_per_year: 9,
            occurrence_per_year: 1, severity_eur: 9, delta_eue_mwh: 1 },
        ] } },
      },
    }
    // Merge 2026-09-28: the CSVs carry master's decision-3 columns (shed h,
    // binding, period basis, excl. shed) and the FMEA class / component, now
    // that class-A rows sit beside the Class-B ranking.
    expect(frontierCsvRows([{ target_permyriad: 5, status: 'cost_not_established', cost_reason: 'why' }])[0][2])
      .toBe('Not established: why')
    expect(frontierCsvRows(rep as never)).toEqual([
      [10, 'ok', 1500, 2, '', '', '', 'yes'],
      [5, 'infeasible', '', '', '', '', '', 'yes'],
    ])
    expect(fmeaTopCsvRows(rep as never)).toEqual(
      [[1, 'B', 'Link', 'a', 9, 1, '', 1, 9, '']])
    // C#14: the ΔEUE basis rides beside the ΔEUE.
    expect(fmeaTopCsvRows([{ rank: 1, mode_id: 'm', name: 'tx', failure_class: 'B', component_class: 'Link',
      delta_eue_mwh: 43.8, delta_eue_basis: 'expected_per_year' }])[0].slice(5, 7))
      .toEqual([43.8, 'expected_per_year'])
  })
})

describe('lever names', () => {
  it('every offered lever key has its catalogue name, import_energy included', () => {
    const names = new Set(['strong_grid', 'weak_flexible', 'off_grid'] as const)
    for (const a of names) for (const k of leverKeysFor(a)) expect(ownerWord(k, 'levers')).toBeTruthy()
    expect(ownerWord('import_energy', 'levers')).toBe('Import energy')
  })
})

describe('buildEhStudyBody', () => {
  it('sends only the archetype when the form is blank', () => {
    expect(buildEhStudyBody('strong_grid', EMPTY_PACK_FORM))
      .toEqual({ body: { archetype: 'strong_grid' }, error: null })
  })

  it('omits blank fields and nests the rest', () => {
    const { body, error } = buildEhStudyBody('weak_flexible', {
      ...EMPTY_PACK_FORM,
      ensCap: '5000', loleTarget: ' ', importMw: '80', budget: '12',
      draws: '300', seed: '', dsrBuses: 'flex, crit ', importEnergy: '0',
    })
    expect(error).toBeNull()
    expect(body).toEqual({
      archetype: 'weak_flexible',
      budget_solves: 12,
      pack_overrides: { ens_cap_permyriad: 5000, import_p_nom_mw: 80,
        import_energy_mwh_per_year: 0 },
      mc: { draws: 300 },
      dsr_buses: ['flex', 'crit'],
    })
  })

  it('ignores weak-only knobs for other archetypes', () => {
    const { body } = buildEhStudyBody('off_grid', {
      ...EMPTY_PACK_FORM, importMw: '80', dsrBuses: 'flex', importEnergy: '1000',
    })
    expect(body).toEqual({ archetype: 'off_grid' })
  })

  it('sends a custom stage list that always keeps the required stages', () => {
    const { body } = buildEhStudyBody('strong_grid', {
      ...EMPTY_PACK_FORM, stages: ['frontier'],
    })
    expect(body?.stages).toEqual(['apply_pack', 'ens_solve', 'frontier', 'assemble'])
  })

  it.each([
    ['ensCap', '0', /ENS target/],
    ['ensCap', 'abc', /ENS target/],
    ['loleTarget', '-1', /LOLE target/],
    ['budget', '0', /budget/],
    ['budget', '121', /budget/],
    ['budget', '2.5', /budget/],
    ['draws', '5000', /draws/],
    ['seed', '-3', /seed/],
  ])('rejects %s=%s', (field, value, msg) => {
    const { body, error } = buildEhStudyBody('strong_grid', {
      ...EMPTY_PACK_FORM, [field]: value,
    })
    expect(body).toBeNull()
    expect(error).toMatch(msg)
  })

  it('rejects a negative import energy budget on weak_flexible', () => {
    const { body, error } = buildEhStudyBody('weak_flexible', {
      ...EMPTY_PACK_FORM, importEnergy: '-5',
    })
    expect(body).toBeNull()
    expect(error).toMatch(/import energy budget/)
  })

  it('rejects a zero import cap on weak_flexible', () => {
    const { body, error } = buildEhStudyBody('weak_flexible', {
      ...EMPTY_PACK_FORM, importMw: '0',
    })
    expect(body).toBeNull()
    expect(error).toMatch(/import cap/)
  })

  it.each([
    ['draws', '0', /draws/],
  ])('rejects %s=%s', (field, value, msg) => {
    const { body, error } = buildEhStudyBody('strong_grid', {
      ...EMPTY_PACK_FORM, [field]: value,
    })
    expect(body).toBeNull()
    expect(error).toMatch(msg)
  })
})

describe('verdictTone', () => {
  it('tones pass / fail / inconclusive', () => {
    expect(verdictTone('pass')).toContain('accent')
    expect(verdictTone('fail')).toContain('danger')
    expect(verdictTone('inconclusive')).toContain('warn')
  })
})

describe('notEstablishedNotes', () => {
  it('lists not_established sections with notes, except gates / multi_energy', () => {
    const rows = notEstablishedNotes({
      ...REPORT,
      completeness: {
        target: 'not_established', levers: 'not_established', dtc: 'skipped',
        gates: 'not_established', multi_energy: 'not_established',
        cost: 'not_established',
      },
      sections: {
        target: { status: 'not_established', note: 'infeasible' },
        levers: { status: 'not_established', note: 'budget_solves exhausted' },
        dtc: { status: 'skipped', note: 'not requested' },
        gates: { status: 'not_established', note: 'x' },
        multi_energy: { status: 'not_established', note: 'y' },
        cost: { status: 'not_established', note: null },
      },
    })
    expect(rows).toEqual([
      { name: 'target', note: 'infeasible' },
      { name: 'levers', note: 'budget_solves exhausted' },
    ])
  })
})

describe('EhReferenceDesignPanel', () => {
  it('mounts collapsed and shows empty copy when opened with no study', async () => {
    const user = await openPanel()
    expect(screen.getByTestId('eh-reference-design-panel')).toBeTruthy()
    expect(await screen.findByTestId('eh-not-run')).toBeTruthy()
    expect(screen.queryByTestId('eh-abort')).toBeNull()
    // The goal, read-only, with "›" links to its editors (W3b-R).
    await waitFor(() => expect(screen.getByTestId('eh-goal-values').textContent)
      .toBe('grid connection: strong Assumed · allowed shortfall not set · '
        + 'ENS target off · first look at 500 draws Assumed'))
    expect(screen.getByTestId('eh-archetype').textContent).toMatch(/^Strong grid: /)
    expect(screen.queryByRole('combobox', { name: /archetype/i })).toBeNull()
    expect(screen.getByTestId('eh-goal-change').textContent).toBe('Change in Scenarios & optimisation ›')
    expect(screen.getByTestId('eh-goal-site').textContent).toBe('Site type in Connection & grid ›')
    void user
  })

  it('the goal links open its editors in place, with a way back (W3b-R)', async () => {
    useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'results', flowReturn: null,
      solverBlockRequest: null })
    const user = await openPanel()
    await user.click(await screen.findByTestId('eh-goal-change'))
    expect(useUIStore.getState()).toMatchObject({ uiMode: 'expert', activeSlidePanel: 'simparams',
      solverBlockRequest: 'goal' })
    expect(useUIStore.getState().flowReturn?.panel).toBe('results')
    useUIStore.setState({ activeSlidePanel: 'results', flowReturn: null })
    await user.click(screen.getByTestId('eh-goal-site'))
    expect(useUIStore.getState()).toMatchObject({ uiMode: 'expert', activeSlidePanel: 'campusElectrical' })
    expect(useUIStore.getState().flowReturn?.panel).toBe('results')
  })

  it('every blank pack field shows the pack\'s own value with its unit (template-e2e 65)', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'stored'] }))
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue({
      ...READINESS, pack_values: {
        import_p_nom_mw: 40, import_energy_mwh_per_year: 5000, mc_seed: 7, dsr_buses: [],
        levers: { storage_duration: true, import_cap: false, import_energy: false, redundancy: true },
      } } as never)
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    const ph = async (id: string, want: string) => await waitFor(() =>
      expect((screen.getByTestId(id) as HTMLInputElement).placeholder).toBe(want))
    await ph('eh-pack-import-mw', '40 MW')
    await ph('eh-pack-import-energy', '5000 MWh/yr')
    await ph('eh-pack-seed', '7')
    await ph('eh-pack-dsr-buses', 'none')
    const sel = (k: string) => (screen.getByTestId(`eh-pack-lever-${k}`) as HTMLSelectElement)
      .options[0].textContent
    expect(sel('storage_duration')).toBe('pack: on')
    expect(sel('import_cap')).toBe('pack: off')
    expect(sel('import_energy')).toBe('pack: off')
    expect(sel('redundancy')).toBe('pack: on')
  })

  it('pack placeholders: no cap, a pack without an import cap, and named DSR buses (template-e2e 65)', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'stored'] }))
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue({
      ...READINESS, pack_values: {
        import_p_nom_mw: null, import_energy_mwh_per_year: null, mc_seed: 3,
        dsr_buses: ['it_bus', 'cool_bus'],
        levers: { storage_duration: false, import_cap: true, import_energy: true, redundancy: false },
      } } as never)
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    const ph = async (id: string, want: string) => await waitFor(() =>
      expect((screen.getByTestId(id) as HTMLInputElement).placeholder).toBe(want))
    await ph('eh-pack-import-energy', 'no cap')
    await ph('eh-pack-import-mw', 'pack value')
    await ph('eh-pack-seed', '3')
    await ph('eh-pack-dsr-buses', 'it_bus, cool_bus')
    const sel = (k: string) => (screen.getByTestId(`eh-pack-lever-${k}`) as HTMLSelectElement)
      .options[0].textContent
    expect(sel('storage_duration')).toBe('pack: off')
    expect(sel('import_cap')).toBe('pack: on')
    expect(sel('import_energy')).toBe('pack: on')
    expect(sel('redundancy')).toBe('pack: off')
  })

  it('sends pack settings and blocks Run on an invalid value', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'stored'],
      target_lole_h: [3, 'stored'], ens_cap_permyriad: [5, 'stored'], mc_draws: [800, 'stored'] }))
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    // The goal fields are not pack settings any more (W3b-R).
    expect(screen.queryByTestId('eh-pack-ens-cap')).toBeNull()
    expect(screen.queryByTestId('eh-pack-lole-target')).toBeNull()
    expect(screen.queryByTestId('eh-pack-draws')).toBeNull()
    await user.type(await screen.findByTestId('eh-pack-import-mw'), '0')
    const run = screen.getByTestId('eh-run') as HTMLButtonElement
    expect(run.disabled).toBe(true)
    expect(run.getAttribute('title')).toMatch(/import cap/)
    await user.clear(screen.getByTestId('eh-pack-import-mw'))
    await user.type(screen.getByTestId('eh-pack-import-mw'), '80')
    await waitFor(() => expect(run.disabled).toBe(false))
    await user.click(run)
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledWith({
      pack_overrides: { import_p_nom_mw: 80 },
    }))
  })

  it('a blank pack field shows the pack\'s value with its unit and an Assumed chip; typing hides it, clearing brings it back (template-e2e 20)', async () => {
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    const budget = await screen.findByTestId('eh-pack-budget') as HTMLInputElement
    await waitFor(() => expect(budget.placeholder).toBe('30 solves'))
    expect(screen.getByTestId('eh-pack-budget-label').textContent).toContain('Budget (LP solves)')
    expect(screen.getByTestId('eh-pack-budget-assumed').dataset.state).toBe('assumed')
    // the pack's own seed from the readiness read (template-e2e 65), still with the chip
    await waitFor(() => expect((screen.getByTestId('eh-pack-seed') as HTMLInputElement).placeholder).toBe('7'))
    expect(screen.getByTestId('eh-pack-seed-assumed')).toBeTruthy()
    await user.type(budget, '12')
    expect(screen.queryByTestId('eh-pack-budget-assumed')).toBeNull()
    await user.clear(budget)
    expect(screen.getByTestId('eh-pack-budget-assumed')).toBeTruthy()
    await waitFor(() => expect(budget.placeholder).toBe('30 solves'))
  })

  it('the unchosen DtC attribution, levers and stages read as assumed, never "(default)", under one key line (template-e2e 20)', async () => {
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    const settings = await screen.findByTestId('eh-pack-settings')
    expect(settings.textContent).not.toContain('(default)')
    expect(screen.getByTestId('eh-pack-key').textContent)
      .toBe("Assumed the archetype pack's own value, used while a field is blank. Type a value to set your own.")
    const dtc = screen.getByTestId('eh-pack-dtc-attribution') as HTMLSelectElement
    expect(dtc.selectedOptions[0].textContent).toBe('By bus')
    expect(screen.getByTestId('eh-pack-dtc-attribution-assumed')).toBeTruthy()
    await user.selectOptions(dtc, 'per_load')
    expect(screen.queryByTestId('eh-pack-dtc-attribution-assumed')).toBeNull()
    expect(screen.getByTestId('eh-pack-lever-redundancy-assumed')).toBeTruthy()
    const leverRow = screen.getByTestId('eh-pack-levers').textContent ?? ''
    const levers = screen.getByTestId('eh-pack-levers')
    for (const k of ['storage_duration', 'import_cap', 'redundancy'] as const) {
      expect(levers.textContent).toContain(ownerWord(k, 'levers')!)
    }
    expect(leverRow).not.toMatch(/storage_duration|import_cap|import_energy|redundancy/)
    await user.selectOptions(screen.getByTestId('eh-pack-lever-redundancy'), 'on')
    expect(screen.queryByTestId('eh-pack-lever-redundancy-assumed')).toBeNull()
    expect(screen.getByTestId('eh-pack-stages-assumed')).toBeTruthy()
    await user.click(screen.getByTestId('eh-pack-stages-default'))
    expect(screen.queryByTestId('eh-pack-stages-assumed')).toBeNull()
  })

  it('says how many links the study may sweep once the plan is sized', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue(
      { ...READINESS, class_b: { ...READINESS.class_b, k: 1, unsized: 20 } } as never)
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'stored'] }))
    await openPanel()
    expect((await screen.findByTestId('eh-readiness-solves')).textContent)
      .toMatch(/Class-B Links 1, up to 21 once the plan is sized$/)
  })

  it('shows readiness for the stored site type before Run', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'stored'] }))
    await openPanel()
    const box = await screen.findByTestId('eh-readiness')
    expect(box.textContent).toMatch(/import/)
    expect(screen.getByTestId('eh-readiness-solves').textContent).toMatch(/14 \/ 30.*Class-B Links 5$/)
    expect(screen.queryByTestId('eh-readiness-time')).toBeNull()
    expect(screen.getByTestId('eh-readiness-boundary').textContent).toMatch(/eh_role/)
    expect(screen.getByTestId('eh-readiness-skipped').textContent)
      .toMatch(/fmea_top — skipped \(budget\): needs 21 solves/)
    await waitFor(() => expect(resultsApi.getEhReadiness)
      .toHaveBeenCalledWith('weak_flexible', undefined, undefined, {}))
  })

  it('labels every non-run prediction, including may-skip after an estimate', async () => {
    vi.mocked(resultsApi.getEhReadiness).mockResolvedValue({
      ...READINESS,
      stages: [
        { stage: 'apply_pack', prediction: 'run', solves: 0, basis: 'exact', reason: null },
        { stage: 'redundancy', prediction: 'run', solves: 4, basis: 'upper_bound', reason: null },
        { stage: 'levers', prediction: 'may_skip_budget', solves: 0, basis: 'exact',
          reason: 'budget_solves exhausted before this stage' },
        { stage: 'dtc_stress', prediction: 'not_reached', solves: 0, basis: 'exact',
          reason: 'apply_pack fails' },
      ],
    } as never)
    await openPanel()
    const list = await screen.findByTestId('eh-readiness-skipped')
    expect(list.textContent).toMatch(/levers — may skip \(budget\)/)
    expect(list.textContent).toMatch(/dtc_stress — not reached: apply_pack fails/)
    expect(list.textContent).not.toMatch(/redundancy/)
  })

  it('does not ask for readiness while a study runs', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue(
      { status: 'running', study: 'eh_study', archetype: 'strong_grid' } as never)
    await openPanel()
    await waitFor(() => expect(resultsApi.getEhStudy).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 50))
    expect(resultsApi.getEhReadiness).not.toHaveBeenCalled()
  })

  it('debounces the budget before asking for readiness', async () => {
    const user = await openPanel()
    await waitFor(() => expect(resultsApi.getEhReadiness)
      .toHaveBeenCalledWith('strong_grid', undefined, undefined, {}))
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    await user.type(screen.getByTestId('eh-pack-budget'), '25')
    await waitFor(() => expect(resultsApi.getEhReadiness)
      .toHaveBeenCalledWith('strong_grid', 25, undefined, {}), { timeout: 2000 })
    expect(resultsApi.getEhReadiness).not.toHaveBeenCalledWith(
      'strong_grid', 2, undefined, {})
  })

  it('starts a study without the goal fields: the backend fills the stored site type', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'stored'] }))
    const user = await openPanel()
    await waitFor(() => expect((screen.getByTestId('eh-run') as HTMLButtonElement).disabled).toBe(false))
    await user.click(screen.getByTestId('eh-run'))
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledTimes(1))
    expect(vi.mocked(resultsApi.startEhStudy).mock.calls[0][0]).toEqual({})
  })

  it('waits for the goal before it can run', async () => {
    getReliabilityGoal.mockReturnValue(new Promise(() => {}))
    await openPanel()
    await new Promise(r => setTimeout(r, 20))
    expect((screen.getByTestId('eh-run') as HTMLButtonElement).disabled).toBe(true)
  })

  it('offers Abort only while running and calls the abort route', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    await waitFor(() => expect(resultsApi.getEhStudy).toHaveBeenCalled())
    expect(screen.queryByTestId('eh-abort')).toBeNull()
    cleanup()

    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'running', study: 'eh_study', archetype: 'strong_grid', report: null,
    } as never)
    const user = await openPanel()
    await user.click(await screen.findByTestId('eh-abort'))
    await waitFor(() => expect(resultsApi.abortEhStudy).toHaveBeenCalledTimes(1))
  })

  it('says in words that a target solved without a cost, and why', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid',
      report: { ...REPORT, sections: { frontier: { status: 'ok', payload: { points: [
        { target_permyriad: 5, status: 'cost_not_established', cost_reason: 'the solve did not return a usable cost',
          point: { achieved_ens_mwh: 7.25, achieved_shed_hours: 3.5, total_system_cost_eur: null } }] } } } },
    } as never)
    await openPanel()
    const row = await screen.findByTestId('eh-frontier-row-0')
    expect(row.textContent).toContain('cost not established')
    expect(row.textContent).toContain('3.5')
    expect(screen.queryByText(/cost_not_established/)).toBeNull()
    expect(screen.getByTestId('eh-frontier-cost-reason').textContent)
      .toBe('Cost not established: the solve did not return a usable cost.')
  })

  it('names the battery wear inside the study cost, and nothing when there is none', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: { ...REPORT, battery_wear_eur: 107_455 },
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-report-cost')).textContent).toMatch(/incl\. €.*battery wear, not a payment/)
    expect(screen.getByTestId('eh-report-lcoe').textContent).toContain('incl. wear')
    expect(reportSummaryCsvRows({ ...REPORT, battery_wear_eur: 107_455 } as never))
      .toContainEqual(['headline', 'battery_wear_eur', 107_455])
    cleanup()
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    await screen.findByTestId('eh-report-cost')
    expect(screen.queryByTestId('eh-report-wear')).toBeNull()
    expect(screen.queryByTestId('eh-report-precision')).toBeNull()
    expect(screen.queryByTestId('eh-report-process-plan')).toBeNull()
  })

  it.each([[0.02, 'text-muted'], [0.16, 'text-warn'], [null, 'text-warn']])('warns when the plan is far or unknown from the best one (%s)', async (gap, tone) => {
    const process_plan = { state: 'real_starts', gap, gap_eur: null, text: 'Process units are planned with real starts and stops.' }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: { ...REPORT, process_plan },
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-report-process-plan')).className).toContain(tone)
  })

  it('says beside the cost how far a plan with real starts can be from the best one', async () => {
    const process_plan = { state: 'real_starts', gap: 8.04e-4, gap_eur: 101_200, text: 'Process units are planned with real starts and stops.' }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: { ...REPORT, process_plan },
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-report-cost')).textContent).toContain('at most 0.08 % above the best plan')
    expect(screen.getByTestId('eh-report-process-plan').textContent).toBe(process_plan.text)
    expect(reportSummaryCsvRows({ ...REPORT, process_plan } as never))
      .toContainEqual(['headline', 'process_plan', process_plan.text])
  })

  it('renders report headlines and completeness when done', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    expect(await screen.findByTestId('eh-report')).toBeTruthy()
    expect(screen.getByTestId('eh-report-archetype').textContent).toMatch(/strong_grid/)
    expect(screen.getByTestId('eh-report-ens-cap').textContent).toMatch(/10/)
    expect(screen.getByTestId('eh-report-cost').textContent).toMatch(/€/)
    expect(screen.getByTestId('eh-report-lcoe').textContent).toMatch(/Cost per MWh served \(study\) €.*\/MWh/)
    expect(screen.getByTestId('eh-section-target').getAttribute('data-status'))
      .toBe('ok')
    expect(screen.getByTestId('eh-section-frontier').getAttribute('data-status'))
      .toBe('skipped')
    expect(screen.getByTestId('eh-section-gates').getAttribute('data-status'))
      .toBe('not_established')
  })

  it('shows a failed study error beside its partial report, with reasons', async () => {
    const why = "ens_solve warning:infeasible — the pack's ENS target cannot be met"
    const failedReport = {
      ...REPORT,
      achieved_ens_permyriad: null,
      cost_at_target_eur: null,
      tea: null,
      completeness: { ...REPORT.completeness, target: 'not_established' as const },
      sections: {
        target: { status: 'not_established' as const, note: why },
        gates: { status: 'not_established' as const, note: 'gates own note' },
      },
      pipeline: { aborted: false, solves_consumed: 1, budget_solves: 30 },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'failed', study: 'eh_study', archetype: 'weak_flexible',
      report: failedReport, error: why,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-error')).textContent).toMatch(/infeasible/)
    expect(screen.queryByTestId('eh-aborted')).toBeNull()
    expect(screen.getByTestId('eh-section-note-target').textContent).toMatch(/infeasible/)
    expect(screen.queryByTestId('eh-section-note-gates')).toBeNull()
    expect(screen.getByTestId('eh-section-target').getAttribute('title')).toBe(why)
    expect(screen.getByTestId('eh-report-solves').textContent).toMatch(/1 \/ 30/)
  })

  it('shows MC LOLE per year with its CI and the reliability verdict', async () => {
    const certReport = {
      ...REPORT,
      mc_lole_h: 12.5,
      certified: false,
      completeness: { ...REPORT.completeness, certification: 'ok' as const },
      sections: {
        certification: {
          status: 'ok' as const,
          note: null,
          payload: {
            verdict: 'fail', horizon_years: 0.5, lole_h_per_year: 12.5,
            lole_ci: [5.0, 7.5], target_lole_h: 3,
          },
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'off_grid', report: certReport,
    } as never)
    await openPanel()
    const lole = await screen.findByTestId('eh-report-lole')
    // CI is per horizon on the wire; shown per year (÷ horizon_years).
    expect(lole.textContent).toMatch(/12\.50 h\/yr/)
    expect(lole.textContent).toMatch(/10\.00.15\.00/)
    const verdict = screen.getByTestId('eh-certification-verdict')
    expect(verdict.getAttribute('data-verdict')).toBe('fail')
    expect(verdict.textContent).toMatch(/reliability goal not reached/i)
    expect(verdict.textContent).toMatch(/3 h\/yr/)
    expect(screen.getByTestId('eh-section-certification').getAttribute('data-status'))
      .toBe('ok')
  })

  it('shows no LOLE block when certification did not run', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    await screen.findByTestId('eh-report')
    expect(screen.queryByTestId('eh-report-lole')).toBeNull()
    expect(screen.queryByTestId('eh-certification-verdict')).toBeNull()
  })

  it('renders the frontier and FMEA top-N tables with CSV export', async () => {
    const rep = {
      ...REPORT,
      completeness: { ...REPORT.completeness, frontier: 'ok' as const, fmea_top: 'ok' as const },
      sections: {
        frontier: {
          status: 'ok' as const, note: null,
          payload: {
            pack_target_permyriad: 10,
            knee_index: 0,
            points: [
              { target_permyriad: 20, status: 'ok',
                point: { total_system_cost_eur: 1000, achieved_ens_mwh: 5 } },
              { target_permyriad: 10, status: 'ok',
                point: { total_system_cost_eur: 1500, achieved_ens_mwh: 2 } },
              { target_permyriad: 5, status: 'infeasible', point: null },
            ],
          },
        },
        fmea_top: {
          status: 'ok' as const, note: 'Link-primary residual risk',
          payload: {
            k_links: 3,
            unsolved: [{ id: 'feed2', status: 'infeasible' }],
            rows: [
              { mode_id: 'feed1', name: 'feed1', criticality_eur_per_year: 900,
                occurrence_per_year: 7.3, severity_eur: 123, delta_eue_mwh: 4 },
            ],
          },
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: rep,
    } as never)
    const user = await openPanel()
    const fr = await screen.findByTestId('eh-frontier')
    expect(fr.textContent).toMatch(/infeasible/)
    expect(screen.getByTestId('eh-frontier-row-1').getAttribute('data-pack-target'))
      .toBe('true')
    expect(screen.getByTestId('eh-fmea-top').textContent).toMatch(/feed1/)
    expect(screen.getByTestId('eh-fmea-unsolved').textContent).toMatch(/feed2 \(infeasible\)/)
    // Owner's Q3 rule (2026-09-29): this fixture has only TWO solved points,
    // so its stored knee_index 0 is not a knee — no row is marked and the
    // knee note says why. (Before the rule this pinned a 2-point knee.)
    expect(screen.queryByTestId('eh-frontier-knee')).toBeNull()
    expect(screen.getByTestId('eh-frontier-row-0').getAttribute('data-knee')).toBe('false')
    expect(screen.getByTestId('eh-frontier-knee-note').textContent)
      .toMatch(/needs at least 3 solved points/)
    await user.click(screen.getByTestId('eh-frontier-csv'))
    await user.click(screen.getByTestId('eh-fmea-top-csv'))
    expect(downloadCSV).toHaveBeenCalledWith(
      'eh-frontier.csv', expect.any(Array), frontierCsvRows(rep as never))
    expect(downloadCSV).toHaveBeenCalledWith(
      'eh-fmea-top.csv', expect.any(Array), fmeaTopCsvRows(rep as never))
  })

  it('shows study-level notes (e.g. the DSR preflight)', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible',
      report: { ...REPORT, notes: ['DSR stays OFF (never applied globally)'] },
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-report-notes')).textContent)
      .toMatch(/DSR stays OFF/)
  })

  it('renders no notes block when the report has none', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid',
      report: { ...REPORT, notes: [] },
    } as never)
    await openPanel()
    await screen.findByTestId('eh-report')
    expect(screen.queryByTestId('eh-report-notes')).toBeNull()
  })

  it('hides the previous report and tables while a new study runs', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValueOnce({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: null,
    } as never).mockResolvedValue({
      status: 'running', study: 'eh_study', archetype: 'off_grid', report: null,
    } as never)
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(REPORT as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue({
      kind: 'storage_duration', options: [{ kind: 'storage_duration', value: 4, status: 'ok' }],
    } as never)
    const user = await openPanel()
    expect(await screen.findByTestId('eh-report')).toBeTruthy()
    await user.click(screen.getByTestId('eh-run'))
    await screen.findByTestId('eh-abort')
    expect(screen.queryByTestId('eh-report')).toBeNull()
    expect(screen.queryByTestId('eh-levers')).toBeNull()
  })

  it('says a stopped study is stopped', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'aborted', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    const note = (await screen.findByTestId('eh-aborted')).textContent ?? ''
    expect(note).toMatch(/stopped/i)
  })

  it('surfaces a mesh blocker from start errors', async () => {
    const e = new Error('Request failed with status code 409') as Error & {
      response?: { status: number; data: { detail: string } }
    }
    e.response = {
      status: 409,
      data: { detail: 'a frontier study is running — wait for it to finish' },
    }
    vi.mocked(resultsApi.startEhStudy).mockRejectedValue(e)
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-run'))
    const blocked = await screen.findByTestId('eh-blocked')
    expect(blocked.textContent).toMatch(/frontier/i)
  })
})

describe('SCR / EMT dynamics gate (P9)', () => {
  it('tones pass / warn / fail differently', () => {
    expect(scrTone('pass')).toContain('accent')
    expect(scrTone('warn')).toContain('warn')
    expect(scrTone('fail')).toContain('danger')
  })

  it('renders SCR warn + EMT recommended + min SCR from sections payload', async () => {
    const report = {
      ...REPORT,
      archetype: 'weak_flexible' as const,
      completeness: { ...REPORT.completeness, gates: 'ok' as const },
      gates: { scr: 'warn' as const, emt_recommended: true },
      sections: {
        gates: {
          status: 'ok' as const,
          payload: {
            method: 'eh_sk_mva_proxy',
            pass_scr: 3,
            min_scr: 2.5,
            min_bus: 'poc',
            warn_only: true,
          },
          note: 'SCR warn at poc (min SCR=2.5, threshold=3; warn-only thin slice)',
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    const block = await screen.findByTestId('eh-gates')
    expect(block).toBeTruthy()
    expect(screen.getByTestId('eh-gates-scr').textContent).toMatch(/warn/i)
    expect(screen.getByTestId('eh-gates-scr').getAttribute('data-scr')).toBe('warn')
    expect(screen.getByTestId('eh-gates-emt').textContent).toMatch(/yes|recommended/i)
    expect(screen.getByTestId('eh-gates-min-scr').textContent).toMatch(/2\.5/)
    expect(screen.getByTestId('eh-gates-note').textContent).toMatch(/warn-only/i)
  })

  it('renders SCR pass with EMT not recommended', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, gates: 'ok' as const },
      gates: { scr: 'pass' as const, emt_recommended: false },
      sections: {
        gates: {
          status: 'ok' as const,
          payload: { method: 'eh_sk_mva_proxy', min_scr: 4.2, pass_scr: 3 },
          note: null,
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-gates-scr')).getAttribute('data-scr'))
      .toBe('pass')
    expect(screen.getByTestId('eh-gates-emt').textContent).toMatch(/no/i)
    expect(screen.queryByTestId('eh-gates-note')).toBeNull()
  })

  it('does not invent SCR values when gates section is skipped', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    await screen.findByTestId('eh-report')
    expect(screen.queryByTestId('eh-gates')).toBeNull()
    expect(screen.queryByTestId('eh-gates-scr')).toBeNull()
  })

  it('shows section note alone when gates are not_established without values', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, gates: 'not_established' as const },
      gates: null,
      sections: {
        gates: {
          status: 'not_established' as const,
          payload: null,
          note: 'no eh_poc buses tagged for SCR gate',
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    expect(await screen.findByTestId('eh-gates')).toBeTruthy()
    expect(screen.queryByTestId('eh-gates-scr')).toBeNull()
    expect(screen.getByTestId('eh-gates-note').textContent)
      .toMatch(/no eh_poc/i)
  })
})


describe('EH sibling table CSV helpers', () => {
  it('maps redundancy options including selection', () => {
    const rows = redundancyCsvRows({
      options: [
        { scenario_id: 'base', status: 'ok', cost_at_target_eur: 100,
          achieved_ens_mwh: 1, meets_target: true },
        { scenario_id: 'n1_generation', status: 'ok', cost_at_target_eur: 120,
          achieved_ens_mwh: 0.5, meets_target: true },
      ],
      selection: { selected_id: 'base' },
    })
    expect(rows[0]).toEqual(['base', 'ok', 100, 1, 'yes', 'selected', ''])
    expect(rows[1][5]).toBe('')
  })

  it('maps lever and DtC rows', () => {
    expect(leverCsvRows({
      options: [{
        kind: 'storage_duration', value: 4, unit: 'h', status: 'ok',
        cost_at_target_eur: 50, achieved_ens_mwh: 0, meets_target: true,
      }],
    })[0][0]).toBe('storage_duration')
    expect(dtcStressCsvRows({
      contingencies: [{
        contingency: 'import', status: 'ok',
        critical_unserved_mwh: 2, noncritical_unserved_mwh: 9,
      }],
    })[0][0]).toBe('import')
    expect(dtcPlanningCsvRows({
      contingencies: [{
        contingency: 'import', status: 'optimal',
        cost_at_target_eur: 200, built_p_nom_mw: 15,
      }],
    })[0][3]).toBe(15)
  })
})

describe('leverNote — an import cap on a connection the solve sizes (E8-11)', () => {
  const row = { kind: 'import_cap', value: 80, unit: 'MW', status: 'ok', meets_target: true, cost_at_target_eur: 1 }
  const note = (o: Parameters<typeof leverNote>[0]) =>
    leverCsvRows({ options: [o] } as Parameters<typeof leverCsvRows>[0])[0].at(-1)

  it('shows the solved size beside the cap, in the table and the CSV', () => {
    const o = { ...row, solved_sizes_mw: { import: 29.999999 } }
    expect(leverNote(o)).toBe('meets · solved size 30 MW')
    expect(leverNote({ ...o, meets_target: false })).toBe('miss · solved size 30 MW')
    expect(leverNote({ ...o, meets_target: null })).toBe('solved size 30 MW')
    expect(note(o)).toBe('solved size 30 MW')
    expect(note(row)).toBe('')
    expect(leverNote({ ...row, solved_sizes_mw: { A: 30, B: 20 } })).toBe('meets · solved sizes: “A” 30 MW, “B” 20 MW')
  })

  it('gives the solved size as a sentence after one', () => {
    const o = { ...row, exceeds_pack_cap: true, solved_sizes_mw: { import: 30 } as Record<string, number>,
      autonomy_note: "above the connection's current 40 MW rating: the pack does not permit this plan" }
    const said = "Meets, but above the connection's current 40 MW rating: the pack does not permit this plan."
    expect(leverNote(o)).toBe(`${said} Solved size: 30 MW.`)
    expect(leverNote({ ...o, solved_sizes_mw: { A: 30, B: 20 } })).toBe(`${said} Solved sizes: “A” 30 MW, “B” 20 MW.`)
    expect(note(o)).toBe(leverNote(o))
  })

  it('says a cap above the largest size has no effect, never that it is not permitted', () => {
    const o = { ...row, exceeds_pack_cap: false, cap_without_effect_mw: { import: 62 } as Record<string, number> }
    expect(leverNote(o)).toBe('meets · this cap has no effect: the connection may be 62 MW at most')
    expect(note(o)).toBe('this cap has no effect: the connection may be 62 MW at most')
    expect(leverNote({ ...o, solved_sizes_mw: { import: 30 } }))
      .toBe('meets · this cap has no effect: the connection may be 62 MW at most · solved size 30 MW')
    expect(leverNote({ ...o, cap_without_effect_mw: { A: 62, B: 20 } }))
      .toBe('meets · this cap has no effect: “A” may be 62 MW and “B” 20 MW at most')
  })

  it('says that a cap of 0 MW means no import and that the connection keeps its size and cost', () => {
    const o = { ...row, value: 0, solved_sizes_mw: { import: 40 } as Record<string, number> }
    expect(leverNote(o)).toBe('meets · no import, but the connection keeps its size of 40 MW and its cost')
    expect(leverNote({ ...o, meets_target: false })).toBe('miss · no import, but the connection keeps its size of 40 MW and its cost')
    expect(note(o)).toBe('no import, but the connection keeps its size of 40 MW and its cost')
    expect(leverNote({ ...o, solved_sizes_mw: { A: 30, B: 20 } }))
      .toBe('meets · no import, but the connections keep their sizes and their costs: “A” 30 MW, “B” 20 MW')
    expect(leverNote({ ...o, solved_sizes_mw: null })).toBe('meets')
  })

  it('says why a cap was not solved, ending in one full stop', () => {
    const o = { ...row, status: 'refused', meets_target: null, cost_at_target_eur: null,
      refusal: 'the minimum size of “import” is 50 MW, above this cap' }
    expect(leverNote(o)).toBe('Not solved: the minimum size of “import” is 50 MW, above this cap.')
    expect(leverNote({ ...o, refusal: 'Unset the margin.' })).toBe('Not solved: Unset the margin.')
    expect(note(o)).toBe(leverNote(o))
  })
})

describe('leverNote — a row the pack does not permit (te 49)', () => {
  const NOTE = "above the connection's current 40 MW rating: the pack does not permit this plan"
  const MEETS = `Meets, but ${NOTE}.`
  const MISSES = `Misses, and is ${NOTE}.`
  const capped = {
    kind: 'import_cap', value: 50, unit: 'MW', status: 'ok',
    cost_at_target_eur: 31.8e6, achieved_ens_mwh: 0, meets_target: true,
    exceeds_pack_cap: true, autonomy_note: NOTE,
  }

  it('says in the Note column that the pack does not permit a meeting row', () => {
    expect(leverNote(capped)).toBe(
      "Meets, but above the connection's current 40 MW rating: the pack does not permit this plan.")
  })

  it('says it for a missing row', () => {
    expect(leverNote({ ...capped, meets_target: false })).toBe(
      "Misses, and is above the connection's current 40 MW rating: the pack does not permit this plan.")
  })

  it('says it without the engine note or a verdict', () => {
    expect(leverNote({ ...capped, autonomy_note: null })).toBe('Meets, but the pack does not permit this plan.')
    expect(leverNote({ ...capped, autonomy_note: null, meets_target: false }))
      .toBe('Misses, and the pack does not permit this plan.')
    expect(leverNote({ ...capped, meets_target: null })).toBe(`A${NOTE.slice(1)}.`)
  })

  it('keeps meets / miss / ineffective for permitted rows', () => {
    expect(leverNote({ ...capped, exceeds_pack_cap: false, autonomy_note: null })).toBe('meets')
    expect(leverNote({ ...capped, exceeds_pack_cap: null, meets_target: false })).toBe('miss')
    expect(leverNote({ ...capped, exceeds_pack_cap: false, meets_target: null })).toBe('')
    expect(leverNote({ ...capped, exceeds_pack_cap: false, ineffective: true, ineffective_reason: 'no-op' }))
      .toBe('no-op')
  })

  it('says it on an ineffective row too', () => {
    expect(leverNote({ ...capped, ineffective: true, ineffective_reason: 'no-op' })).toBe(`no-op, and ${NOTE}.`)
  })

  it('writes the same sentence in the CSV note column', () => {
    const rows = leverCsvRows({ options: [capped, { ...capped, meets_target: false }] })
    expect(rows[0][6]).toBe('yes')
    expect(rows[0][7]).toBe(MEETS)
    expect(rows[1][7]).toBe(MISSES)
    expect(leverCsvRows({ options: [{ ...capped, exceeds_pack_cap: false }] })[0][7]).toBe('')
    expect(leverCsvRows({ options: [{ ...capped, exceeds_pack_cap: false }], stale: true })[0][7])
      .toBe('From the last study run, before the latest solve.')
  })
})

describe('EhReferenceDesignPanel — sibling tables', () => {
  const RED = {
    options: [
      { scenario_id: 'base', status: 'ok', cost_at_target_eur: 1e6,
        achieved_ens_mwh: 1, meets_target: true },
      { scenario_id: 'parallel_storage', status: 'ok', cost_at_target_eur: 1.2e6,
        achieved_ens_mwh: 0.5, meets_target: true },
    ],
    selection: { selected_id: 'base' },
  }
  const LEV = {
    kind: 'storage_duration',
    options: [
      { kind: 'storage_duration', value: 2, unit: 'h', status: 'ok',
        cost_at_target_eur: 900000, meets_target: true },
      { kind: 'storage_duration', value: 8, unit: 'h', status: 'ok',
        cost_at_target_eur: 1100000, meets_target: true },
    ],
    skipped_kinds: ['import_cap:no import Links'],
  }
  const DTC = {
    attribution: 'bus_aggregate_not_per_load',
    contingencies: [{
      contingency: 'grid_import', status: 'ok',
      critical_unserved_mwh: 3, noncritical_unserved_mwh: 12,
    }],
  }
  const DTC_PLAN = {
    mode: 'planning',
    contingencies: [{
      contingency: 'grid_import', status: 'optimal',
      cost_at_target_eur: 2e6, built_p_nom_mw: 40,
    }],
  }

  it('names the options that the chosen one is not decided against', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhRedundancy).mockResolvedValue({
      ...RED, selection: { ...RED.selection, undecided_with: ['n1'] },
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-redundancy-undecided')).textContent).toMatch(/^The selected option is not decided against “n1”/)
  })

  it('says why no redundancy option is chosen', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhRedundancy).mockResolvedValue({
      ...RED, selection: null, selection_error: 'No option is chosen, because “n1” could not be compared',
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-redundancy-none')).textContent).toContain('“n1” could not be compared')
    expect(screen.queryByTestId('eh-redundancy-selected')).toBeNull()
  })

  it('shows beside the selected option and the levers that only some plans keep the reserves', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhRedundancy).mockResolvedValue({ ...RED, reserves_note: 'Note one.' } as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue({ ...LEV, reserves_note: 'Note two.' } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-redundancy-reserves')).textContent).toBe('Note one.')
    expect(screen.getByTestId('eh-levers-reserves').textContent).toBe('Note two.')
  })

  it('renders redundancy / levers / DtC tables when GETs return data', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhRedundancy).mockResolvedValue(RED as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue(LEV as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue(DTC as never)
    vi.mocked(resultsApi.getEhDtcPlanning).mockResolvedValue(DTC_PLAN as never)
    await openPanel()
    expect(await screen.findByTestId('eh-redundancy')).toBeTruthy()
    expect(screen.getByTestId('eh-redundancy-selected').textContent).toMatch(/base/)
    expect(screen.getByTestId('eh-redundancy-row-base').getAttribute('data-selected'))
      .toBe('true')
    expect(screen.getByTestId('eh-levers')).toBeTruthy()
    expect(screen.getByTestId('eh-levers-skipped').textContent).toMatch(/import_cap/)
    expect(screen.getByTestId('eh-dtc-stress')).toBeTruthy()
    expect(screen.getByTestId('eh-dtc-attribution').textContent)
      .toMatch(/bus_aggregate/)
    expect(screen.getByTestId('eh-dtc-planning')).toBeTruthy()
  })

  it('says what the base design costs and which lever rows tie (template-e2e 22 S3)', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue({
      kind: 'storage_duration',
      base_cost_eur: 34_700_616,
      options: [4, 24, 72].map(h => ({ kind: 'storage_duration', value: h, unit: 'h',
        status: 'ok', cost_at_target_eur: 34_700_616, meets_target: true })),
    } as never)
    await openPanel()
    const base = await screen.findByTestId('eh-levers-base')
    expect(base.textContent).toBe('Base design: €34.7m at the same target. Each row changes '
      + 'one lever from the base, so its cost differs by what that change saves or adds.')
    expect(screen.getByTestId('eh-levers-same-cost').textContent)
      .toBe('Same cost at every duration: the study does not use the extra hours.')
  })

  it('warns on a refused import cap and on one not permitted, not on one without effect (E8-11)', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    const row = { kind: 'import_cap', value: 80, unit: 'MW', status: 'ok', cost_at_target_eur: 1, meets_target: true }
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue({
      kind: 'import_cap',
      options: [
        { ...row, status: 'refused', refusal: 'the minimum size of “import” is 50 MW, above this cap' },
        { ...row, exceeds_pack_cap: true },
        { ...row, exceeds_pack_cap: false, cap_without_effect_mw: { import: 62 } },
        row,
      ],
    } as never)
    await openPanel()
    await screen.findByTestId('eh-levers')
    const warns = [0, 1, 2, 3].map(i => screen.getByTestId(`eh-lever-note-${i}`).className.includes('text-warn'))
    expect(warns).toEqual([true, true, false, false])
  })

  it('says when the lever table is from before the latest solve', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue({ ...LEV, stale: true } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-levers-stale')).textContent)
      .toBe('From the last study run, before the latest solve.')
  })

  it('shows no base line without a base cost, nor a tie line when costs differ', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue(LEV as never)
    await openPanel()
    expect(await screen.findByTestId('eh-levers')).toBeTruthy()
    expect(screen.queryByTestId('eh-levers-base')).toBeNull()
    expect(screen.queryByTestId('eh-levers-stale')).toBeNull()
    expect(screen.queryByTestId('eh-levers-same-cost')).toBeNull()
  })

  it('shows per-Load DtC results with the disclosed VOLL premium (P16)', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue({
      attribution: 'per_load', voll_premium_eps: 0.05,
      contingencies: [{
        contingency: 'grid_import', status: 'optimal',
        critical_unserved_mwh: 40, noncritical_unserved_mwh: 100,
        critical_unserved_by_load: { hospital: 40, pump: 0 },
        critical_loads: ['hospital', 'pump'], noncritical_loads: ['offices'],
      }],
    } as never)
    await openPanel()
    const chip = await screen.findByTestId('eh-dtc-attribution')
    expect(chip.textContent).toBe('counted load by load · critical VOLL +5% priority')
    expect(screen.queryByTestId('eh-dtc-priority-caveat')).toBeNull()
    expect(screen.getByTestId('eh-dtc-by-load-grid_import').textContent)
      .toBe('hospital=40; pump=0')
    expect(screen.getByText(/Critical by Load/)).toBeTruthy()
    expect(dtcStressCsvRows({
      contingencies: [{ contingency: 'x', status: 'ok',
        critical_unserved_by_load: { hospital: 1.23456 } }],
    })[0][5]).toBe('hospital=1.235')
  })

  it('names loads the electrical model marks critical and the study does not', async () => {
    const NOTE = "The electrical model counts “cooling” as critical, but the reliability figures don't."
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT, critical_load_note: NOTE,
    } as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue({
      attribution: 'bus_aggregate_not_per_load',
      contingencies: [{ contingency: 'grid_import', status: 'optimal', critical_unserved_mwh: 40, noncritical_unserved_mwh: 1 }],
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-dtc-critical-load-note')).textContent).toBe(NOTE)
  })

  it('warns when a lossy path can invert the per-Load priority', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue({
      attribution: 'per_load', voll_premium_eps: 0.05, priority_exact: false,
      priority_caveat_links: ['feeder'], priority_caveat_line_losses: false,
      contingencies: [{ contingency: 'grid_import', status: 'optimal',
        critical_unserved_mwh: 60, noncritical_unserved_mwh: 20,
        critical_unserved_by_load: { hospital: 60 } }],
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-dtc-priority-caveat')).textContent)
      .toMatch(/lossy Links feeder can invert the priority.*too high, never too low\.$/)
  })

  it('shows a per_load refusal', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue({
      attribution: 'per_load', voll_premium_eps: 0.05,
      refused: 'per_load attribution needs Load-keyed shed data',
      contingencies: [{ contingency: 'grid_import', status: 'refused' }],
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-dtc-refused')).textContent)
      .toMatch(/Load-keyed/)
  })

  it('keeps the bus-aggregate table without a per-Load column', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue(DTC as never)
    await openPanel()
    expect((await screen.findByTestId('eh-dtc-attribution')).textContent)
      .toBe('bus_aggregate_not_per_load')
    expect(screen.queryByText(/Critical by Load/)).toBeNull()
  })

  it('exports CSV for each sibling table', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhRedundancy).mockResolvedValue(RED as never)
    vi.mocked(resultsApi.getEhLevers).mockResolvedValue(LEV as never)
    vi.mocked(resultsApi.getEhDtc).mockResolvedValue(DTC as never)
    vi.mocked(resultsApi.getEhDtcPlanning).mockResolvedValue(DTC_PLAN as never)
    const user = await openPanel()
    await user.click(await screen.findByTestId('eh-redundancy-csv'))
    await user.click(screen.getByTestId('eh-levers-csv'))
    await user.click(screen.getByTestId('eh-dtc-stress-csv'))
    await user.click(screen.getByTestId('eh-dtc-planning-csv'))
    expect(downloadCSV).toHaveBeenCalledTimes(4)
    expect(vi.mocked(downloadCSV).mock.calls.map(c => c[0])).toEqual([
      'eh-redundancy.csv', 'eh-levers.csv', 'eh-dtc-stress.csv', 'eh-dtc-planning.csv',
    ])
  })
})


describe('hasMultiEnergyBlock / multiEnergyCarrierEntries', () => {
  it('hides skipped multi_energy', () => {
    expect(hasMultiEnergyBlock({
      ...REPORT,
      completeness: { ...REPORT.completeness, multi_energy: 'skipped' },
      sections: { multi_energy: { status: 'skipped', payload: null, note: null } },
    })).toBe(false)
  })

  it('lists carrier MWh from payload', () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, multi_energy: 'ok' as const },
      sections: {
        multi_energy: {
          status: 'ok' as const,
          payload: {
            attribution: 'dedicated_bus_by_carrier',
            ens_by_carrier_mwh: { hydrogen: 80, electrical: 0 },
          },
          note: 'unmet by carrier',
        },
      },
    }
    expect(hasMultiEnergyBlock(report)).toBe(true)
    expect(multiEnergyCarrierEntries(report)).toEqual([
      { carrier: 'hydrogen', mwh: 80 },
      { carrier: 'electrical', mwh: 0 },
    ])
  })
})

describe('multi-energy ENS panel', () => {
  it('renders carrier ENS when multi_energy is ok', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done',
      report: {
        ...REPORT,
        completeness: { ...REPORT.completeness, multi_energy: 'ok' as const },
        sections: {
          multi_energy: {
            status: 'ok' as const,
            payload: {
              attribution: 'dedicated_bus_by_carrier',
              honesty: ['dedicated_bus_by_carrier'],
              ens_by_carrier_mwh: { hydrogen: 80.5 },
              violations: [],
            },
            note: 'unmet by carrier (dedicated-bus roll-up): hydrogen=80.5 MWh',
          },
        },
      },
    } as never)
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null as never)
    await openPanel()
    const block = await screen.findByTestId('eh-multi-energy')
    expect(block).toBeTruthy()
    expect(screen.getByTestId('eh-multi-energy-hydrogen').textContent).toMatch(/80\.50/)
    expect(screen.getByTestId('eh-multi-energy-attribution').textContent)
      .toMatch(/dedicated_bus_by_carrier/)
    expect(screen.getByTestId('eh-multi-energy-note').textContent).toMatch(/hydrogen/)
  })

  it('does not render multi_energy when skipped', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done',
      report: REPORT,
    } as never)
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null as never)
    await openPanel()
    await screen.findByTestId('eh-report')
    expect(screen.queryByTestId('eh-multi-energy')).toBeNull()
  })

  it('shows fail-closed note without inventing by_carrier totals', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done',
      report: {
        ...REPORT,
        completeness: { ...REPORT.completeness, multi_energy: 'not_established' as const },
        sections: {
          multi_energy: {
            status: 'not_established' as const,
            payload: {
              attribution: 'dedicated_bus_by_carrier',
              ens_by_carrier_mwh: null,
              violations: ['bus b: mixed load carriers'],
            },
            note: 'shared or mismatched bus/load carriers — multi-energy ENS not established',
          },
        },
      },
    } as never)
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null as never)
    await openPanel()
    expect(await screen.findByTestId('eh-multi-energy')).toBeTruthy()
    expect(screen.queryByTestId('eh-multi-energy-by-carrier')).toBeNull()
    expect(screen.getByTestId('eh-multi-energy-note').textContent).toMatch(/not established/i)
  })
})


describe('P6b per-Load multi-energy disclosure', () => {
  it('lists ens_by_load_mwh when attribution is per_load_slack', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, multi_energy: 'ok' as const },
      sections: {
        multi_energy: {
          status: 'ok' as const,
          payload: {
            attribution: 'per_load_slack',
            honesty: ['per_load_slack', 'shared_bus_supported'],
            ens_by_carrier_mwh: { hydrogen: 40 },
            ens_by_load_mwh: { l_h2: 40, industrial: 12.5 },
            violations: [],
          },
          note: 'unmet by carrier (per-Load slack): hydrogen=40 MWh',
        },
      },
    }
    expect(multiEnergyLoadEntries(report)).toEqual([
      { load: 'l_h2', mwh: 40 },
      { load: 'industrial', mwh: 12.5 },
    ])
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done',
      report,
    } as never)
    await openPanel()
    expect(await screen.findByTestId('eh-multi-energy-by-load')).toBeTruthy()
    expect(screen.getByTestId('eh-multi-energy-load-l_h2').textContent).toMatch(/40/)
    expect(screen.getByTestId('eh-multi-energy-attribution').textContent)
      .toMatch(/per_load_slack/)
  })
})


describe('P18 — pipeline table and whole-report export', () => {
  const STAGES = [
    { stage: 'apply_pack', status: 'run', solves_charged: 0, note: null },
    { stage: 'ens_solve', status: 'run', solves_charged: 1, note: null },
    { stage: 'frontier', status: 'skipped', solves_charged: 0,
      note: 'frontier not requested' },
    { stage: 'mc_certify', status: 'failed', solves_charged: 0,
      note: 'MC certification failed: boom' },
    { stage: 'levers', status: 'aborted', solves_charged: 2, note: 'stopped' },
    { stage: 'dtc_stress', status: 'pending', note: null },
    { stage: 'assemble', status: 'run', solves_charged: 0, note: null },
  ]
  const WITH_PIPE = {
    ...REPORT, certified: false, mc_lole_h: 4.2,
    pipeline: { aborted: false, solves_consumed: 3, budget_solves: 30, stages: STAGES },
    sections: { gates: { status: 'not_established', note: 'no SCR data' } },
    notes: ['DSR preflight: bus flex hosts a battery'],
  }

  function done() {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: WITH_PIPE,
    } as never)
  }

  it('renders every stage with its status, solves and note', async () => {
    done()
    const user = await openPanel()
    const toggle = await screen.findByTestId('eh-pipeline-toggle')
    expect(toggle.textContent).toMatch(/7 stages/)
    expect(screen.queryByTestId('eh-pipeline-table')).toBeNull()   // collapsed
    await user.click(toggle)
    for (const st of STAGES) {
      const row = screen.getByTestId(`eh-pipeline-row-${st.stage}`)
      expect(row.querySelector('[data-status]')?.getAttribute('data-status'))
        .toBe(st.status)
      expect(row.textContent).toContain(String(st.solves_charged ?? 0))
      if (st.note) expect(row.textContent).toContain(st.note)
    }
  })

  it('downloads the stored export body as JSON', async () => {
    done()
    const exportBody = { ...WITH_PIPE, pack_hash: '0123456789abcdef' }
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(exportBody as never)
    const user = await openPanel()
    await user.click(await screen.findByTestId('eh-report-json'))
    await waitFor(() => expect(downloadJSON).toHaveBeenCalledWith(
      'eh-reference-design-strong_grid-01234567.json', exportBody))
  })

  it('keeps both exports on after a later solve cleared the stored report (TE2E-16)', async () => {
    // The study record keeps its copy and the route serves it, so the panel
    // shows the report and both exports stay available.
    done()
    await openPanel()
    expect(await screen.findByTestId('eh-report-json')).toBeTruthy()
    expect(screen.queryByTestId('eh-report-not-stored')).toBeNull()
    expect((screen.getByTestId('eh-report-json') as HTMLButtonElement).disabled).toBe(false)
    expect((screen.getByTestId('eh-report-summary-csv') as HTMLButtonElement).disabled)
      .toBe(false)
  })

  it('says the export is the last run when a later solve cleared the stored report', async () => {
    done()
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(
      { ...WITH_PIPE, stale: true, edited_since_study: true } as never)
    await openPanel()
    const note = await screen.findByTestId('eh-report-stale')
    expect(note.textContent).toMatch(/^Out of date: the network changed after the study ran/)
    expect(note.className).toMatch(/text-warn/)
  })

  it.each([[true, false], [false, false], [true, true]])(
    'names an app update that corrected the study (solved since: %s, edited: %s)', async (stale, edited) => {
      done()
      vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(
        { ...WITH_PIPE, stale, edited_since_study: edited, corrected_since_study: true } as never)
      await openPanel()
      const note = await screen.findByTestId('eh-report-stale')
      expect(note.textContent).toBe('Out of date: an app update corrected the reliability calculation after the study ran. '
        + 'Run the study again for a current export. The JSON file notes this too.')
      expect(note.className).toMatch(/text-warn/)
    })

  it('words the not-edited stale export as muted, without the edit warning', async () => {
    done()
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(
      { ...WITH_PIPE, stale: true, edited_since_study: false } as never)
    await openPanel()
    const note = await screen.findByTestId('eh-report-stale')
    expect(note.textContent).toMatch(/^From the last study run, before the latest solve\./)
    expect(note.className).toMatch(/text-muted/)
    expect(note.className).not.toMatch(/text-warn/)
  })

  it('shows no stale note while the stored report is present', async () => {
    done()
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(
      { ...WITH_PIPE, stale: false, edited_since_study: false } as never)
    await openPanel()
    await screen.findByTestId('eh-report-json')
    expect(screen.queryByTestId('eh-report-stale')).toBeNull()
  })

  it('says so if the stored report vanished between render and click', async () => {
    done()
    vi.mocked(resultsApi.getEhReferenceDesign)
      .mockResolvedValueOnce(WITH_PIPE as never).mockResolvedValue(null)
    const user = await openPanel()
    const btn = await screen.findByTestId('eh-report-json')
    await waitFor(() => expect((btn as HTMLButtonElement).disabled).toBe(false))
    await user.click(btn)
    expect((await screen.findByTestId('eh-report-json-error')).textContent)
      .toMatch(/No stored reference design/)
    expect(downloadJSON).not.toHaveBeenCalled()
  })

  it('exports a flat summary CSV of headline, completeness and notes', async () => {
    done()
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(WITH_PIPE as never)
    const user = await openPanel()
    const btn = await screen.findByTestId('eh-report-summary-csv')
    await waitFor(() => expect((btn as HTMLButtonElement).disabled).toBe(false))
    await user.click(btn)
    expect(downloadCSV).toHaveBeenCalledWith(
      'eh-reference-design-strong_grid.csv', ['group', 'key', 'value'],
      expect.any(Array))
    const rows = reportSummaryCsvRows(WITH_PIPE as never)
    expect(rows).toContainEqual(['headline', 'certified', false])
    expect(rows).toContainEqual(['headline', 'solves_consumed', 3])
    expect(rows).toContainEqual(['completeness', 'gates', 'not_established: no SCR data'])
    expect(rows).toContainEqual(['note', '1', 'DSR preflight: bus flex hosts a battery'])
    expect(rows.every(r => r.length === 3)).toBe(true)
  })

  it('writes the worst period of a staged plan beside the average, and no verdict on unreadable periods (E4-11)', () => {
    const row = (period: string, hours: number) =>
      ({ period, years: 5, lole_h_per_year: hours, lole_ci_h_per_year: [hours, hours], verdict: hours > 3 ? 'fail' : 'pass' })
    const stages = [row('2030', 0), row('2035', 4.38)]
    const csv = (payload: object) => reportSummaryCsvRows(
      { ...WITH_PIPE, mc_lole_h: 2.92, certified: false, sections: { certification: { payload } } } as never)
    expect(csv({ stages, worst_stage: stages[1] })).toEqual(expect.arrayContaining([
      ['headline', 'mc_lole_h', 2.92], ['headline', 'worst_period', '2035'], ['headline', 'worst_period_lole_h', 4.38],
      ['headline', 'certified', false]]))
    expect(csv({ stages: [], worst_stage: stages[1] })).toEqual(expect.arrayContaining([
      ['headline', 'mc_lole_h', ''], ['headline', 'certified', ''],
      ['headline', 'periods', "The study's periods cannot be read. Run the reliability study again."]]))
  })
})


describe('P18 — DtC attribution choice', () => {
  it('sends dtc_attribution only when chosen', () => {
    expect(buildEhStudyBody('weak_flexible', EMPTY_PACK_FORM).body)
      .toEqual({ archetype: 'weak_flexible' })
    expect(buildEhStudyBody('weak_flexible', {
      ...EMPTY_PACK_FORM, dtcAttribution: 'per_load' }).body)
      .toEqual({ archetype: 'weak_flexible', dtc_attribution: 'per_load' })
  })

  it('asks readiness for the chosen attribution and runs with it', async () => {
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    await user.selectOptions(screen.getByTestId('eh-pack-dtc-attribution'), 'per_load')
    await waitFor(() => expect(resultsApi.getEhReadiness)
      .toHaveBeenCalledWith('strong_grid', undefined, 'per_load', {}))
    await user.click(screen.getByTestId('eh-run'))
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledWith({
      dtc_attribution: 'per_load' }))
  })
})


describe('P19 — EH template banner', () => {
  const META = {
    id: 'eh_datacenter', name: 'Data Center Energy Hub',
    recommended_archetype: 'weak_flexible',
    pack_overrides: { import_p_nom_mw: 40 }, stages: null,
    dtc_attribution: 'per_load',
    study_notes: ['IT load is critical (it_bus); cooling and offices are not.'],
    provenance: 'synthetic illustrative data',
  }

  it('maps template metadata onto the pack form', () => {
    expect(formFromTemplate(META as never)).toEqual({
      ...EMPTY_PACK_FORM, importMw: '40', dtcAttribution: 'per_load' })
    expect(formFromTemplate({ ...META, stages: ['frontier', 'bogus', 'levers'] } as never)
      .stages).toEqual(['frontier', 'levers'])
  })

  it('offers and applies the recommended settings', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(META as never)
    // The template's site type reaches the panel as the goal's fallback.
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'template'] }))
    const user = await openPanel()
    const banner = await screen.findByTestId('eh-template-banner')
    expect(banner.textContent).toMatch(/Data Center Energy Hub template/)
    expect(banner.textContent).toMatch(/IT load is critical/)
    await user.click(screen.getByTestId('eh-template-apply'))
    await waitFor(() => expect(screen.getByTestId('eh-archetype').textContent).toMatch(/^Weak \/ flexible: /))
    await user.click(screen.getByTestId('eh-run'))
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledWith({
      pack_overrides: { import_p_nom_mw: 40 }, dtc_attribution: 'per_load' }))
  })

  it('shows no banner for a project not made from an EH template', async () => {
    await openPanel()
    await waitFor(() => expect(resultsApi.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('eh-template-banner')).toBeNull()
  })
})


describe('E2E review — panel fixes', () => {
  it('certifies a LOLE target with the MC (strong_grid factory metric is none)', () => {
    expect(buildEhStudyBody('strong_grid', { ...EMPTY_PACK_FORM, loleTarget: '3' }).body)
      .toEqual({ archetype: 'strong_grid',
        pack_overrides: { target_lole_h: 3, certification_metric: 'mc_lole' } })
  })

  it('sends only the lever flags the user set, per archetype', () => {
    const form = { ...EMPTY_PACK_FORM,
      levers: { import_energy: 'on' as const, redundancy: 'off' as const } }
    expect(buildEhStudyBody('weak_flexible', form).body?.pack_overrides)
      .toEqual({ levers: { import_energy: true, redundancy: false } })
    // import_energy is weak_flexible only — never sent for strong_grid
    expect(buildEhStudyBody('strong_grid', form).body?.pack_overrides)
      .toEqual({ levers: { redundancy: false } })
    expect(leverKeysFor('off_grid')).not.toContain('import_cap')
  })

  it('previews the stages and overrides that will run, the goal\'s target included', async () => {
    getReliabilityGoal.mockResolvedValue(goal({ target_lole_h: [3, 'stored'] }))
    await openPanel()
    await waitFor(() => expect(resultsApi.getEhReadiness).toHaveBeenCalledWith(
      'strong_grid', undefined, undefined,
      { pack_overrides: { target_lole_h: 3, certification_metric: 'mc_lole' } }),
    { timeout: 2000 })
  })
})

it('offers the study and tagging walkthroughs (P21)', async () => {
  await openPanel()
  expect(screen.getByTestId('eh-guide-button').textContent).toMatch(/Guide/)
  expect(screen.getByTestId('eh-tagging-guide-button').textContent)
    .toMatch(/How to tag the network/)
})


it('opens the assistant with a review request prefilled, not sent (P22)', async () => {
  const { useChatStore } = await import('../../store/chatStore')
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
    status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
  } as never)
  useUIStore.setState({ assistantDockOpen: false })
  const user = await openPanel()
  const btn = await screen.findByTestId('eh-ask-assistant')
  expect(btn.textContent).toMatch(/review/)
  await user.click(btn)
  expect(useUIStore.getState().assistantDockOpen).toBe(true)
  expect(useChatStore.getState().composerSeed).toMatch(/Review my latest Energy Hub study/)
  useChatStore.getState().seedComposer(null)
})

describe('P19–P22 gate — panel', () => {
  it('shows catalogue hover help on the pack controls (BINDING 4)', async () => {
    const { guidesApi } = await import('../../components/GuidedTour')
    vi.spyOn(guidesApi, 'getGuide').mockResolvedValue({
      version: 1, tours: {},
      fields: { budget_solves: 'Budget — the most LP solves the study may spend.' },
    } as never)
    const user = await openPanel()
    await user.click(screen.getByTestId('eh-pack-settings-toggle'))
    const label = screen.getByTestId('eh-pack-budget-label')
    const trigger = await waitFor(() => {
      const t = label.querySelector('[tabindex="0"]')
      if (!t) throw new Error('help icon not rendered yet')
      return t
    })
    await user.hover(trigger)
    expect(await screen.findByText(/most LP solves the study may spend/)).toBeTruthy()
  })

  it('preselects the template recommendation so Run runs the right pack', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({
      id: 'eh_datacenter', name: 'Data Center Energy Hub',
      recommended_archetype: 'weak_flexible',
      pack_overrides: { import_p_nom_mw: 40 }, stages: null,
      dtc_attribution: 'per_load',
    } as never)
    getReliabilityGoal.mockResolvedValue(goal({ site_archetype: ['weak_flexible', 'template'] }))
    const user = await openPanel()
    await waitFor(() => expect(screen.getByTestId('eh-archetype').textContent).toMatch(/^Weak \/ flexible: /))
    await waitFor(() => expect(screen.getByTestId('eh-pack-settings-toggle')).toBeTruthy())
    await user.click(screen.getByTestId('eh-run'))
    await waitFor(() => expect(resultsApi.startEhStudy).toHaveBeenCalledWith({
      pack_overrides: { import_p_nom_mw: 40 }, dtc_attribution: 'per_load' }))
  })
})

describe('wired stages — certification / frontier / fmea_top / LCOH (2026-09-26)', () => {
  const CERT = {
    metric: 'mc_lole', target_lole_h: 3, mc_lole_h: 1.25, lole_ci: [0.9, 1.6],
    eue_mwh: 12.5, n_samples: 200, draws_requested: 200, converged: true,
    ens_met: true, verdict: 'certified' as const,
    warning: 'Sequential MC results rest on ONE weather realisation',
  }
  const FRONTIER = {
    targets_permyriad: [40, 20, 10, 5, 2.5],
    points: [
      { target_permyriad: 40, status: 'ok', excludes_shed_cost: true, period_basis: 'single_period',
        binding: 'system_cap', point: { total_system_cost_eur: 900000, achieved_ens_mwh: 40, achieved_shed_hours: 3 } },
      { target_permyriad: 20, status: 'ok', excludes_shed_cost: true, period_basis: 'single_period',
        binding: 'system_cap', point: { total_system_cost_eur: 950000, achieved_ens_mwh: 20, achieved_shed_hours: 2 } },
      { target_permyriad: 10, status: 'ok', excludes_shed_cost: true, period_basis: 'single_period',
        binding: 'system_cap', point: { total_system_cost_eur: 1250000, achieved_ens_mwh: 10, achieved_shed_hours: 1 } },
      { target_permyriad: 5, status: 'infeasible', excludes_shed_cost: true, point: null },
    ],
    knee_index: 1,
    period_basis: 'single_period',
    excludes_shed_cost: true,
    warning: null,
    base_restored: true,
  }
  const FMEA = {
    top: [
      { rank: 1, mode_id: 'link:import_poc:forced_outage', component_class: 'Link',
        name: 'import_poc', failure_class: 'B', criticality_eur_per_year: 52000,
        delta_eue_mwh: 120, occurrence_per_year: 5.5, severity_eur: 9454, engine: 'lp_proxy' },
      { rank: 2, mode_id: 'generator:base:forced_outage', component_class: 'Generator',
        name: 'base', failure_class: 'A', criticality_eur_per_year: 31000,
        delta_eue_mwh: 80, occurrence_per_year: 8.7, severity_eur: 3563, engine: 'copt' },
    ],
    top_n: 10, n_total_modes: 3, classes_included: ['A', 'B'],
    class_b: { status: 'run', rows: 1, base_restored: true },
    note: 'Link-primary residual risk (Class-B Link sweep); AC Line/Transformer N-1 remains on SCLOPF and is omitted from FMEA ranking',
  }
  const FULL = {
    ...REPORT,
    archetype: 'weak_flexible' as const,
    mc_lole_h: 1.25,
    completeness: {
      ...REPORT.completeness, certification: 'ok' as const, frontier: 'ok' as const,
      fmea_top: 'ok' as const,
    },
    sections: {
      certification: { status: 'ok' as const, payload: CERT,
        note: 'MC LOLE 1.25 h ≤ target 3 h — certified' },
      frontier: { status: 'ok' as const, payload: FRONTIER, note: '3 points around 10‱' },
      fmea_top: { status: 'ok' as const, payload: FMEA,
        note: 'Link-primary residual risk (Class-B Link sweep); AC Line/Transformer N-1 remains on SCLOPF and is omitted from FMEA ranking; top 2 of 3 modes, classes A+B' },
    },
    tea: { lcoe_eur_per_mwh: 42, lcoh_eur_per_kg: 4.87, notes: null,
      lcoh_status: 'ok' as const, lcoh_note: 'LCOH = fleet cost / H₂ produced' },
  }

  it('orders certification right after target in the completeness chips', () => {
    expect(COMPLETENESS_ORDER[1]).toBe('certification')
    const rows = completenessRows({ cost: 'ok', certification: 'ok', target: 'ok' })
    expect(rows.map(r => r.name)).toEqual(['target', 'certification', 'cost'])
  })

  it('tones verdicts: certified accent, failed danger, no_target muted, else warn', () => {
    expect(verdictTone('certified')).toContain('accent')
    expect(verdictTone('failed')).toContain('danger')
    expect(verdictTone('no_target')).toContain('muted')
    expect(verdictTone('not_established')).toContain('warn')
    expect(verdictTone(undefined)).toContain('warn')
  })

  it('extracts payloads and maps CSV rows', () => {
    expect(certificationPayload(FULL)?.verdict).toBe('certified')
    expect(certificationPayload(REPORT)).toBeNull()
    expect(frontierPoints(FULL)).toHaveLength(4)
    expect(frontierPoints(REPORT)).toEqual([])
    expect(frontierCsvRows(frontierPoints(FULL))[0]).toEqual(
      [40, 'ok', 900000, 40, 3, 'system_cap', 'single_period', 'yes'])
    expect(frontierCsvRows(frontierPoints(FULL))[3][2]).toBe('')
    expect(fmeaTopModes(FULL).map(m => m.rank)).toEqual([1, 2])
    expect(fmeaTopCsvRows(fmeaTopModes(FULL))[0].slice(0, 4))
      .toEqual([1, 'B', 'Link', 'import_poc'])
    expect(lcohChip(FULL)).toEqual({ value: 4.87, status: 'ok', note: 'LCOH = fleet cost / H₂ produced' })
    expect(lcohChip({ ...REPORT, tea: { lcoe_eur_per_mwh: 1, lcoh_eur_per_kg: null,
      lcoh_status: 'skipped', lcoh_note: 'no electrolyser Links' } }))
      .toEqual({ value: null, status: 'skipped', note: 'no electrolyser Links' })
    expect(lcohChip(REPORT)).toBeNull()  // pre-flag report: nothing invented
  })

  it('hides the certification block when the section is skipped', () => {
    expect(hasCertificationBlock({
      ...REPORT,
      sections: { certification: { status: 'skipped', payload: null, note: 'mc_certify not requested' } },
    })).toBe(false)
    expect(hasCertificationBlock(FULL)).toBe(true)
  })

  it('renders MC LOLE, the verdict, LCOH, the frontier and the FMEA top-N', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report: FULL,
    } as never)
    const user = await openPanel()
    expect(await screen.findByTestId('eh-report')).toBeTruthy()
    // Merge 2026-09-28: one headline — the P11 LOLE chip and verdict chip
    // (a stored `certified` verdict is read as `pass`).
    expect(screen.getByTestId('eh-report-lole').textContent).toMatch(/1\.25 h/)
    const verdict = screen.getByTestId('eh-certification-verdict')
    expect(verdict.textContent).toMatch(/3 h\/yr/)
    expect(verdict.getAttribute('data-verdict')).toBe('pass')
    expect(verdict.className).toContain('accent')
    expect(screen.getByTestId('eh-report-lcoh').textContent).toMatch(/€4\.87\/kg/)
    expect(screen.queryByTestId('eh-report-lcoh-flag')).toBeNull()
    expect(screen.getByTestId('eh-section-certification').getAttribute('data-status')).toBe('ok')

    expect(screen.getByTestId('eh-certification')).toBeTruthy()
    expect(screen.getByTestId('eh-certification-lole').textContent).toMatch(/\[0\.90, 1\.60\]/)
    expect(screen.getByTestId('eh-certification-ens').textContent).toMatch(/met/)
    expect(screen.getByTestId('eh-certification-warning').textContent).toMatch(/ONE weather/)

    expect(screen.getByTestId('eh-frontier')).toBeTruthy()
    expect(screen.getByTestId('eh-frontier-basis').textContent).toMatch(/excl\. shed/)
    expect(screen.getByTestId('eh-frontier-basis').textContent).toMatch(/single_period/)
    expect(screen.getByTestId('eh-frontier-row-1').getAttribute('data-knee')).toBe('true')
    expect(screen.getByTestId('eh-frontier-row-0').getAttribute('data-knee')).toBe('false')
    expect(screen.getByTestId('eh-frontier-row-3').textContent).toMatch(/infeasible/)
    expect(screen.getByTestId('eh-frontier-row-3').textContent).toMatch(/—/)

    expect(screen.getByTestId('eh-fmea-top')).toBeTruthy()
    expect(screen.getByTestId('eh-fmea-top-row-1').getAttribute('data-class')).toBe('B')
    expect(screen.getByTestId('eh-fmea-top-row-1').textContent).toMatch(/import_poc/)
    expect(screen.getByTestId('eh-fmea-top-row-2').getAttribute('data-class')).toBe('A')
    expect(screen.getByTestId('eh-fmea-top-note').textContent).toMatch(/Link-primary/)
    expect(screen.getByTestId('eh-fmea-top-note').textContent).toMatch(/SCLOPF/)
    // C#14: the ΔEUE column's basis is visible text under the table.
    expect(screen.getByTestId('eh-fmea-delta-eue-basis').textContent).toBe(
      'ΔEUE is the expected unserved energy a failure mode adds. Class B rows are per year. '
      + 'Class A rows are over the study horizon, which is per year on a one-year horizon.')

    await user.click(screen.getByTestId('eh-frontier-csv'))
    await user.click(screen.getByTestId('eh-fmea-top-csv'))
    expect(vi.mocked(downloadCSV).mock.calls.map(c => c[0]))
      .toEqual(['eh-frontier.csv', 'eh-fmea-top.csv'])
  })

  it('shows a failed verdict in danger tone with the decision-2 note', async () => {
    const report = {
      ...FULL,
      mc_lole_h: 412.5,
      sections: {
        ...FULL.sections,
        certification: {
          status: 'ok' as const,
          payload: { ...CERT, mc_lole_h: 412.5, verdict: 'failed' as const },
          note: 'MC LOLE 412 h > target 3 h — certification FAILED although the ENS target is met (spec decision 2)',
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'off_grid', report,
    } as never)
    await openPanel()
    const verdict = await screen.findByTestId('eh-certification-verdict')
    expect(verdict.getAttribute('data-verdict')).toBe('fail')
    expect(verdict.className).toContain('danger')
    expect(screen.getByTestId('eh-certification-note').textContent).toMatch(/decision 2/)
  })

  it('shows the LCOH flag, not a zero, when there is no electrolyser', async () => {
    const report = {
      ...REPORT,
      tea: { lcoe_eur_per_mwh: 42, lcoh_eur_per_kg: null, notes: null,
        lcoh_status: 'skipped' as const, lcoh_note: 'LCOH skipped: the network has no electrolyser Links' },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    await screen.findByTestId('eh-report')
    expect(screen.queryByTestId('eh-report-lcoh')).toBeNull()
    const flag = screen.getByTestId('eh-report-lcoh-flag')
    expect(flag.getAttribute('data-status')).toBe('skipped')
    expect(flag.textContent).toMatch(/no electrolyser/)
    expect(flag.textContent).not.toMatch(/0\.00/)
  })

  it.each([
    [undefined, 'not established'],
    [true, 'out of date: run the study again'],
  ])('says why there is no cost per MWh (out of date: %s)', async (outOfDate, words) => {
    const report = {
      ...REPORT,
      tea: { lcoe_eur_per_mwh: null, lcoh_eur_per_kg: 2, notes: null, lcoe_note: 'The reason.',
        lcoe_out_of_date: outOfDate },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    const flag = await screen.findByTestId('eh-report-lcoe-flag')
    expect(flag.textContent).toBe(`Cost per MWh served (study) ${words}`)
    expect(screen.getByTestId('eh-report-cost-reason').textContent).toBe('The reason.')
  })

  it('says under the headline why each cost of an older study is missing', async () => {
    const report = {
      ...REPORT, cost_at_target_eur: null, cost_note: 'The cost reason.',
      tea: { lcoe_eur_per_mwh: null, lcoh_eur_per_kg: null, notes: null, lcoe_note: 'The other reason.',
        lcoe_out_of_date: true },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-report-cost-flag')).textContent)
      .toBe('Cost@target out of date: run the study again')
    expect(screen.queryByTestId('eh-report-cost')).toBeNull()
    expect(screen.getAllByTestId('eh-report-cost-reason').map(p => p.textContent))
      .toEqual(['The cost reason.', 'The other reason.'])
  })

  it('says that the hydrogen cost of an older study is out of date', async () => {
    const report = {
      ...REPORT,
      tea: { lcoe_eur_per_mwh: 42, lcoh_eur_per_kg: null, notes: null, unit_costs_out_of_date: true,
        lcoh_status: 'not_established' as const, lcoh_note: 'The study counted every plant for all periods.' },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    const flag = await screen.findByTestId('eh-report-lcoh-flag')
    expect(flag.textContent).toContain('out of date: run the study again')
    expect(flag.getAttribute('title')).toBe('The study counted every plant for all periods.')
    expect(screen.getByTestId('eh-report-cost-reason').textContent).toBe('The study counted every plant for all periods.')
  })

  it('names the electrolysers that never run beside a cost of hydrogen that includes them', async () => {
    const report = { ...REPORT, tea: { lcoe_eur_per_mwh: 42, lcoh_eur_per_kg: 1.43, lcoh_status: 'ok' as const, notes: null,
      idle_electrolysers: ['spare', 'old'] } }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-report-cost-reason')).textContent)
      .toBe('The cost of hydrogen includes the fixed cost of electrolysers that are built but never run: spare, old.')
  })

  it('shows the not_established certification reason without inventing a LOLE', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, certification: 'not_established' as const },
      sections: {
        certification: {
          status: 'not_established' as const, payload: null,
          note: 'nothing to sample: no electrical generator carries resolvable occurrence data',
        },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    expect(await screen.findByTestId('eh-certification')).toBeTruthy()
    expect(screen.queryByTestId('eh-report-lole')).toBeNull()
    expect(screen.queryByTestId('eh-certification-lole')).toBeNull()
    expect(screen.getByTestId('eh-certification-note').textContent).toMatch(/occurrence/)
  })

  it('renders none of the new blocks on a pre-wiring report', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: REPORT,
    } as never)
    await openPanel()
    await screen.findByTestId('eh-report')
    expect(screen.queryByTestId('eh-certification')).toBeNull()
    expect(screen.queryByTestId('eh-frontier')).toBeNull()
    expect(screen.queryByTestId('eh-fmea-top')).toBeNull()
    expect(screen.queryByTestId('eh-report-lole')).toBeNull()
    expect(screen.queryByTestId('eh-report-lcoh')).toBeNull()
    expect(screen.queryByTestId('eh-report-lcoh-flag')).toBeNull()
  })
})

describe('import model in the certification (2026-09-27)', () => {
  const scope = (over: Record<string, unknown> = {}) => ({
    mode: 'hub_side' as const, import_links: ['import_poc'],
    import_cap_mw_max: 50, import_firm_mw_max: null,
    note: 'MC / COPT fleet restricted to the hub side of import Link(s) import_poc',
    ...over,
  })
  const cert = (over: Record<string, unknown> = {}) => ({
    metric: 'mc_lole', target_lole_h: 3, mc_lole_h: 585.28, verdict: 'failed' as const,
    n_samples: 200, ens_met: true, ...over,
  })

  it('labels each import model and never invents one', () => {
    expect(importModelLabel(cert({ import_model: 'zonal', fleet_scope: scope() })))
      .toMatch(/grid-side surplus sampled.*cap 50 MW/)
    // A grid without outage data is held to its size, not sampled (E4-51).
    expect(importModelLabel(cert({ import_model: 'zonal', import_firmness: 'outage_and_grid_limited',
      fleet_scope: scope() })))
      .toBe('Link outages sampled; the grid gives no more than its generators have left after the grid\'s own loads, and has no outage data (cap 50 MW)')
    expect(importModelLabel(cert({ import_model: 'zonal', import_firmness: 'grid_limited', fleet_scope: scope() })))
      .toMatch(/^Links firm; the grid gives no more/)
    expect(importModelLabel(cert({ import_model: 'sampled_unit', fleet_scope: scope() })))
      .toMatch(/Link outages sampled/)
    expect(importModelLabel(cert({ import_model: 'islanded',
      fleet_scope: scope({ import_cap_mw_max: 0, import_firm_mw_max: 0 }) })))
      .toBe('islanded (0 MW)')
    expect(importModelLabel(cert({ import_model: 'firm_block',
      fleet_scope: scope({ import_firm_mw_max: 50 }) }))).toMatch(/firm at the planning limit/)
    expect(importModelLabel(cert({ import_model: 'mixed', fleet_scope: scope() })))
      .toMatch(/partly sampled/)
    // A pre-2026-09-27 report: hub-side scope, no import_model → it WAS firm.
    expect(importModelLabel(cert({ fleet_scope: { mode: 'hub_side',
      import_firm_mw_max: 50, import_firmness: 'planning_limit_only' } })))
      .toMatch(/firm at the planning limit.*50 MW/)
    // Whole-network scope / no scope: nothing to say.
    expect(importModelLabel(cert({ fleet_scope: { mode: 'whole_network' } }))).toBeNull()
    expect(importModelLabel(cert())).toBeNull()
    expect(importModelLabel(null)).toBeNull()
  })

  it('states how the sampled Link is ranked in fmea_top', () => {
    const base = { ...REPORT, sections: { fmea_top: { status: 'ok' as const,
      payload: { top: [], import_link_ranking: { import_poc: 'class_b' },
        import_link_ranking_note: 'ranked ONCE' }, note: null } } }
    expect(fmeaImportRankingNote(base)).toMatch(/import_poc: Class-B row.*ranked ONCE/)
    expect(fmeaImportRankingNote(REPORT)).toBeNull()
  })

  it('renders the import line and the fleet-scope note in the certification block', async () => {
    const report = {
      ...REPORT,
      archetype: 'weak_flexible' as const,
      mc_lole_h: 585.28,
      completeness: { ...REPORT.completeness, certification: 'ok' as const },
      sections: {
        certification: { status: 'ok' as const, note: 'MC LOLE 585 h > target 3 h',
          payload: cert({ import_model: 'zonal', import_firmness: 'outage_and_grid_sampled',
            fleet_scope: scope({ import_model: 'zonal' }) }) },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    const line = await screen.findByTestId('eh-certification-import')
    expect(line.getAttribute('data-import-model')).toBe('zonal')
    expect(line.textContent).toMatch(/two-area MC/)
    expect(screen.getByTestId('eh-certification-scope-note').textContent)
      .toMatch(/hub side/)
  })
})

describe('zonal open items: grid areas, COPT import, common mode (2026-09-28)', () => {
  const area = (over: Record<string, unknown> = {}) => ({
    area: 0, links: ['poc_a'], sampled: true, reason: null, units: ['gen_a'],
    n_units: 1, capacity_mw: 200, demand_peak_mw: 170, storage: [],
    storage_dispatched: false, copt_surplus_fraction_min: 0.4, note: null, ...over,
  })

  it('summarises grid areas: count, sampled, storage, and unsampled reasons', () => {
    expect(gridAreasSummary(null)).toBeNull()
    expect(gridAreasSummary({ mode: 'hub_side', grid_areas: [] })).toBeNull()
    const two = gridAreasSummary({ mode: 'hub_side', grid_areas: [
      area({ storage: ['grid_bat'], storage_dispatched: true }),
      area({ area: 1, links: ['poc_b'], sampled: false, units: [], n_units: 0,
        capacity_mw: null, demand_peak_mw: null, reason: 'no occurrence data' }),
    ] })
    expect(two).toMatch(/2 grid areas, 1 sampled/)
    expect(two).toMatch(/grid storage dispatched: grid_bat/)
    expect(two).toMatch(/poc_b.*unbounded.*no occurrence data/)
    // Held to its size, with no unit to sample (E4-51).
    expect(gridAreasSummary({ mode: 'hub_side', grid_areas: [area({ units: [], n_units: 0, sampled: false, limited: true })] }))
      .toBe('1 grid area, 0 sampled; poc_a: no more than the grid\'s generators have left after the grid\'s own loads (no outage data, so none fails)')
  })

  it('lists common-mode events, applied or with the reason they are not', () => {
    expect(commonModeLines(null)).toEqual([])
    expect(commonModeLines({ mode: 'hub_side', import_common_mode: [
      { link: 'poc', rate: 0.05, mttr_hours: 24, basis: 'FOR', area: 0,
        applied: true, reason: null },
      { link: 'poc2', rate: 0.1, mttr_hours: null, basis: 'FOR', area: null,
        applied: false, reason: 'no MTTR' },
    ] })).toEqual([
      'poc: common-mode q=0.05 (FOR), MTTR 24 h — Link and grid area down together',
      'poc2: common-mode data not applied — no MTTR',
    ])
  })

  it('states the COPT import model and the exact import LOLE, never inventing one', () => {
    expect(coptImportSummary(null, null)).toBeNull()
    expect(coptImportSummary({ mode: 'hub_side', copt_import_model: 'two_state' }, null))
      .toBe('COPT screening: import Link as a two-state unit')
    const s = coptImportSummary(
      { mode: 'hub_side', copt_import_model: 'expected_surplus_profile' },
      { import_exact: { lole_hours: 576.1, eue_mwh: 11000, delta_mw: 1 } })
    expect(s).toMatch(/expected grid surplus/)
    expect(s).toMatch(/exact import LOLE 576\.10 h/)
    // An exact metric that could not be computed is null: no number shown.
    expect(coptImportSummary(
      { mode: 'hub_side', copt_import_model: 'expected_surplus_profile' },
      { import_exact: { lole_hours: null, eue_mwh: null } })).not.toMatch(/exact import LOLE/)
  })

  it('renders the three lines in the certification and FMEA blocks', async () => {
    const scope = {
      mode: 'hub_side' as const, import_model: 'zonal' as const,
      import_cap_mw_max: 80, import_firm_mw_max: null,
      copt_import_model: 'expected_surplus_profile' as const,
      grid_areas: [area({ storage: ['grid_bat'], storage_dispatched: true })],
      import_common_mode: [{ link: 'poc_a', rate: 0.05, mttr_hours: 24, basis: 'FOR',
        area: 0, applied: true, reason: null }],
      note: 'hub side',
    }
    const report = {
      ...REPORT,
      archetype: 'weak_flexible' as const,
      mc_lole_h: 600,
      completeness: { ...REPORT.completeness, certification: 'ok' as const, fmea_top: 'ok' as const },
      sections: {
        certification: { status: 'ok' as const, note: 'failed',
          payload: { metric: 'mc_lole', mc_lole_h: 600, target_lole_h: 3, verdict: 'failed' as const,
            import_model: 'zonal', fleet_scope: scope } },
        fmea_top: { status: 'ok' as const, note: 'Link-primary',
          payload: { top: [{ rank: 1, mode_id: 'generator:base:forced_outage',
            component_class: 'Generator', name: 'base', failure_class: 'A',
            criticality_eur_per_year: 1 }], fleet_scope: scope,
            copt_metrics: { lole_hours: 802, import_exact: { lole_hours: 576.1, eue_mwh: 1 } } } },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-certification-grid-areas')).textContent)
      .toMatch(/1 grid area, 1 sampled/)
    expect(screen.getByTestId('eh-certification-common-mode').textContent)
      .toMatch(/poc_a: common-mode q=0.05/)
    expect(screen.getByTestId('eh-fmea-top-copt-import').textContent)
      .toMatch(/exact import LOLE 576\.10 h/)
  })
})

describe('review of WP5: labels that do not hide an event or a firm Link', () => {
  it('labels a firm block under a sampled event and a firm Link behind a sampled grid', () => {
    expect(importModelLabel({ metric: 'mc_lole', import_model: 'firm_block',
      import_firmness: 'common_mode_sampled',
      fleet_scope: { mode: 'hub_side', import_cap_mw_max: 50 } }))
      .toMatch(/firm block; common-mode event sampled/)
    expect(importModelLabel({ metric: 'mc_lole', import_model: 'zonal',
      import_firmness: 'grid_sampled',
      fleet_scope: { mode: 'hub_side', import_cap_mw_max: 50 } }))
      .toMatch(/grid-side surplus sampled; Links firm/)
    expect(importModelLabel({ metric: 'mc_lole', import_model: 'sampled_unit',
      import_firmness: 'outage_and_common_mode_sampled',
      fleet_scope: { mode: 'hub_side', import_cap_mw_max: 50 } }))
      .toMatch(/Link outages \+ common-mode event sampled/)
  })

  it('says the screening mixes events, and when the exact metric is rounded', () => {
    expect(coptImportSummary({ mode: 'hub_side', copt_import_model: 'firm_block',
      copt_common_mode: 'event_mixture' }, null))
      .toMatch(/firm block.*common-mode events mixed exactly/)
    expect(coptImportSummary(
      { mode: 'hub_side', copt_import_model: 'expected_surplus_profile' },
      { import_exact: { lole_hours: 10, delta_mw: 4 } }))
      .toMatch(/import rounded down to 4 MW levels/)
    expect(coptImportSummary(
      { mode: 'hub_side', copt_import_model: 'expected_surplus_profile' },
      { import_exact: { lole_hours: 10, delta_mw: 1 } })).not.toMatch(/rounded/)
  })

  it('shows the COPT caveat and fidelity notes, and nothing on an older report', () => {
    const report = { ...REPORT, sections: { fmea_top: { status: 'ok' as const, note: null,
      payload: { top: [], copt_fidelity_note: 'areas [6] held UP',
        fleet_scope: { mode: 'hub_side' as const,
          copt_import_note: 'may over- or under-state LOLE against the MC' } } } } }
    expect(fmeaCoptNotes(report)).toEqual([
      'may over- or under-state LOLE against the MC', 'areas [6] held UP'])
    expect(fmeaCoptNotes(REPORT)).toEqual([])
    // C#14: a study saved before the expected ΔEUE says so first, on its own line.
    const old = { ...REPORT, sections: { fmea_top: { status: 'ok' as const, note: null,
      payload: { top: [], copt_fidelity_note: 'areas [6] held UP',
        delta_eue_caveat: 'Saved before the expected basis.' } } } }
    expect(fmeaCoptNotes(old)).toEqual(['Saved before the expected basis.', 'areas [6] held UP'])
  })

  it('does not call a zero-rate event an event, and keeps ignored entries', () => {
    expect(commonModeLines({ mode: 'hub_side', import_common_mode: [
      { link: 'p', rate: 0, mttr_hours: 24, basis: 'FOR', area: 0, applied: true, reason: null },
      { link: 'x', rate: 0.1, mttr_hours: null, basis: 'FOR', area: null, applied: false,
        reason: 'whole-network scope (no identified hub boundary) — common-mode data not modelled' },
    ] })).toEqual([
      'p: common-mode q=0 — no effect',
      'x: common-mode data not applied — whole-network scope (no identified hub boundary) — common-mode data not modelled',
    ])
  })

  it('does not list idle grid storage as dispatched', () => {
    expect(gridAreasSummary({ mode: 'hub_side', grid_areas: [{
      area: 0, links: ['a'], sampled: true, units: ['g'], n_units: 1, capacity_mw: 1,
      demand_peak_mw: 1, storage: ['bat'], storage_dispatched: false }] }))
      .not.toMatch(/dispatched/)
  })

  it('renders a CommonMode FMEA row and the COPT notes', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, fmea_top: 'ok' as const },
      sections: {
        fmea_top: { status: 'ok' as const, note: 'Link-primary',
          payload: { top: [{ rank: 1, mode_id: 'common_mode:poc:forced_outage',
            component_class: 'CommonMode', name: 'common_mode:poc', failure_class: 'A',
            criticality_eur_per_year: 1200, delta_eue_mwh: 8 }],
          fleet_scope: { mode: 'hub_side' as const, copt_import_model: 'two_state' as const,
            copt_common_mode: 'event_mixture' as const,
            copt_import_note: 'common-mode events are MIXED exactly' } } },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-fmea-top-row-1')).textContent)
      .toMatch(/CommonMode/)
    expect(screen.getByTestId('eh-fmea-top-copt-notes').textContent)
      .toMatch(/MIXED exactly/)
    expect(screen.getByTestId('eh-fmea-top-copt-import').textContent)
      .toMatch(/common-mode events mixed exactly/)
  })
})

describe('merge of master (2026-09-28): one rendering, both payload shapes', () => {
  it('normalises a stored certified/failed verdict to the P11 vocabulary', () => {
    expect(normalisedVerdict('certified')).toBe('pass')
    expect(normalisedVerdict('failed')).toBe('fail')
    expect(normalisedVerdict('no_target')).toBeNull()
    expect(normalisedVerdict('not_established')).toBeNull()
    expect(normalisedVerdict('inconclusive')).toBe('inconclusive')
    expect(normalisedVerdict(undefined)).toBeNull()
  })

  it('labels an import the P11 boundary did not count', () => {
    expect(importModelLabel({ metric: 'mc_lole', import_model: 'excluded',
      import_firmness: 'not_counted', fleet_scope: { mode: 'hub_side' } }))
      .toMatch(/not counted in the MC.*decision 6/)
  })

  it('lists the Class-B ranking first, then the class-A screening block', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, fmea_top: 'ok' as const },
      sections: {
        fmea_top: { status: 'ok' as const, note: 'Link-primary residual risk',
          payload: {
            rows: [{ mode_id: 'link:feed1:forced_outage', name: 'feed1',
              component_class: 'Link', failure_class: 'B',
              criticality_eur_per_year: 900, delta_eue_mwh: 4 }],
            class_a: { status: 'ok', rows: [{ rank: 1,
              mode_id: 'generator:base:forced_outage', component_class: 'Generator',
              name: 'base', failure_class: 'A', criticality_eur_per_year: 300 }],
              fleet_scope: { mode: 'hub_side', copt_import_model: 'two_state' },
              import_link_ranking: { import_poc: 'class_b' },
              import_link_ranking_note: 'ranked ONCE' },
          } },
      },
    }
    // Ranked within each class (owner's Q2 rule, merge review N1).
    expect(fmeaTopModes(report).map(m => [m.rank, m.failure_class, m.name]))
      .toEqual([[1, 'B', 'feed1'], [1, 'A', 'base']])
    expect(fmeaTopCsvRows(report).map(r => r.slice(0, 2)))
      .toEqual([[1, 'B'], [1, 'A']])
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'weak_flexible', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-fmea-top-row-1')).getAttribute('data-class'))
      .toBe('B')
    expect(screen.getByTestId('eh-fmea-top-row-2').getAttribute('data-class')).toBe('A')
    expect(screen.getByTestId('eh-fmea-top-row-1').getAttribute('data-rank')).toBe('B1')
    expect(screen.getByTestId('eh-fmea-top-row-2').getAttribute('data-rank')).toBe('A1')
    expect(screen.getByTestId('eh-fmea-top-row-2').textContent).toMatch(/A1/)
    expect(screen.getByTestId('eh-fmea-top-engines-note').textContent)
      .toMatch(/ranked separately/)
    expect(screen.getByTestId('eh-fmea-top-copt-import').textContent)
      .toMatch(/two-state unit/)
    expect(screen.getByTestId('eh-fmea-top-import-ranking').textContent)
      .toMatch(/import_poc: Class-B row/)
  })

  it('says why the class-A screening is missing, never inventing rows', async () => {
    const report = {
      ...REPORT,
      completeness: { ...REPORT.completeness, fmea_top: 'ok' as const },
      sections: {
        fmea_top: { status: 'ok' as const, note: null,
          payload: {
            rows: [{ mode_id: 'link:feed1:forced_outage', name: 'feed1',
              criticality_eur_per_year: 900 }],
            class_a: { status: 'not_established', rows: [],
              reason: 'nothing to sample: no electrical generator carries resolvable occurrence data' },
          } },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report,
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-fmea-class-a-reason')).textContent)
      .toMatch(/occurrence data/)
    expect(screen.queryByTestId('eh-fmea-top-row-2')).toBeNull()
  })

  it('shows the per-year LOLE with the CI on the same basis', async () => {
    const report = {
      ...REPORT,
      mc_lole_h: 12.5,
      completeness: { ...REPORT.completeness, certification: 'ok' as const },
      sections: {
        certification: { status: 'ok' as const, note: null, payload: {
          metric: 'mc_lole', verdict: 'fail', horizon_years: 0.5,
          lole_h_per_year: 12.5, mc_lole_h: 12.5, lole_ci: [5.0, 7.5],
          target_lole_h: 3 } },
      },
    }
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'off_grid', report,
    } as never)
    await openPanel()
    const line = await screen.findByTestId('eh-certification-lole')
    expect(line.textContent).toMatch(/12\.50 h\/yr \[10\.00, 15\.00\]/)
  })
})

describe("owner's Q3 rule: the knee needs three solved points", () => {
  const frontier = (n: number, extra: Record<string, unknown> = {}) => ({
    ...REPORT,
    completeness: { ...REPORT.completeness, frontier: 'ok' as const },
    sections: { frontier: { status: 'ok' as const, note: null, payload: {
      knee_index: 0, ...extra,
      points: [[40, 1000, 9], [20, 1500, 5], [10, 9000, 2]].slice(0, n).map(
        ([t, c, e]) => ({ target_permyriad: t, status: 'ok',
          point: { total_system_cost_eur: c, achieved_ens_mwh: e } })),
    } } },
  })

  it('does not mark a knee with fewer than three solved points', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid',
      report: frontier(2, { knee_status: 'not_established',
        knee_note: 'a knee needs at least 3 solved points; 2 solved' }),
    } as never)
    await openPanel()
    await screen.findByTestId('eh-frontier')
    expect(screen.queryByTestId('eh-frontier-knee')).toBeNull()
    expect(screen.getByTestId('eh-frontier-knee-note').textContent)
      .toMatch(/Knee not established: a knee needs at least 3 solved points; 2 solved/)
  })

  it('says why the plans do not decide the knee, in the words of the study', async () => {
    const note = 'No knee is read: between 10 ‱ and 5 ‱ the costs differ by less than the precision of the plans.'
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid',
      report: frontier(3, { knee_index: null, knee_status: 'not_established', knee_note: note, knee_open: true }),
    } as never)
    await openPanel()
    expect((await screen.findByTestId('eh-frontier-knee-note')).textContent).toBe(note)
  })

  it('marks the knee from three solved points', async () => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
      status: 'done', study: 'eh_study', archetype: 'strong_grid', report: frontier(3),
    } as never)
    await openPanel()
    await screen.findByTestId('eh-frontier')
    expect(screen.getByTestId('eh-frontier-knee')).toBeTruthy()
    expect(screen.getByTestId('eh-frontier-row-0').getAttribute('data-knee')).toBe('true')
    expect(screen.queryByTestId('eh-frontier-knee-note')).toBeNull()
  })
})

describe('no reliability verdict for this site type (template-e2e 11)', () => {
  for (const id of ['eh_h2_hub', 'eh_h2_hub_staged', 'eh_ammonia_staged', 'eh_ipp_hybrid']) {
    it(`${id}: plain statement; no ENS figures or certification chip`, async () => {
      vi.mocked(resultsApi.getEhTemplate).mockResolvedValue({
        id, name: id, recommended_archetype: 'strong_grid' } as never)
      vi.mocked(resultsApi.getEhStudy).mockResolvedValue({
        status: 'done', study: 'eh_study', archetype: 'strong_grid',
        report: { ...REPORT, ens_cap_permyriad: 10, achieved_ens_permyriad: 0,
          completeness: { ...(REPORT.completeness ?? {}), certification: 'skipped' } },
      } as never)
      await openPanel()
      const note = await screen.findByTestId('eh-no-verdict')
      expect(note.textContent).toContain('No reliability verdict for this site type.')
      expect(note.textContent).toContain('Check instead:')
      expect(screen.queryByTestId('eh-report-ens-cap')).toBeNull()
      expect(screen.queryByTestId('eh-report-ens-achieved')).toBeNull()
      expect(screen.queryByTestId('eh-section-certification')).toBeNull()
    })
  }
})
