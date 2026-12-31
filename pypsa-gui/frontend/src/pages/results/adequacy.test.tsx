import { afterEach, describe, expect, it } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { AdequacyChips, basisSuffix, CoptChips, ensTargetWarning, ramChipText, ramChipTitle, ScopeStatements, worstPeriod, yearlyAverage, type AdequacyReportPayload, type CoptPayload, type ScopeStatement } from './adequacy'
import { useUIStore } from '../../store/uiStore'
import { displayName } from '../../utils/displayName'

afterEach(() => cleanup())

describe('ensTargetWarning — the 99% trap', () => {
  it('is silent for unset / zero / realistic targets', () => {
    expect(ensTargetWarning(null)).toBeNull()
    expect(ensTargetWarning(undefined)).toBeNull()
    expect(ensTargetWarning(0)).toBeNull()
    expect(ensTargetWarning(1)).toBeNull()
    expect(ensTargetWarning(100)).toBeNull()
  })
  it('trips above 100‱ and states the percentage', () => {
    const w = ensTargetWarning(150)
    expect(w).toMatch(/1\.5% of demand/)
    expect(ensTargetWarning(9900)).toMatch(/99%/)
  })
})

function report(overrides: Partial<AdequacyReportPayload['target']> = {},
                extra: Partial<AdequacyReportPayload> = {}): AdequacyReportPayload {
  return {
    engine: 'lp_proxy', fidelity: 'deterministic_scenario',
    target: {
      basis: 'energy',
      system: { cap_mwh: 120, achieved_ens_mwh: 119.9, achieved_shed_hours: 6 },
      zones: [], binding: 'system_cap', zone_field_populated: true,
      ...overrides,
    },
    metrics: { ens_mwh: 119.9, shed_hours: 6 },
    energy: { involuntary_mwh: 119.9, demand_response_mwh: 0 },
    ...extra,
  }
}

describe('AdequacyChips — the binding badge', () => {
  it('renders nothing without a report (endpoint 204)', () => {
    const { container } = render(<AdequacyChips report={null} />)
    expect(container.innerHTML).toBe('')
  })
  it('names the system cap as the standard', () => {
    render(<AdequacyChips report={report()} />)
    expect(screen.getByText(/standard: ENS cap/)).toBeTruthy()
    expect(screen.getByText(/ENS 119\.9 \/ cap 120\.0 MWh/)).toBeTruthy()
    expect(screen.getByText(/shed-hours 6\.0 h/)).toBeTruthy()
  })
  it('names VoLL when the cap did not bind', () => {
    render(<AdequacyChips report={report({ binding: 'voll' })} />)
    expect(screen.getByText(/standard: VoLL/)).toBeTruthy()
  })
  it('names the binding zone', () => {
    render(<AdequacyChips report={report({
      binding: 'zone_cap',
      zones: [{ zone: 'AA', cap_mwh: 10, achieved_ens_mwh: 10, binding: true },
              { zone: 'BB', cap_mwh: 10, achieved_ens_mwh: 2, binding: false }],
    })} />)
    expect(screen.getByText(/standard: zone ceiling AA/)).toBeTruthy()
  })
  it('shows DSR as not-unserved and flags unpopulated zones', () => {
    render(<AdequacyChips report={report(
      { zones: [{ zone: '', cap_mwh: 5, achieved_ens_mwh: 1, binding: false }],
        zone_field_populated: false },
      { energy: { involuntary_mwh: 10, demand_response_mwh: 240 } },
    )} />)
    expect(screen.getByText(/DSR 240\.0 MWh \(not unserved\)/)).toBeTruthy()
    expect(screen.getByText(/zones unpopulated/)).toBeTruthy()
  })
})


function coptPayload(extra: Partial<CoptPayload> = {}): CoptPayload {
  return {
    engine: 'copt', fidelity: 'analytic_convolution',
    metrics: { lole_hours: 1.68, eue_mwh: 33.6, lolp_max: 0.28, time_basis: 'hours_per_year' },
    per_mode: [], fleet: { units: 2, must_take: 1, delta_mw: 1 },
    voll_eur_per_mwh: 0,
    ...extra,
  }
}

