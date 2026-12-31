// The investment case run and results (IC P4 WP4.7b): run → progress → abort
// with a mocked API; a fixture report with not-established headlines and a
// stale record renders the markers (never 0 or blank); the WACC gate chip's
// three states; the cashflow, debt and tax tables; the xlsx link; every
// button named.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { financeApi, StudyBusyError } from '../../../api/finance'
import type { InvestmentCaseReportPayload, InvestmentCaseStudy } from '../../../api/types'
import InvestmentCaseView from './InvestmentCaseView'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'

vi.mock('../../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi, getInvestmentCase: vi.fn(),
    startInvestmentCase: vi.fn(), abortInvestmentCase: vi.fn(), getReport: vi.fn(), getFinance: vi.fn() } }
})
// The Capture table (IPP ticket 05) reads the network's plants: none here.
vi.mock('../../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getGenerators: vi.fn(async () => []),
    getStorageUnits: vi.fn(async () => []) } }
})
// The scope (W4a): unread by default (every block shows); one test reads a
// scope with Commercial & finance off.
const getFlowScope = vi.fn()
vi.mock('../../../api/flow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/flow')>()),
  getFlowScope: (...a: unknown[]) => getFlowScope(...a),
}))

// The campus lines open their panels through the shared navigation (UX).
const openPanel = vi.fn()
vi.mock('../openPanel', () => ({ openPanel: (...a: unknown[]) => openPanel(...a) }))

const api = vi.mocked(financeApi)

const YEARS = [2030, 2031, 2032]
const COMPLETENESS = { design: 'skipped', commercial: 'skipped', dispatch_modes: 'skipped',
  participants: 'ok', project: 'ok', debt: 'ok', tax: 'not_established', tax_equity: 'skipped',
  uncertainty: 'skipped', gates: 'not_established' } as const

/** The export view plus the sections, as the report route may serve it. */
const REPORT: InvestmentCaseReportPayload = {
  case_id: 'investment_case', assumptions_hash: 'abcdef0123456789', packs: { us_federal: 'h1' },
  project_irr_pre_tax: 0.085,
  project_irr_post_tax: null,
  npv_at_wacc: 1234567.8,
  lcoe_finance_consistent_eur_per_mwh: 55.5,
  ppa_price_for_target_irr_eur_per_mwh: null,
  min_dscr: 1.3, avg_dscr: 1.45, llcr: null, plcr: null,
  wacc_vs_discount_rate_consistent: null,
  completeness: { ...COMPLETENESS },
  sections: {
    project: { status: 'ok', payload: {
      years: YEARS, equity_post_tax_irr: 0.12, equity_pre_tax_irr: 0.14, equity_post_tax_npv: null,
      lifecycle_npv: -5000000, payback_years: 7.25, solved_ppa_price: null, solve_ppa_status: null,
      has_counterfactual: true, incremental_net: [0, 100, 110], counterfactual_net: [0, -900, -910],
      flags: ['load_shed_excluded:1.5', 'template_annualised:1.2'] } },
    debt: { status: 'ok', payload: {
      amount: 6000000, cfads: [null, 900000, 910000], service: [null, 600000, 610000],
      dscr: [null, 1.5, 1.49], tranches: [{ index: 0, kind: 'term_loan', amount: 6000000 }],
      flags: [] } },
    tax: { status: 'not_established', note: 'tax_pack_missing', payload: {
      tax_pack_id: null, layers: { federal: { liability: [0, 10, 12], taxable: [0, 50, 60],
                                              remaining_basis: null } } } },
    gates: { status: 'not_established', note: 'the WACC gate needs wacc_nominal',
             payload: { wacc_vs_discount_rate_consistent: null,
                        legs: { discount_rate: null, asset_rates: null, inflation: 'n/a' } } },
  },
  cashflow_lines: [
    { year: 2030, participant: 'owner', counterparty: 'external', value_stream: 'capex', amount: -1000,
      provenance: { source: 'capex', mode: 'pf' } },
    { year: 2031, participant: 'owner', counterparty: 'grid', value_stream: 'energy_export', amount: 300,
      provenance: { source: 'ledger', mode: 'pf' } },
    { year: 2031, participant: 'owner', counterparty: 'grid', value_stream: 'energy_export', amount: 20,
      provenance: { source: 'ledger', mode: 'pf' } },
    { year: 2031, participant: 'owner', counterparty: 'lender', value_stream: 'interest', amount: -50,
      provenance: { source: 'debt', mode: 'pf' } },
  ],
}

