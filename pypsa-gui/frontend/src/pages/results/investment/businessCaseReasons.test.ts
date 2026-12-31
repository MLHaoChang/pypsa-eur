// Walkthrough 2026-11-17, issue 03 and 05: a KPI that is not established names the
// cause the engine holds (the served row reasons of the row it is computed from), in
// words; a refused run names the line and the column, never `lines[n].column`.
import { describe, expect, it } from 'vitest'
import type { BusinessCasePnl } from '../../../api/businessCase'
import { REFUSAL_WORDS } from './businessCaseModel'
import END_VALUE_REASONS from './endValueReasons.json'
import { firstFix, kpiText, REFUSAL_ACTION, refusedRunText, servedReasonText } from './businessCaseReport'

const item = (section: string | null, code: string) => ({ section, code })
const pnl = (row_reason: BusinessCasePnl['row_reason']): BusinessCasePnl =>
  ({ years: [2030], streams: {}, rows: {}, row_reason } as unknown as BusinessCasePnl)

// A code string anywhere after the "Not established:" lead-in.
const CODE = /_not_established|_missing|[a-z]_[a-z]|:/

const DC = pnl({
  project_post_tax: ['genset_1', 'genset_2', 'genset_new', 'rooftop_pv']
    .map(a => item('operating', `degradation_missing:${a}`)),
  ebitda: [item('operating', 'degradation_missing:genset_1')],
})
const IPP = pnl({
  project_post_tax: [item('terminal', 'terminal_value_missing'),
    item('terminal', 'terminal_part_unknown:Plant capex:investment')],
})
const TAX = pnl({
  project_post_tax: [item('tax', 'capex_not_established'), item('tax', 'input_missing:tax_losses'),
    item('tax', 'tax_pack_missing')],
})
const NE = { value: null, status: 'not_established', reason: 'operating_not_established' } as const

describe('what the end value lacks (END-VALUE-1)', () => {
  it.each([
    ['terminal_needs_inflation', 'Set an inflation rate for the investment case'],
    ['terminal_rate_unusable', 'Set an inflation below the discount rates'],
    ['terminal_needs_lp_rate', 'Set the discount rate of the optimisation'],
    ['escalation_missing:capex', 'Set an escalation rate for capex'],
  ])('%s: one sentence with its field, and the right thing to set', (code, action) => {
    const p = pnl({ project_post_tax: [item('terminal', 'terminal_value_missing'), item('terminal', code), item('capex', code)] })
    expect(kpiText(NE, 'amount', p, 'project_npv')).toBe(`Not established: ${END_VALUE_REASONS[code as keyof typeof END_VALUE_REASONS]}`)
    expect(firstFix({ project_npv: { ...NE } as never }, p)).toEqual({ action, place: 'finance' })
  })

  it('a reason of the capital cost alone keeps its own words', () => {
    expect(kpiText(NE, 'amount', pnl({ project_post_tax: [item('capex', 'escalation_missing:capex')] }), 'project_npv'))
      .toBe('Not established: needs an escalation rate for capex')
  })

  it('parts without a lifetime are named before the general terminal value', () => {
    expect(kpiText(NE, 'amount', pnl({ project_post_tax: [item('terminal', 'terminal_value_missing'),
      item('terminal', 'terminal_needs_part_lifetimes:bess_a')] }), 'project_npv')).toMatch(/needs part lifetimes/)
  })
})