describe('CoptChips — the screening row', () => {
  it('renders nothing without a payload (endpoint 204)', () => {
    const { container } = render(<CoptChips copt={null} proxyEnsMwh={null} />)
    expect(container.innerHTML).toBe('')
  })
  it('shows the screening metrics with the fidelity label', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={null} />)
    expect(screen.getByText(/COPT screening/)).toBeTruthy()
    expect(screen.getByText(/LOLE 1\.68 h/)).toBeTruthy()
    expect(screen.getByText(/EUE 33\.6 MWh/)).toBeTruthy()
  })
  it('says what the figure counts, beside it', () => {
    const statements: ScopeStatement[] = [
      { id: 'feeder_not_counted', text: 'The outages of “t1” are not counted here.', names: ['t1'] },
      { id: 'link_unmarked', text: '“tie” looks like the grid connection.', names: ['tie'] },
      { id: 'link_more', text: 'And 1 more link.', names: [] },
      { id: 'link_counted', text: 'The grid counts only through “grid_import”, up to 12 MW.', names: ['grid_import'] },
      { id: 'link_more', text: 'And 2 more links.', names: [] },
      { id: 'storage', text: 'Batteries and other storage are not counted.', names: [] },
      { id: 'ranking', text: 'The failure modes are ranked.', names: [] },
    ]
    useUIStore.setState({ uiMode: 'expert' })
    render(<CoptChips copt={coptPayload({ scope: { mode: 'hub_side', statements } })} proxyEnsMwh={null} />)
    const line = screen.getByTestId('copt-scope')
    // The warnings stand in a paragraph of their own above the explanation.
    const paragraphs = (el: HTMLElement) => [...el.querySelectorAll('p')].map(p =>
      [p.className, ([...(p.children.length ? p.children : [p])]).map(x => x.textContent).join(' ')])
    const said = (list: ScopeStatement[]) => list.map(s => s.text).join(' ')
    expect(paragraphs(line)).toEqual([
      ['text-warn', said(statements.slice(0, 3))], ['text-muted', said(statements.slice(3, 6))]])
    expect(screen.getByText('screening, no storage').title).toContain('no line or link limits inside the site.')
    // The failure modes' own tab says how they are ranked too.
    render(<ScopeStatements lines={statements} testId="fmea-scope" ranking />)
    expect(paragraphs(screen.getByTestId('fmea-scope'))).toEqual([
      ['text-warn', said(statements.slice(0, 3))],
      ['text-muted', said(statements.slice(3))]])
    render(<ScopeStatements lines={statements.slice(0, 1)} testId="only-warning" />)
    expect(paragraphs(screen.getByTestId('only-warning'))).toEqual([['text-warn', statements[0].text]])
    render(<ScopeStatements lines={statements.slice(5, 6)} testId="no-warning" />)
    expect(paragraphs(screen.getByTestId('no-warning'))).toEqual([['text-muted', statements[5].text]])
    act(() => useUIStore.setState({ uiMode: 'guided' }))
    expect(screen.getByTestId('copt-scope').textContent).toContain(`only through “${displayName('grid_import')}”, up to`)
    expect(displayName('grid_import')).not.toBe('grid_import')
  })
  it('reads a plan over several years per year, with its total', () => {
    render(<CoptChips copt={coptPayload({ metrics: { ...coptPayload().metrics, lole_hours: 7346.28,
      eue_mwh: 10358.7, time_basis: 'hours_per_horizon', horizon_years: 5.000000000000002 } })} proxyEnsMwh={null} />)
    expect(screen.getByText('LOLE 1,469.3 h/yr on average (7,346.3 h over 5 years)')).toBeTruthy()
    expect(screen.getByText('EUE 2,071.7 MWh/yr on average (10,358.7 MWh over 5 years)')).toBeTruthy()
    // One year or less keeps its form; a small figure keeps its digits.
    expect(yearlyAverage(5, 'h', { time_basis: 'hours_per_horizon', horizon_years: 1.0000000001 })).toBeNull()
    expect(yearlyAverage(5, 'h', { time_basis: 'hours_per_year', horizon_years: 1 })).toBeNull()
    expect(yearlyAverage(5, 'h', { time_basis: 'hours_per_horizon' })).toBeNull()
    expect(yearlyAverage(0.0264, 'h', { time_basis: 'hours_per_horizon', horizon_years: 2 }, '< '))
      .toBe('< 0.0132 h/yr on average (< 0.0264 h over 2 years)')
  })
  it('names the worst period of a staged plan, which the average can hide', () => {
    const metrics = (by_period: Record<string, { lole_hours: number; eue_mwh: number; years?: number }>) =>
      ({ ...coptPayload().metrics, lole_hours: 43.8, time_basis: 'hours_per_horizon', horizon_years: 15, by_period })
    const stage = (lole_hours: number, years?: number) => ({ lole_hours, eue_mwh: 1, years })
    const staged = metrics({ 2030: stage(0, 5), 2035: stage(43.8, 10) })
    render(<CoptChips copt={coptPayload({ metrics: staged })} proxyEnsMwh={null} />)
    expect(screen.getByText('LOLE 2.92 h/yr on average (43.8 h over 15 years)')).toBeTruthy()
    expect(screen.getByTestId('copt-worst-period').textContent).toBe('Worst period 2035: 4.38 h/yr')
    // By hours per year, not by the period's total.
    expect(worstPeriod(metrics({ 2030: stage(20, 2), 2035: stage(43.8, 10) }))).toBe('2030: 10 h/yr')
    expect(worstPeriod(metrics({ ALL: stage(43.8, 15) }))).toBeNull()
    expect(worstPeriod(metrics({ 2030: stage(0, 5), 2035: stage(0, 10) }))).toBeNull()
    expect(worstPeriod(metrics({ 2030: stage(1), 2035: stage(43.8) }))).toBeNull()
    expect(worstPeriod(metrics({ 2030: stage(14.6, 5), 2035: stage(29.2, 10) }))).toBeNull()
  })
  it('says nothing about the site on a payload from before', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-scope')).toBeNull()
  })
  it('flags divergence when the screening EUE dwarfs the LP proxy', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={2.0} />)
    expect(screen.getByText(/storage\/network carry the adequacy/)).toBeTruthy()
  })
  it('stays quiet when the two roughly agree', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={30.0} />)
    expect(screen.queryByText(/storage\/network carry the adequacy/)).toBeNull()
  })
  // Phase 12c-pre: a unit that carries both a series and outage data is now
  // MODELLED on its series; the chip says how many, with the payload's sentence as its tooltip.
  it('names the profiled units when the payload says so', () => {
    render(<CoptChips copt={coptPayload({
      fleet: { units: 12, must_take: 1, delta_mw: 1,
               profile_units: ['h1', 'h2', 'h3'] },
      fidelity_note: '3 unit(s) carry both an availability series and outage data (h1, h2, h3): '
        + 'outages are sampled on the series and the COPT mixes them exactly per hour over their '
        + 'outage states.',
    })} proxyEnsMwh={null} />)
    const chip = screen.getByTestId('copt-fidelity-note')
    expect(chip.textContent).toBe('3 on a profile')
    expect(chip.getAttribute('title')).toMatch(/mixes them exactly per hour/)
  })
  it('shows the range of a fleet too large for an exact table as a line, and no profile label', () => {
    const range = 'This fleet has too many different unit sizes for an exact calculation.'
    render(<CoptChips copt={coptPayload({ fidelity_note: range, rough_table_note: range })} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-fidelity-note')).toBeNull()
    expect(screen.getByTestId('copt-rough-table').textContent).toBe(range)
  })
  // Phase 12h disclosures (whole-branch review, M9): the two lists were on
  // the wire and rendered nowhere.
  it('names the folded and includes-outages units when the payload carries them', () => {
    render(<CoptChips copt={coptPayload({
      fleet: { units: 4, must_take: 0, delta_mw: 1,
               folded_units: [{ name: 'nuc', folded_constant: 0.8, source: 'static' },
                              { name: 'chp', folded_constant: 0.5, source: 'static' }],
               deterministic_units: ['nuc'] },
    })} proxyEnsMwh={null} />)
    const chip = screen.getByTestId('copt-fold-note')
    expect(chip.textContent).toBe('2 static CF folded · 1 includes outages')
    expect(chip.getAttribute('title')).toMatch(/nuc × 0\.8, chp × 0\.5/)
    expect(chip.getAttribute('title')).toMatch(/p_max_pu_includes_outages\): nuc/)
  })
  // IEEE 39-bus review, F8: the two ways a unit reaches q = 0 are different
  // facts about the user's data and the chip keeps them apart. Before F8 a
  // typed-zero unit was named on /copt only by a row note, and on /mc by
  // nothing at all.
  it('names the typed-zero units apart from the flagged ones', () => {
    render(<CoptChips copt={coptPayload({
      fleet: { units: 4, must_take: 0, delta_mw: 1,
               folded_units: [{ name: 'nuc', folded_constant: 0.8, source: 'static' }],
               deterministic_units: ['nuc'], rate_zero_units: ['g0', 'g1'] },
    })} proxyEnsMwh={null} />)
    const chip = screen.getByTestId('copt-fold-note')
    expect(chip.textContent).toBe('1 static CF folded · 1 includes outages · 2 rate 0')
    expect(chip.getAttribute('title')).toMatch(/outage rate is 0 as entered: g0, g1/)
  })
  it('shows no fold chip on a pre-phase payload or empty lists', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-fold-note')).toBeNull()
    render(<CoptChips copt={coptPayload({
      fleet: { units: 4, must_take: 0, delta_mw: 1, folded_units: [],
               deterministic_units: [], rate_zero_units: [] },
    })} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-fold-note')).toBeNull()
  })
  // Phase 12d: the engines mask by build year / lifetime; the chip counts
  // what was masked per period and carries the payload's sentence.
  it('names the masked units per period when the payload discloses activity', () => {
    render(<CoptChips copt={coptPayload({
      activity: {
        by_period: { '2030': { inactive: ['new', 'late'], partial: ['wind'] },
                     '2035': { inactive: [], partial: [] } },
        note: 'The engines mask assets by build year, lifetime and the active flag, as the LP and the reserve '
          + 'margin do — 2030: 2 inactive (new, late); 1 below nameplate, a later vintage not '
          + 'yet built (wind).',
      },
    })} proxyEnsMwh={null} />)
    const chip = screen.getByTestId('copt-activity-note')
    expect(chip.textContent).toBe('2 inactive in 2030, 1 partial in 2030')
    expect(chip.getAttribute('title')).toMatch(/build year, lifetime and the active flag/)
  })
  it('shows no activity chip when nothing is masked (null note) or on a pre-phase payload', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-activity-note')).toBeNull()
    render(<CoptChips copt={coptPayload({
      activity: { by_period: { ALL: { inactive: [], partial: [] } }, note: null } })} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-activity-note')).toBeNull()
  })
  it('says nothing about profiles on a payload without the note (pre-phase or none)', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-fidelity-note')).toBeNull()
    render(<CoptChips copt={coptPayload({ fidelity_note: null,
      fleet: { units: 2, must_take: 1, delta_mw: 1, profile_units: [] } })}
      proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-fidelity-note')).toBeNull()
  })
})