function renderView() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><InvestmentCaseView /></QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  getFlowScope.mockReturnValue(new Promise(() => {}))
  api.getInvestmentCase.mockResolvedValue(null)
  api.getReport.mockResolvedValue(null)
  api.getFinance.mockResolvedValue({ finance: null, digest: '', status: 'not_set' })
  api.startInvestmentCase.mockResolvedValue({ status: 'running' })
  api.abortInvestmentCase.mockResolvedValue({ status: 'running', aborting: true })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('InvestmentCaseView', () => {
  it('says why ageing is not known once, above the rows (E5-21)', async () => {
    const flag = 'ageing_not_established:no_solve_left_in_run_budget'
    const note = `operating:line_not_established:${flag}`
    api.getReport.mockResolvedValue({ ...REPORT, project_irr_pre_tax: null, npv_at_wacc: null,
      sections: { ...REPORT.sections,
        tax: { status: 'not_established', note, payload: {} },
        project: { status: 'not_established', note, payload: { years: YEARS, flags: [flag],
          project_post_tax_npv: null, project_post_tax_irr: null } } } })
    renderView()
    const report = await screen.findByTestId('ic-report')
    expect(report.textContent!.split('the effect of solar and wind ageing is not known')).toHaveLength(2)
    expect(screen.getByTestId('ic-ageing-not-known').textContent).toMatch(/^Not established: the effect/)
    expect(screen.getByTestId('ic-headline-npv_at_wacc').textContent)
      .toBe('Not established: ageing of solar and wind, see above')
  })

  it('runs, shows the progress, and aborts', async () => {
    const { container } = renderView()
    expect((await screen.findByTestId('ic-not-run')).textContent).toMatch(/^Not run yet\. /)
    const running: InvestmentCaseStudy = { status: 'running', stage: 'run_engine',
      stages: ['build_case', 'load_pack', 'run_engine', 'assemble', 'store'],
      stages_done: ['build_case', 'load_pack'] }
    api.getInvestmentCase.mockResolvedValue(running)
    fireEvent.click(screen.getByRole('button', { name: 'Run the investment case' }))
    await waitFor(() => expect(api.startInvestmentCase).toHaveBeenCalledTimes(1))
    const progress = await screen.findByTestId('ic-progress')
    expect(progress.textContent).toMatch(/run engine · 2 of 5 · 40 %/)
    expect(screen.getByLabelText('Investment case progress')).toBeTruthy()
    expect((screen.getByTestId('ic-run') as HTMLButtonElement).disabled).toBe(true)
    // While it runs, the previous report is not shown as current.
    expect(screen.queryByTestId('ic-report')).toBeNull()
    expectAllButtonsNamed(container)
    api.getInvestmentCase.mockResolvedValue({ status: 'aborted' })
    fireEvent.click(screen.getByRole('button', { name: 'Abort' }))
    await waitFor(() => expect(api.abortInvestmentCase).toHaveBeenCalledTimes(1))
    expect((await screen.findByTestId('ic-aborted')).textContent).toMatch(/aborted/)
    expect(screen.queryByTestId('ic-abort')).toBeNull()
    expect((screen.getByTestId('ic-run') as HTMLButtonElement).disabled).toBe(false)
  })

  it('reads a fraction progress too', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'running', progress: 0.25 })
    renderView()
    expect((await screen.findByTestId('ic-progress')).textContent).toMatch(/25 %/)
  })

  it('a blocked run names what blocks it', async () => {
    api.startInvestmentCase.mockRejectedValue(new StudyBusyError('a frontier study is running'))
    renderView()
    fireEvent.click(await screen.findByRole('button', { name: 'Run the investment case' }))
    expect((await screen.findByTestId('ic-blocked')).textContent).toMatch(/frontier study is running/)
  })

  it('a refused or failed run says why', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'refused', error: 'no owner assets',
                                              error_code: 'no_owner' })
    renderView()
    expect((await screen.findByTestId('ic-error')).textContent)
      .toBe('The investment case could not finish: no owner assets.')
  })

  it('a stale report with no named part names every input, the IC G3 ones too', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed: [], reason: 'hash_differs' } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-stale').textContent)
      .toMatch(/the tax pack, the owner assets' investment columns, the grid checks' equipment or the run it reads changed/)
  })

  it('names the IC G3 staleness parts as the fallback text does', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed: ['extra_assets', 'owner_assets'] } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-stale').textContent)
      .toMatch(/Out of date: the grid checks' equipment, the owner assets' investment columns changed/)
  })

  it.each([
    [['solve_rules'], 'Out of date: the app now solves this project more accurately. Run the solve again, then the investment case.'],
    [['finance_inputs', 'solve_rules'], 'Out of date: finance inputs, how the app solves this project changed since this report was computed. Run the solve again, then the investment case.'],
  ])('sends the user to the solve first when only the app changed: %j', async (changed, text) => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-stale').textContent).toBe(text)
  })

  it('says in words that a case is out of date because the LCOE rule changed (E5-01)', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed: ['case_rules'] } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-stale').textContent)
      .toMatch(/Out of date: how the app works out this case changed/)
  })

  it('a comparison baseline that could not run is said beside the headlines (#283 review)', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true } })
    const rep = structuredClone(REPORT)
    const project = rep.sections!.project!.payload as Record<string, unknown>
    project.counterfactual = { present: true, flags: ['counterfactual_exceeds_connection'] }
    api.getReport.mockResolvedValue(rep)
    renderView()
    await screen.findByTestId('ic-report')
    const caveat = screen.getByTestId('ic-baseline-caveat')
    expect(caveat.textContent).toMatch(/more than the connection can carry/)
    expect(caveat.textContent).toMatch(/NPV, IRR and payback/)
    // Right after the headline figures, before the counterfactual detail.
    expect(screen.getByTestId('ic-headlines').nextElementSibling).toBe(caveat)
  })

  it('says next to the headlines what the figures are compared with (owner decision 2026-10-15)', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true } })
    const rep = structuredClone(REPORT)
    const project = rep.sections!.project!.payload as Record<string, unknown>
    project.counterfactual = { present: true, counterfactual_basis: 'site_today',
      basis: 'compared with the site as it stands today (existing assets kept, new builds removed, re-solved)',
      notes: ['pv has no typed cost; treated as a new investment. Type overnight 0 if it already exists.'] }
    api.getReport.mockResolvedValue(rep)
    renderView()
    await screen.findByTestId('ic-report')
    const basis = screen.getByTestId('ic-cf-basis')
    expect(basis.textContent).toBe(
      'Compared with the site as it stands today (existing assets kept, new builds removed, re-solved).')
    expect(basis.getAttribute('data-basis')).toBe('site_today')
    expect(screen.getByTestId('ic-cf-notes').textContent).toMatch(/pv has no typed cost/)
  })

  it('states the island-capability break-even beside the NPV (owner decision 2026-10-15)', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true } })
    const rep = structuredClone(REPORT)
    const project = rep.sections!.project!.payload as Record<string, unknown>
    project.island_breakeven = { eur_per_year: 693523, text:
      'The island capability must be worth at least EUR 693,523 a year (2027 money, escalating with opex) for the plan to break even. Per outage hour: needs an outage duration (enter the expected outage hours a year and their source). No value of lost load is assumed.' }
    api.getReport.mockResolvedValue(rep)
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-island-breakeven').textContent).toMatch(/at least EUR 693,523 a year.*break even.*needs an outage duration/)
  })

  it('with Commercial & finance off, the revenue and capture tables give way to adding it (W4a)', async () => {
    getFlowScope.mockResolvedValue({
      scope: { version: 1, groups: ['capacity', 'handoff'], source: 'project', preset_id: 'eh_ipp_hybrid',
        options: { capacity: ['sizing', 'dispatch'], grid: [], control: [], reliability: [],
          commercial: ['tariffs', 'contracts'], handoff: ['reports'] } },
      cards: [{ id: 'commercial', label: 'Commercial & finance', locked_reason: null,
        intended: ['tariffs', 'contracts'], sections: ['commercial'], chip: 'Commercial',
        options: [{ id: 'tariffs', label: 'Tariffs & bill', status: 'available', reason: null },
          { id: 'contracts', label: 'Contracts & PPAs', status: 'available', reason: null }] }],
      preset_id: 'eh_ipp_hybrid', preset_label: 'IPP', preset: { version: 1, groups: [], options: {} },
    })
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect((await screen.findByTestId('ic-revenue-scope-add')).textContent).toBe('Add Commercial & finance')
    expect(screen.queryByTestId('ic-revenue-streams')).toBeNull()
    expect(screen.queryByTestId('ic-revenue-unavailable')).toBeNull()
  })

  it('no baseline flag: no caveat', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.queryByTestId('ic-baseline-caveat')).toBeNull()
  })

  it('renders a report with not-established headlines and the stale marker', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed: ['finance', 'value_flows'] } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    const { container } = renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-stale').textContent).toMatch(/Out of date: the finance inputs, the value flows changed/)

    const h = (id: string) => screen.getByTestId(`ic-headline-${id}`).textContent ?? ''
    expect(h('project_irr_pre_tax')).toBe('8.50 %')
    expect(h('project_irr_post_tax')).toBe('not established')
    // te-e2e 52: money in the one money notation (UX-RULES-1107).
    expect(h('npv_at_wacc')).toBe('€\u00a01.2\u00a0m')
    expect(h('equity_irr_post_tax')).toBe('12.00 %')
    expect(h('equity_irr_pre_tax')).toBe('14.00 %')
    expect(h('equity_npv_post_tax')).toBe('not established')
    expect(h('lifecycle_npv')).toBe('-€\u00a05\u00a0m') // the minus before the symbol
    expect(h('payback_years')).toBe('7.3 years')
    expect(h('min_dscr')).toBe('1.30×')
    expect(h('avg_dscr')).toBe('1.45×')
    expect(h('llcr')).toBe('not established')
    expect(h('plcr')).toBe('not established')
    expect(h('lcoe')).toBe('€\u00a055.5/MWh')
    // No PPA price solve was asked for (solve_ppa_status null): nothing to establish, said so (finance-2 walk).
    expect(h('ppa_price')).toMatch(/^n\/a: no PPA price was asked for/)
    // No storage in the case: no LCOS row; no basis stated: said so.
    expect(screen.queryByTestId('ic-headline-lcos')).toBeNull()
    expect(screen.getByTestId('ic-basis').textContent).toBe('Price basis: not stated')
    // Never a zero or a blank where the report establishes nothing.
    for (const el of screen.getByTestId('ic-headlines').querySelectorAll('dd')) {
      expect(el.textContent?.trim()).not.toBe('')
      if (el.getAttribute('data-established') === 'false') expect(el.textContent).toMatch(/^(not established|n\/a: )/)
    }

    const gate = screen.getByTestId('ic-wacc-gate')
    expect(gate.getAttribute('data-state')).toBe('not_established')
    expect(gate.textContent).toMatch(/WACC gate: not established/)
    expect(gate.textContent).toMatch(/discount rate not established/)

    expect(screen.getByTestId('ic-counterfactual-statement').textContent).toMatch(/has a counterfactual/)
    expect(screen.getByTestId('ic-project-flags').textContent).toContain('The comparison excludes 1.5 MWh of shed load.')
    expect(screen.getByTestId('ic-project-flags').textContent).toContain('The sampled operating cash is scaled to a full year by a factor of 1.2.')

    expect(screen.getByTestId('ic-case-section-tax').getAttribute('data-status')).toBe('not_established')
    expect(screen.getByTestId('ic-case-section-project').getAttribute('data-status')).toBe('ok')

    // The cashflow table: years × streams, summed, with a total.
    const cf = screen.getByTestId('ic-cashflows')
    const y2031 = within(cf).getByTestId('ic-cashflow-2031')
    expect(y2031.textContent).toMatch(/320\.00/)
    expect(y2031.textContent).toMatch(/-50\.00|−50\.00/)
    // No tax pack → no post-tax equity cash: the Total is not established (the
    // lines without tax would read as established; WP4.7 review round 2, R2-1).
    expect(y2031.lastElementChild?.textContent).toBe('not established')
    expect(within(cf).getByTestId('ic-cashflows-incomplete').textContent).toMatch(/tax_pack_missing/)
    expect(within(cf).getByTestId('ic-cashflow-2030').textContent).toMatch(/—/)

    // The debt schedule: a row per year with the DSCR; unknown years are
    // "not established", not 0.
    const debt = screen.getByTestId('ic-debt')
    const table = within(debt).getAllByRole('table')[0]
    expect(within(table).getByRole('columnheader', { name: 'dscr' })).toBeTruthy()
    const rows = within(table).getAllByRole('row')
    expect(rows[1].textContent).toMatch(/2030/)
    expect(rows[1].textContent).toMatch(/not established/)
    expect(rows[2].textContent).toMatch(/1\.50/)

    // The tax by layer, with the section's reason.
    const tax = screen.getByTestId('ic-tax')
    expect(tax.textContent).toMatch(/Not established: tax_pack_missing/)
    expect(within(tax).getByText('federal')).toBeTruthy()
    expect(tax.textContent).toMatch(/remaining basis/)

    const link = screen.getByTestId('ic-export-xlsx') as HTMLAnchorElement
    expect(link.getAttribute('href')).toBe('/api/results/investment_case/export.xlsx')
    expect(link.hasAttribute('download')).toBe(true)
    expect(link.textContent).toBe('Export (xlsx)')
    expectAllButtonsNamed(container)
  })

  it('shows the WACC gate as consistent or differs from either shape', async () => {
    api.getReport.mockResolvedValue({ ...structuredClone(REPORT), gates: { wacc_vs_discount_rate_consistent: true } })
    renderView()
    expect((await screen.findByTestId('ic-wacc-gate')).getAttribute('data-state')).toBe('consistent')
    cleanup()
    api.getReport.mockResolvedValue({ ...structuredClone(REPORT), wacc_vs_discount_rate_consistent: false })
    renderView()
    const gate = await screen.findByTestId('ic-wacc-gate')
    expect(gate.getAttribute('data-state')).toBe('differs')
    expect(gate.textContent).toMatch(/differs/)
  })

  it('notes a shorter cell life beside the NPV only while the case is up to date', async () => {
    api.getReport.mockResolvedValue(REPORT)
    const short_lived_cells = [{ asset: 'bess', part: 'energy', sizing_years: 25, finance_years: 7 }]
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true, verdict: { state: 'fresh', broken: [] } }, short_lived_cells })
    renderView()
    expect((await screen.findByTestId('ic-cell-life')).textContent).toContain('they last 7 years')
    cleanup()
    api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true, stale: true }, short_lived_cells })
    renderView()
    await screen.findByTestId('ic-stale')
    expect(screen.queryByTestId('ic-cell-life')).toBeNull()
  })

  it('says which inflation the sizing and the finance inputs used, from the record of the solve', async () => {
    const gates = (legs: object, values: object) => {
      const rep = structuredClone(REPORT)
      rep.sections = { ...rep.sections, gates: { status: 'ok', note: null, payload: { legs, values } } } as typeof rep.sections
      api.getReport.mockResolvedValue(rep)
      renderView()
    }
    gates({ inflation: 'differs', annuity_basis: 'ok' }, { inflation: 0.02, lp_inflation_rate: 0 })
    expect((await screen.findByTestId('ic-inflation-notes')).textContent)
      .toContain('Sizing used 0 % inflation and the finance inputs use 2 %')
    expect(screen.getByRole('button', { name: 'Finance inputs ›' })).toBeTruthy()
    cleanup()
    gates({ inflation: 'ok', annuity_basis: 'differs' }, { inflation: 0.02, lp_inflation_rate: 0.02 })
    expect((await screen.findByTestId('ic-inflation-notes')).textContent)
      .toContain('sized without taking inflation out of the discount rate, so the yearly cost of each investment is higher')
    expect(screen.queryByRole('button', { name: 'Finance inputs ›' })).toBeNull()
    cleanup()
    gates({ inflation: 'ok', annuity_basis: 'differs' }, { inflation: 0, lp_inflation_rate: 0 })
    await screen.findByTestId('ic-report')
    expect(screen.queryByTestId('ic-inflation-notes')).toBeNull()
    cleanup()
    gates({ inflation: 'differs', annuity_basis: 'differs' }, { inflation: 0.03, lp_inflation_rate: 0.02 })
    await screen.findByTestId('ic-inflation-notes')
    expect(screen.getByRole('button', { name: 'Finance inputs ›' })).toBeTruthy()
    act(() => useUIStore.setState({ uiMode: 'expert' }))
    fireEvent.click(screen.getByRole('button', { name: 'Inflation rate ›' }))
    expect(useUIStore.getState()).toMatchObject({ uiMode: 'expert', activeSlidePanel: 'economics', economicsTabRequest: 'finance' })
    expect(useUIStore.getState().flowReturn).toMatchObject({ label: 'Investment case', resultsBack: { tab: 'investment', section: 'case' } })
    cleanup()
    gates({ inflation: null }, { inflation: 0.02, lp_inflation_rate: null })
    await screen.findByTestId('ic-report')
    expect(screen.queryByTestId('ic-inflation-notes')).toBeNull()
  })

  it('a project section not established marks the cash table incomplete (review B2)', async () => {
    const rep = structuredClone(REPORT)
    rep.completeness = { ...COMPLETENESS, project: 'not_established' }
    api.getReport.mockResolvedValue(rep)
    renderView()
    await screen.findByTestId('ic-report')
    const cf = screen.getByTestId('ic-cashflows')
    expect(within(cf).getByTestId('ic-cashflows-incomplete').textContent).toMatch(/incomplete/)
    const row = within(cf).getByTestId('ic-cashflow-2031')
    expect(row.lastElementChild?.textContent).toBe('not established')
  })

  it('totals are the engine\'s equity cash; counterfactual lines get their own columns (review r2)', async () => {
    const rep = structuredClone(REPORT)
    rep.completeness = { ...COMPLETENESS, tax: 'ok' }
    const sections = rep.sections as Record<string, { status: string; note?: string | null;
      payload: Record<string, unknown> }>
    sections.tax = { status: 'ok', payload: {} }
    // A real-shaped counterfactual case (an engine dump): the operating status
    // says terminal not established — the cash stage defers a book value — but
    // the engine resolved it and each year's lines sum to the equity cash.
    sections.project.payload = { ...sections.project.payload,
      operating_status: { operating: 'ok', capex: 'ok', terminal: 'not_established' },
      cash: { equity_post_tax: [-1000, 330, 250] } }
    rep.cashflow_lines = [
      { year: 2030, participant: 'owner', counterparty: 'external', value_stream: 'capex', amount: -1000,
        provenance: { source: 'capex', mode: 'pf' } },
      { year: 2031, participant: 'owner', counterparty: 'grid', value_stream: 'energy_import', amount: -60,
        provenance: { source: 'ledger', mode: 'pf' } },
      { year: 2031, participant: 'owner', counterparty: 'grid', value_stream: 'energy_import', amount: 100,
        provenance: { source: 'counterfactual:bill', mode: 'pf', source_id: 'bill' } },
      { year: 2031, participant: 'owner', counterparty: 'offtaker', value_stream: 'ppa_settlement',
        amount: 290, provenance: { source: 'ledger', mode: 'pf' } },
      { year: 2032, participant: 'owner', counterparty: 'external', value_stream: 'terminal_value',
        amount: 200, provenance: { source: 'terminal_value', mode: 'pf' } },
      { year: 2032, participant: 'owner', counterparty: 'offtaker', value_stream: 'ppa_settlement',
        amount: 40, provenance: { source: 'ledger', mode: 'pf' } },
    ]
    api.getReport.mockResolvedValue(rep)
    renderView()
    await screen.findByTestId('ic-report')
    const cf = screen.getByTestId('ic-cashflows')
    expect(within(cf).queryByTestId('ic-cashflows-incomplete')).toBeNull()
    expect(within(cf).getByRole('columnheader', { name: 'avoided vs counterfactual · energy import' }))
      .toBeTruthy()
    expect(within(cf).getByRole('columnheader', { name: 'energy import' })).toBeTruthy()
    expect(within(cf).getByTestId('ic-cashflows-avoided').textContent).toMatch(/not money received/)
    const y2031 = within(cf).getByTestId('ic-cashflow-2031')
    expect(y2031.textContent).toMatch(/100\.00/)        // the avoided cost, apart
    expect(y2031.lastElementChild?.textContent).toBe('330.00')
    // 2032: the lines (240) do not sum to the equity cash (250) — shown, not hidden.
    expect(within(cf).getByTestId('ic-cashflow-2032').lastElementChild?.textContent).toBe('250.00')
    expect(within(cf).getByTestId('ic-cashflows-mismatch').textContent).toMatch(/2032/)
  })

  it('a not-established line reads "not established" in its cells (P4 gate B2)', async () => {
    const rep = structuredClone(REPORT)
    const sections = rep.sections as Record<string, { payload: Record<string, unknown> }>
    sections.project.payload = { ...sections.project.payload, owner: 'owner',
      lines_not_established: [{ key: 'bill:energy', value_stream: 'energy_import',
                                counterparty: 'retailer', source: 'bill', years: [2031, 2032] }] }
    api.getReport.mockResolvedValue(rep)
    renderView()
    await screen.findByTestId('ic-report')
    const cf = screen.getByTestId('ic-cashflows')
    const header = within(cf).getAllByRole('columnheader').map(h => h.textContent)
    const col = header.indexOf('energy import')
    expect(col).toBeGreaterThan(0)
    for (const y of [2031, 2032]) {
      const cells = within(cf).getByTestId(`ic-cashflow-${y}`).children
      expect(cells[col].textContent).toBe('not established')
      expect(cells[col].getAttribute('data-established')).toBe('false')
    }
  })

  it('an unconfirmable currency says why, not "changed" (review B4)', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed: [], reason: 'solve_in_flight' } })
    api.getReport.mockResolvedValue(structuredClone(REPORT))
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-stale').textContent).toMatch(/a solve is running/)
    expect(screen.getByTestId('ic-stale').textContent).not.toMatch(/changed/)
  })

  it('an all-equity report says its debt ratios do not apply (finance walk 05)', async () => {
    api.getReport.mockResolvedValue({ ...REPORT, min_dscr: null, avg_dscr: null, llcr: null, plcr: null,
      sections: { ...REPORT.sections, debt: { status: 'ok', payload: { tranches: [], min_dscr: null, avg_dscr: null, llcr: null, plcr: null } } } })
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-headline-min_dscr').textContent).toBe('n/a: there is no debt')
    expect(screen.getByTestId('ic-headline-plcr').textContent).toBe('n/a: there is no debt')
  })

  it('an export-only report (no sections) still says what is not established', async () => {
    api.getReport.mockResolvedValue({ case_id: 'c', assumptions_hash: 'abcdef012345',
      project_irr_pre_tax: null, project_irr_post_tax: 0.06, npv_at_wacc: null,
      lcoe_finance_consistent_eur_per_mwh: null, ppa_price_for_target_irr_eur_per_mwh: null,
      min_dscr: null, avg_dscr: null, llcr: null, plcr: null, wacc_vs_discount_rate_consistent: true,
      completeness: { ...COMPLETENESS } })
    renderView()
    await screen.findByTestId('ic-report')
    expect(screen.getByTestId('ic-headline-project_irr_post_tax').textContent).toBe('6.00 %')
    expect(screen.getByTestId('ic-headline-equity_irr_post_tax').textContent).toBe('not established')
    expect(screen.getByTestId('ic-headline-payback_years').textContent).toBe('not established')
    expect(screen.getByTestId('ic-cashflows-unavailable').textContent).toMatch(/not established/)
    expect(screen.getByTestId('ic-counterfactual-statement').textContent).toMatch(/states no counterfactual/)
    expect(screen.getByTestId('ic-debt').textContent).toMatch(/serves no detail/)
    expect(screen.getByTestId('ic-tax').textContent).toMatch(/Not established/)
    expect(screen.getByTestId('ic-export-xlsx')).toBeTruthy()
  })
})