describe('a not-established KPI names the first blocker (walk 03)', () => {
  it('reads one blocker from the served reasons of the row it is computed from', () => {
    expect(kpiText(NE, 'amount', DC, 'project_npv')).toBe('Not established: needs a '
      + 'degradation rate for Genset 1, Genset 2, Genset new and Rooftop PV')
    expect(kpiText(NE, 'pct', DC, 'ebitda_margin_gross'))
      .toBe('Not established: needs a degradation rate for Genset 1')
    expect(kpiText(NE, 'amount', IPP, 'project_npv'))
      .toBe('Not established: needs a terminal-value method that can price Plant capex (its investment part)')
    expect(kpiText(NE, 'amount', pnl({ project_post_tax: [item('terminal', 'terminal_value_missing')] }), 'project_npv'))
      .toBe('Not established: needs a terminal value')
    // A section that only waits on another yields to a cause.
    expect(kpiText(NE, 'amount', TAX, 'project_npv')).toBe('Not established: needs tax losses')
    for (const p of [DC, IPP, TAX]) {
      const t = kpiText(NE, 'amount', p, 'project_npv').replace(/^Not established: /, '')
      expect(t).not.toMatch(CODE)
    }
  })

  it('keeps a KPI-specific reason and the old words without served reasons', () => {
    const wacc = { value: null, status: 'not_established', reason: 'wacc_nominal_missing' } as const
    expect(kpiText(wacc, 'amount', DC, 'project_npv')).toBe('Not established: the WACC is not set')
    expect(kpiText(NE, 'amount', pnl(undefined), 'project_npv'))
      .toBe('Not established: the operating section is not established')
    expect(kpiText(NE, 'amount')).toBe('Not established: the operating section is not established')
  })

  it('merges one family over several assets, in display names', () => {
    expect(servedReasonText(DC.row_reason!.project_post_tax))
      .toBe('Not established: the operating section needs a degradation rate for Genset 1, '
        + 'Genset 2, Genset new and Rooftop PV.')
    expect(servedReasonText(IPP.row_reason!.project_post_tax)).toBe('Not established: the terminal '
      + 'value section needs a terminal value and a terminal-value method that can price Plant capex (its investment part).')
  })

  it('names the asset and the rule a write-off lacks', () => {
    const why = 'the tax pack does not hold the declining-balance rule for property bought before 2020-01-01'
    expect(servedReasonText([item('tax', `tax_input_missing:depreciation_class:genset_1: ${why}`)]))
      .toBe(`Not established: the tax section needs a depreciation class for “Genset 1” (${why}).`)
    expect(servedReasonText([item('tax', 'tax_input_missing:depreciation_class:genset_1')]))
      .toBe('Not established: the tax section needs a depreciation class for “Genset 1”.')
    const cable = 'tax_input_missing:depreciation_class:campus:CB_33_AL240#1'
    const voltage = 'its voltage is not known: enter it in the asset library, or set the class'
    expect(servedReasonText([item('tax', `${cable}: ${voltage}`)]))
      .toBe(`Not established: the tax section needs a depreciation class for “CB 33 AL240 #1” (${voltage}).`)
    expect(servedReasonText([item('tax', cable)]))
      .toBe('Not established: the tax section needs a depreciation class for “CB 33 AL240 #1”.')
  })

  it('says what to do first and where', () => {
    const kpis = { project_npv: NE, ebitda_margin_gross: { ...NE } }
    expect(firstFix(kpis, DC)).toEqual({
      action: 'Set a degradation rate for Genset 1, Genset 2, Genset new and Rooftop PV', place: 'finance' })
    expect(firstFix(kpis, TAX)?.action).toBe('Set tax losses')
    expect(firstFix(kpis, pnl({ project_post_tax: [item('operating', 'line_not_established:GoO')] })))
      .toEqual({ action: 'Fix the line “GoO”', place: 'lines' })
    expect(firstFix({ project_npv: { value: 1, status: 'ok', reason: null } }, DC)).toBeNull()
    // A contract by its own name, never the key of its line (E5-08).
    expect(firstFix(kpis, pnl({ project_post_tax: [item('operating', 'year_not_priced:contract:c1:ppa_energy:2032')] }))?.action)
      .toBe('Set the 2032 amount of contract “c1”')
    // A linked output read from another solve says what to do, never `not own solve`.
    expect(firstFix(kpis, pnl({ project_post_tax: [item('operating',
      'linked_output_not_evaluated:capacity.StorageUnit.bess:not_own_solve')] }))?.action)
      .toBe('Fix its linked output, which is not from a current solve of this project (solve the model again)')
    // A GPUs-added line without a usable kW per GPU names the fix in the editor's words, never the code.
    for (const [code, state] of [['kw_per_gpu_missing', 'not read without kW per GPU'],
      ['kw_per_gpu_zero', 'not read with kW per GPU at 0'], ['kw_per_gpu_negative', 'not read with a negative kW per GPU'],
      ['kw_per_gpu_not_finite', 'not read with kW per GPU out of range']]) {
      expect(firstFix(kpis, pnl({ project_post_tax: [item('operating',
        `linked_output_not_evaluated:gpus_added:${code}`)] }))?.action)
        .toBe(`Fix its linked output, which is ${state} (enter a kW per GPU above 0)`)
    }
  })
})

describe('a refused run names the line and what to do (walk 05)', () => {
  const names = ['Capacity payment (BESS, firm capacity)', 'Guarantees of origin', 'Insurance']
  it('words the served refusal', () => {
    expect(refusedRunText('business_case_refused:indexation_missing: lines[1].indexation', names))
      .toBe('Guarantees of origin: set an indexation rate')
    expect(refusedRunText('business_case_refused:quantity_missing: lines[2].quantity', names))
      .toBe('Insurance: give a quantity, or fill every year')
    // A line past the saved list reads its number, never `lines[n]`.
    expect(refusedRunText('business_case_refused:quantity_missing: lines[7].quantity', names))
      .toBe('Line 8: give a quantity, or fill every year')
    // A kind with no action reads its cell words; text that is not a refusal is kept.
    expect(refusedRunText('business_case_refused:a_new_kind: lines[0].price', names))
      .toBe('Capacity payment (BESS, firm capacity): Price: refused')
    expect(refusedRunText('the run could not start', names)).toBe('the run could not start')
    // BC 15: a typed line under a lease-up names the line and the fix; the stream refusal names the row.
    expect(refusedRunText('business_case_refused:volume_factor_typed_line: lines[2].volume_class', names))
      .toBe('Insurance: Volume class: choose Fixed or Follows volume, or set the volume factor to 100 % in every year of this line.')
    expect(refusedRunText('business_case_refused:volume_factor_unclassified: energy_export', names))
      .toMatch(/^Volume factor \(lease-up\), %: The energy-model row “energy export” does not follow served volume/)
  })
  it('has an action only for kinds the cells know, each one sentence with no code', () => {
    for (const [k, a] of Object.entries(REFUSAL_ACTION)) {
      expect(k in REFUSAL_WORDS, k).toBe(true)
      expect(a, k).not.toMatch(/_|:/)
    }
  })
})