// ── Multi-period: the summed headline hides which period bound.
//
// The cap is enforced per investment period. With two periods capped at 1800
// MWh each, one exactly on its limit and the other at zero, the sums render
// "ENS 1800 / cap 3600" — 50% headroom, when the binding period has none.
// The chip names the period so the reader is not misled by the sums beside it.
describe('AdequacyChips per-period disclosure', () => {
  const base = {
    engine: 'lp_proxy', fidelity: 'deterministic_scenario',
    metrics: { ens_mwh: 1800, shed_hours: 24 },
    energy: { involuntary_mwh: 1800, demand_response_mwh: 0 },
  }
  const mk = (by_period: Array<Record<string, unknown>>) => ({
    ...base,
    target: {
      basis: 'energy', binding: 'system_cap', zone_field_populated: true, zones: [],
      system: { cap_mwh: 3600, achieved_ens_mwh: 1800, achieved_shed_hours: 24, by_period },
    },
  }) as never

  it('names the binding period on a multi-period report', () => {
    render(<AdequacyChips report={mk([
      { period: '2030', cap_mwh: 1800, achieved_ens_mwh: 1800, binding: true },
      { period: '2040', cap_mwh: 1800, achieved_ens_mwh: 0, binding: false },
    ])} />)
    expect(screen.getByText(/binding period: 2030/i)).toBeTruthy()
  })

  it('says so plainly when several periods bind', () => {
    render(<AdequacyChips report={mk([
      { period: '2030', cap_mwh: 1800, achieved_ens_mwh: 1800, binding: true },
      { period: '2040', cap_mwh: 1800, achieved_ens_mwh: 1800, binding: true },
    ])} />)
    expect(screen.getByText(/binding periods: 2030, 2040/i)).toBeTruthy()
  })

  it('reports the period count when none binds, rather than staying silent', () => {
    render(<AdequacyChips report={mk([
      { period: '2030', cap_mwh: 1800, achieved_ens_mwh: 10, binding: false },
      { period: '2040', cap_mwh: 1800, achieved_ens_mwh: 0, binding: false },
    ])} />)
    expect(screen.getByText(/2 periods, none binding/i)).toBeTruthy()
  })

  it('adds no period chip on a single-period run', () => {
    render(<AdequacyChips report={mk([
      { period: 'ALL', cap_mwh: 1800, achieved_ens_mwh: 1800, binding: true },
    ])} />)
    expect(screen.queryByText(/binding period/i)).toBeNull()
    expect(screen.queryByText(/periods, none binding/i)).toBeNull()
  })
})