// ── campus-IC 02 and 05: the campus equipment the case took ─────────────────

const MONEY = 'EUR, 2026 money (the case currency year)'
const campusAsset = (name: string, over: Record<string, unknown> = {}) => ({
  name, kind: 'transformer', basis: 'lump', quantity: 1, overnight_cost: 1800000, build_year: 2030,
  source: 'campus_study', source_hash: '0123456789abcdef', money_year: MONEY, cod: '2030-01-01',
  provenance: 'assumed', illustrative: true, ...over })

function campusReport(project: Record<string, unknown>, flags: string[] = []): InvestmentCaseReportPayload {
  const rep = structuredClone(REPORT)
  const p = rep.sections!.project!.payload as Record<string, unknown>
  Object.assign(p, project, { flags: [...(p.flags as string[]), ...flags] })
  return rep
}

async function renderCampus(project: Record<string, unknown>, flags: string[] = [],
                            study: Partial<InvestmentCaseStudy> = {}) {
  api.getInvestmentCase.mockResolvedValue({ status: 'done', report: { present: true, stale: false },
                                            ...study })
  api.getReport.mockResolvedValue(campusReport(project, flags))
  const view = renderView()
  await screen.findByTestId('ic-report')
  return view
}

describe('InvestmentCaseView: costs in another money year or currency (MONEY-YEAR-2, -3)', () => {
  const row = (i: number, over = {}) => ({ asset: `wind_${i}`, item: 'investment', item_text: 'investment', period: null, amount: 1e6,
    currency: 'EUR', money_year: 2025, converted: 1104080.8, year_from_investment: false, ...over })
  const kept = (i: number) => ({ asset: `g${i}`, item: 'investment', text: `G${i}, investment: no money year is recorded` })
  const block = (over = {}) => ({ money_conversion: { to_year: 2030, currency: 'EUR', title: 'Costs converted to 2030 EUR',
    lead: 'At its capex escalation of 2 % a year.', lead_default_rate: 'At the default capex escalation of 2 % a year.',
    warning: null, converted: [row(1), row(1, { item: 'fixed_om', item_text: 'yearly fixed O&M', amount: 2e4, converted: 22081.6, year_from_investment: true })],
    kept: [], ...over } })

  it('the converted costs: recorded, money year and converted, each with its unit', async () => {
    await renderCampus(block())
    expect(screen.getByTestId('ic-money-conversion').textContent).toContain('Costs converted to 2030 EUR')
    expect(screen.getByTestId('ic-money-lead').textContent).toBe('At its capex escalation of 2 % a year.')
    const [head, inv, fom] = within(screen.getByTestId('ic-money-converted')).getAllByRole('row').map(r =>
      Array.from(r.children).map(c => c.textContent))
    expect(head).toEqual(['Asset', 'Cost', 'Recorded', 'Money year', 'In 2030 EUR'])
    expect(inv.slice(0, 2)).toEqual(['wind 1', 'investment'])
    expect(inv[3]).toBe('2025')
    expect([inv[2], inv[4]]).toEqual(['1,000,000 EUR', '1,104,081 EUR'])
    expect(fom[1]).toBe('yearly fixed O&M')
    expect(fom[3]).toBe('2025, taken from its investment cost Assumed')
    expect(fom[2]).toMatch(/EUR per year$/)
    expect(fom[4]).toMatch(/EUR per year$/)
    expect(screen.queryByTestId('ic-currency-warning')).toBeNull()
    expect(screen.queryByTestId('ic-money-kept')).toBeNull()
  })

  it('writes no cents, except below 100', async () => {
    await renderCampus(block({ converted: [row(1, { amount: 1234.56, converted: 99.456 })] }))
    const cells = within(screen.getByTestId('ic-money-converted')).getAllByRole('cell').map(c => c.textContent)
    expect([cells[2], cells[4]]).toEqual(['1,235 EUR', '99.46 EUR'])
  })

  it("names the default escalation while a template's is untouched, and the case's own after an edit", async () => {
    const assumed = (current: boolean) => ({ finance: null, digest: '', status: 'ok',
      assumed: { escalation: { value: {}, source: 'ECB', current } } })
    api.getFinance.mockResolvedValue(assumed(true))
    await renderCampus(block())
    await waitFor(() => expect(screen.getByTestId('ic-money-lead').textContent).toMatch(/^At the default/))
    cleanup()
    api.getFinance.mockResolvedValue(assumed(false))
    await renderCampus(block())
    await waitFor(() => expect(api.getFinance).toHaveBeenCalledTimes(2))
    expect(screen.getByTestId('ic-money-lead').textContent).toMatch(/^At its/)
  })

  it('only unconverted costs: the title and the reasons, no lead and no table', async () => {
    await renderCampus(block({ title: 'Costs used as recorded', lead: null, lead_default_rate: null, converted: [], kept: [kept(1)] }))
    expect(screen.getByTestId('ic-money-conversion').textContent)
      .toBe('Costs used as recordedG1, investment: no money year is recorded')
  })

  it('folds each list after five', async () => {
    await renderCampus(block({ converted: [1, 2, 3, 4, 5, 6].map(i => row(i)), kept: [1, 2, 3, 4, 5].map(kept) }))
    const table = screen.getByTestId('ic-money-converted')
    expect(within(table).getAllByRole('row')).toHaveLength(6)
    expect(within(screen.getByTestId('ic-money-kept')).getAllByRole('listitem')).toHaveLength(5)
    const more = screen.getAllByRole('button', { name: /Show all/ })
    expect(more.map(b => b.textContent)).toEqual(['(1 more) Show all'])
    fireEvent.click(more[0])
    expect(within(table).getAllByRole('row')).toHaveLength(7)
    expect(screen.queryByRole('button', { name: /Show all/ })).toBeNull()
  })

  it('a cost in another currency is warned about under the headline figures', async () => {
    const said = '“Genset 1” has its cost in GBP, but this case is in EUR.'
    await renderCampus(block({ warning: said, kept: [kept(1)] }))
    const warning = screen.getByTestId('ic-currency-warning')
    expect(warning.textContent).toBe(said)
    expect(warning.className).toContain('text-warn')
    const follows = (a: string, b: string) =>
      screen.getByTestId(a).compareDocumentPosition(screen.getByTestId(b)) & Node.DOCUMENT_POSITION_FOLLOWING
    expect(follows('ic-headlines', 'ic-currency-warning')).toBeTruthy()
    expect(follows('ic-currency-warning', 'ic-counterfactual')).toBeTruthy()
  })

  it('an older report, without the block, shows nothing', async () => {
    await renderCampus({})
    expect(screen.queryByTestId('ic-money-conversion')).toBeNull()
  })
})