// LOLE is quoted per YEAR by convention and every reliability standard is
// written that way, but the engine sums over whatever horizon the model
// spans. A bare "h" beside a sub-annual figure invites exactly the comparison
// that must not be made: 80.86 h on a 168 h week reads as comfortably inside
// a 3 h/yr standard when the annualised truth is ~1400x outside it.
describe('basisSuffix', () => {
  it('says h/yr only when the horizon really is a year', () => {
    expect(basisSuffix({ time_basis: 'hours_per_year', horizon_years: 1 })).toBe('h/yr')
  })

  it('names the actual horizon instead of implying a year', () => {
    expect(basisSuffix({ time_basis: 'hours_per_horizon', horizon_years: 168 / 8760 }))
      .toBe('h / 168 h horizon')
  })

  it('still refuses to imply a year when the horizon length is unknown', () => {
    expect(basisSuffix({ time_basis: 'hours_per_horizon' })).toBe('h / horizon')
    expect(basisSuffix({ time_basis: 'hours_per_horizon', horizon_years: null }))
      .toBe('h / horizon')
    expect(basisSuffix({})).toBe('h / horizon')
  })
})

describe('CoptChips time basis', () => {
  const copt = (metrics: Record<string, unknown>) => ({
    engine: 'copt', fidelity: 'analytic_convolution',
    fleet: { units: 2, must_take: 0, delta_mw: 1 },
    voll_eur_per_mwh: 3000, per_mode: [],
    metrics: { lolp_max: 0.5, ...metrics },
  }) as never

  it('labels a sub-annual LOLE by its horizon, not as h/yr', () => {
    render(<CoptChips copt={copt({
      lole_hours: 80.86, eue_mwh: 28330.9,
      time_basis: 'hours_per_horizon', horizon_years: 168 / 8760,
    })} proxyEnsMwh={null} />)
    expect(screen.getByText(/80\.9 h \/ 168 h horizon/)).toBeTruthy()
    expect(screen.queryByText(/80\.9 h\/yr/)).toBeNull()
  })

  it('labels a genuinely annualised LOLE as h/yr', () => {
    render(<CoptChips copt={copt({
      lole_hours: 4216.05, eue_mwh: 1477252.7,
      time_basis: 'hours_per_year', horizon_years: 1,
    })} proxyEnsMwh={null} />)
    expect(screen.getByText(/4,216\.1 h\/yr/)).toBeTruthy()
  })
})