describe('InvestmentCaseView: campus electrical equipment (campus-IC 02/05)', () => {
  beforeEach(() => useUIStore.setState({ uiMode: 'expert' }))

  it('lists each campus asset with its overnight cost and build year; none, no block', async () => {
    const { container } = await renderCampus({
      extra_assets: [campusAsset('campus:TR_132_33_40#1'),
                     campusAsset('campus:CB_33_AL95#1', { kind: 'cable', basis: 'per_km', quantity: 2.5,
                                                          overnight_cost: 550000, build_year: 2031,
                                                          provenance: 'literature', illustrative: false })],
      campus_study: { study_method: 'least_cost', unresolved: [] } })
    const tr = screen.getByTestId('ic-campus-asset-campus:TR_132_33_40#1')
    expect(tr.textContent).toMatch(/1,800,000/)
    expect(tr.textContent).toMatch(/2030/)
    const cb = screen.getByTestId('ic-campus-asset-campus:CB_33_AL95#1')
    expect(cb.textContent).toMatch(/550,000/)
    expect(cb.textContent).toMatch(/2\.5 km/)
    expect(cb.textContent).toMatch(/2031/)
    expect(screen.getByTestId('ic-campus-assets').textContent).toContain(MONEY)
    // The report's own costs, no second total.
    expect(screen.getByTestId('ic-campus').textContent).not.toMatch(/total/i)
    expectAllButtonsNamed(container)
    cleanup()
    await renderCampus({})
    expect(screen.queryByTestId('ic-campus')).toBeNull()
  })

  it.each([['milp', "From the grid study's joint optimisation result."],
           ['least_cost', "From the grid study's least cost result."]])(
    'states the campus result the case took (%s)', async (method, words) => {
      await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_40#1')],
                           campus_study: { study_method: method, unresolved: [] } })
      const line = screen.getByTestId('ic-campus-method').textContent ?? ''
      expect(line).toContain(words)
      expect(line).not.toMatch(/MILP/)
    })

  it.each([
    [3, '3 campus items have no cost and are not in this case. The grid study’s investment table gives the reasons.'],
    [1, '1 campus item has no cost and is not in this case. The grid study’s investment table gives the reason.'],
    [undefined, 'The grid study did not record which campus items have no cost. Run it again to see them.'],
  ])('says how many campus items the case leaves out (%s)', async (count, words) => {
    await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_40#1')],
                         campus_study: { study_method: 'least_cost', unresolved: [], not_costed: count } })
    expect(screen.getByTestId('ic-campus-not-costed').textContent).toBe(words)
  })

  it.each([
    [2, /The joint optimisation’s investment table gives the reasons\.$/],
    [null, /^The joint optimisation did not record which campus items have no cost\. Run it again to see them\.$/],
  ])('names the joint optimisation when the case took its result (%s)', async (count, words) => {
    await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_40#1')],
                         campus_study: { study_method: 'milp', unresolved: [], not_costed: count } })
    expect(screen.getByTestId('ic-campus-not-costed').textContent).toMatch(words)
  })

  it('says it when the study bought nothing, and says nothing when no item is left out', async () => {
    await renderCampus({ campus_study: { study_method: null, unresolved: [], not_costed: 3 } })
    expect(screen.getByTestId('ic-campus-not-costed')).toBeTruthy()
    cleanup()
    await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_40#1')],
                         campus_study: { study_method: 'least_cost', unresolved: [], not_costed: 0 } })
    expect(screen.queryByTestId('ic-campus-not-costed')).toBeNull()
  })

  it.each([[undefined, [], true, false], [true, [], true, false], [false, [], false, false],
           [false, [{ need: 'reactive', reason: 'none' }], false, true]])(
    'marks the equipment cost (preliminary %s, unmet %j)', async (preliminary, unresolved, isPreliminary, isIncomplete) => {
      await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_40#1')],
                           campus_study: { study_method: 'least_cost', preliminary, unresolved } })
      const head = screen.getByRole('heading', { name: /^Campus electrical equipment/ }).textContent ?? ''
      expect([/preliminary/.test(head), /incomplete/.test(head)]).toEqual([isPreliminary, isIncomplete])
      expect(screen.getByTestId('ic-campus-method').textContent).not.toMatch(/The cost of/)   // the list says it once
    })

  it('tags assumed costs and says they are generic defaults', async () => {
    await renderCampus({
      extra_assets: [campusAsset('campus:TR_132_33_40#1'),
                     campusAsset('campus:CB_33_AL95#1', { provenance: 'literature', illustrative: false })],
      campus_study: { study_method: 'least_cost', unresolved: [] } })
    expect(screen.getByTestId('ic-campus-asset-campus:TR_132_33_40#1').textContent).toMatch(/assumed/)
    expect(screen.getByTestId('ic-campus-asset-campus:CB_33_AL95#1').textContent).not.toMatch(/assumed/)
    expect(screen.getByTestId('ic-campus-illustrative').textContent)
      .toMatch(/^Generic default \(illustrative\): 1 of 2 campus costs are assumed/)
  })

  it('says when a campus asset\'s life ends unreplaced or a renewal falls after the horizon (campus-IC 04)',
     async () => {
    await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_63#1')],
                         campus_study: { study_method: 'least_cost', unresolved: [] } },
                       ['campus_life_ends_unreplaced:campus:TR_132_33_63#1:2042:fixed',
                        'campus_life_ends_unreplaced:campus:CB_33_AL240#1:2055:part_lifetimes',
                        'campus_renewal_after_horizon:campus:TR_132_33_63#1:2055'])
    const lines = screen.getAllByTestId('ic-campus-life').map(e => e.textContent)
    expect(lines).toEqual([
      'The grid study plans no replacement for TR 132 33 63 #1 after its life ends in 2042, '
      + 'inside the case\'s horizon. With Replacements set to the stated replacement entries, the case '
      + 'does not buy it again.',
      'The grid study plans no replacement for CB 33 AL240 #1 after its life ends in 2055, '
      + 'inside the case\'s horizon. With Replacements set to each part at the end of its lifetime, the '
      + 'case buys it again at the end of its lifetime.',
      'The grid study renews TR 132 33 63 #1 in 2055, after the case\'s horizon: the case leaves '
      + 'that purchase out.',
    ])
    cleanup()
    await renderCampus({ extra_assets: [campusAsset('campus:TR_132_33_63#1')],
                         campus_study: { study_method: 'least_cost', unresolved: [] } })
    expect(screen.queryByTestId('ic-campus-life')).toBeNull()
  })

  it("a stale report naming the grid checks' equipment says so in the report's one stale line", async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'done',
      report: { present: true, stale: true, verdict: { state: 'stale', broken: [] }, changed: ['extra_assets'] } })
    api.getReport.mockResolvedValue(campusReport({
      extra_assets: [campusAsset('campus:TR_132_33_40#1')],
      campus_study: { study_method: 'least_cost', unresolved: [] } }))
    renderView()
    expect((await screen.findByTestId('ic-stale')).textContent).toMatch(/Out of date: the grid checks' equipment changed/)
    // No freshness line of the block's own.
    expect(within(screen.getByTestId('ic-campus')).queryByText(/stale|changed|since/i)).toBeNull()
  })

  it('says that the purchases of a campus with switches are not in the case', async () => {
    await renderCampus({ campus_study: null }, ['campus_study_purchases_not_calculated'])
    const line = screen.getByTestId('ic-campus-refusal')
    expect(line.textContent).toContain('The grid study does not calculate purchases for a campus with switches yet, so the case does not include their cost.')
    expect(within(line).queryAllByRole('button')).toHaveLength(0)
  })

  it('a stale grid study points to running it again in Grid study', async () => {
    // A summary in the report is not read by the line (GK condition 5).
    await renderCampus({ campus_study: { study_method: 'milp', unresolved: [] } }, ['campus_study_stale'])
    const line = screen.getByTestId('ic-campus-refusal')
    expect(line.textContent).toMatch(/no longer matches the campus file, the network, the asset library or the grid code/)
    expect(screen.queryByTestId('ic-campus')).toBeNull()
    fireEvent.click(within(line).getByRole('button', { name: 'Run the grid study again in Grid study ›' }))
    expect(openPanel).toHaveBeenCalledWith('scenarios', 'campusStudy')
  })

  it('a money mismatch says so and points to Grid connection and Commercial & finance', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'refused', error_code: 'campus_assets_money_year_mismatch',
                                              error: 'the campus asset library is in USD' })
    renderView()
    const line = await screen.findByTestId('ic-campus-refusal')
    // The reason is the refusal's own line; this one says where to fix it.
    expect(screen.getByTestId('ic-error').textContent).toMatch(/in USD/)
    expect(line.textContent).not.toMatch(/in USD/)
    // Two places, each named for what it fixes (UX: not one path).
    expect(line.textContent).toBe("Fix the money: the asset library's costs in Grid connection › "
                                  + "or the case's currency in Commercial & finance ›")
    fireEvent.click(within(line).getByRole('button', { name: 'Grid connection ›' }))
    expect(openPanel).toHaveBeenLastCalledWith('connection', 'campusElectrical')
    fireEvent.click(within(line).getByRole('button', { name: 'Commercial & finance ›' }))
    expect(openPanel).toHaveBeenLastCalledWith('commercial', 'economics')
    expect(useUIStore.getState().uiMode).toBe('expert')
  })

  it('another refusal shows no campus line', async () => {
    api.getInvestmentCase.mockResolvedValue({ status: 'refused', error_code: 'campus_assets_invalid',
                                              error: 'asset 0 is not a valid extra owner asset' })
    renderView()
    await screen.findByTestId('ic-error')
    expect(screen.queryByTestId('ic-campus-refusal')).toBeNull()
  })

  it('unmet needs say the design misses the grid-code profile and point to Electrical design', async () => {
    const needs = [{ need: 'reactive', reason: 'campus_voltage: 0.88 pu at MV' },
                   { need: 'short_circuit', reason: 'no further candidate' }]
    await renderCampus({ extra_assets: [], campus_study: { study_method: 'milp', unresolved: needs } },
                       ['campus_needs_unresolved'])
    const note = screen.getByTestId('ic-campus-unresolved')
    expect(note.textContent).toMatch(
      /^The grid study found no equipment for 2 needs, so by this screening the design does not meet the grid-code profile:/)
    expect(note.textContent).toContain('reactive: campus_voltage: 0.88 pu at MV')
    fireEvent.click(within(note).getByRole('button', { name: 'See Electrical design ›' }))
    expect(openPanel).toHaveBeenCalledWith('results', 'results')
    expect(useUIStore.getState().resultsTabRequest).toBe('electrical_design')
  })

  it.each([
    [['reactive limit, not judged'], /^The grid study could not judge 1 need, so by this screening it is not shown that the design meets the grid-code profile:/],
    [['reactive limit, not judged', 'reactive'], /^The grid study could not meet or judge 2 needs, so by this screening the design does not meet the grid-code profile:/],
    [['transformer T1'], /^The grid study could not judge 1 need, so by this screening it is not shown that the design meets the grid-code profile:/, 'Not judged: two links may be one connection.'],
    [['transformer T1', 'reactive limit, not judged'], /^The grid study could not judge 2 needs, so by this screening it is not shown that/, 'Not judged: two links may be one connection.'],
    [['reactive'], /^The grid study found no equipment for 1 need, so by this screening the design does not meet the grid-code profile:/],
  ])('does not call a limit that was not judged a miss: %j', async (names, text, reason = 'why') => {
    await renderCampus({ extra_assets: [], campus_study: { study_method: 'least_cost',
                                                          unresolved: names.map(need => ({ need, reason })) } })
    expect(screen.getByTestId('ic-campus-unresolved').textContent).toMatch(text)
  })

  it('an hour without a load flow solution is said beside the unmet needs, not as one of them', async () => {
    const lost = { need: 'load flow', reason: 'the re-solve did not converge at (period, hour) [(2030, 1)]' }
    const says = /^The load flow found no solution in at least one studied hour, so the grid study does not confirm this equipment or its cost\. See the hours in the grid study results\./
    await renderCampus({ campus_study: { study_method: 'least_cost', unresolved: [lost] } }, ['campus_needs_unresolved'])
    const note = screen.getByTestId('ic-campus-load-flow')
    expect(note.textContent).toMatch(says)
    expect(within(note).getByRole('button', { name: 'See Electrical design ›' })).toBeTruthy()
    expect(screen.queryByTestId('ic-campus-unresolved')).toBeNull()
    cleanup()
    await renderCampus({ campus_study: { study_method: 'least_cost',
                                         unresolved: [lost, { need: 'reactive', reason: 'why' }] } }, ['campus_needs_unresolved'])
    expect(screen.getByTestId('ic-campus-load-flow').textContent).toMatch(says)
    expect(screen.getByTestId('ic-campus-unresolved').textContent).toMatch(/no equipment for 1 need,/)
  })

  it('in Guided, unmet needs point to Grid study and Guided stays Guided', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    await renderCampus({ extra_assets: [], campus_study: { study_method: 'least_cost',
                                                          unresolved: [{ need: 'reactive', reason: 'why' }] } })
    const note = screen.getByTestId('ic-campus-unresolved')
    expect(note.textContent).toMatch(/no equipment for 1 need,/)
    fireEvent.click(within(note).getByRole('button', { name: 'Grid study ›' }))
    expect(openPanel).toHaveBeenCalledWith('scenarios', 'campusStudy')
    expect(useUIStore.getState().uiMode).toBe('guided')
  })
})