describe('CoptChips — P7 RAM provenance', () => {
  it('names library vs asset rate sources and carries ram_note in the title', () => {
    render(<CoptChips copt={coptPayload({
      ram_note: 'Rate library + provenance only — not full RAM/CMMS; planned-outage calendars deferred.',
      fleet: {
        units: 2, must_take: 0, delta_mw: 1,
        units_provenance: [
          { name: 'lib_gas', rate_source: 'carrier_default',
            library_citation: 'NERC GADS (illustrative)' },
          { name: 'typed_gas', rate_source: 'asset' },
        ],
      },
    })} proxyEnsMwh={null} />)
    const chip = screen.getByTestId('copt-ram-note')
    expect(chip.textContent).toBe('1 library · 1 asset')
    expect(chip.getAttribute('title')).toMatch(/lib_gas: from the library \(NERC/)
    expect(chip.getAttribute('title')).toMatch(/NERC/)
    expect(chip.getAttribute('title')).toMatch(/typed_gas: from the asset/)
    expect(chip.getAttribute('title')).toMatch(/not full RAM\/CMMS/)
  })

  it('shows no RAM chip on a pre-P7 payload', () => {
    render(<CoptChips copt={coptPayload()} proxyEnsMwh={null} />)
    expect(screen.queryByTestId('copt-ram-note')).toBeNull()
  })
})

describe('ramChipText / ramChipTitle', () => {
  it('counts storage provenance separately', () => {
    const p = {
      units_provenance: [
        { name: 'g', rate_source: 'carrier_default', library_citation: 'NERC' },
      ],
      storage_provenance: [
        { name: 'bat', rate_source: 'carrier_default', library_citation: 'NERC' },
        { name: 'bat2', rate_source: 'asset' },
      ],
    }
    expect(ramChipText(p)).toBe('1 library · storage 1 library · 1 asset')
    expect(ramChipTitle(p, 'not full RAM/CMMS')).toMatch(/Storage rate provenance/)
    expect(ramChipTitle(p, 'not full RAM/CMMS')).toMatch(/not full RAM\/CMMS/)
  })

  it('says when the repair time beside a library rate is your own', () => {
    const p = { units_provenance: [
      { name: 'g', rate_source: 'carrier_default', library_citation: 'NERC', mttr_source: 'asset' },
      { name: 'h', rate_source: 'carrier_default' },
      { name: 'i', rate_source: 'asset' },
      { name: 'j', rate_source: 'missing' },
      { name: 'k', rate_source: 'assumed_range' },
    ] }
    expect(ramChipTitle(p)).toBe(
      'Outage-rate provenance: g: rate from the library (NERC), repair time from the asset; '
      + 'h: from the library; i: from the asset; j: no outage rate; k: from the assumed range')
  })

  it('is empty without provenance lists', () => {
    expect(ramChipText(null)).toBe('')
    expect(ramChipText({})).toBe('')
    expect(ramChipText({ units_provenance: [], storage_provenance: [] })).toBe('')
  })
})
