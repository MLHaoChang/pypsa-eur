// Adequacy target UI pieces (plan Phase 1 Task 5; design spec §§5.1, 7).
// Kept as a small standalone module so the warning logic and the chips are
// unit-testable without mounting SolverSettings or LostLoadTab.
import { AlertTriangle, Target } from 'lucide-react'
import type { ActivitySummary } from '../../api/simulation'
import LeftOutLine, { type LeftOut } from './LeftOutLine'
import { useUIStore } from '../../store/uiStore'
import { displayName } from '../../utils/displayName'

// Payload of GET /results/adequacy (models/adequacy.py, serialized). Only
// the fields the UI renders — the backend owns the full contract.
export interface AdequacyReportPayload {
  engine: string
  fidelity: string
  target: {
    basis: string
    system: {
      cap_mwh: number
      achieved_ens_mwh: number
      achieved_shed_hours: number
      // The cap is enforced PER investment period, so cap_mwh /
      // achieved_ens_mwh above are SUMS that can read as comfortable while
      // the period that actually bound has no headroom at all. Optional so
      // an older cached report still renders.
      by_period?: Array<{
        period: string; cap_mwh: number; achieved_ens_mwh: number; binding: boolean
      }>
    }
    zones: Array<{ zone: string; cap_mwh: number; achieved_ens_mwh: number; binding: boolean }>
    binding: 'system_cap' | 'zone_cap' | 'voll'
    zone_field_populated: boolean
  }
  metrics: { ens_mwh: number; shed_hours: number }
  energy: { involuntary_mwh: number; demand_response_mwh: number }
}

// The "99 % trap" (spec §5.1): the target is entered in parts per ten
// thousand of electrical demand. Real reliability standards sit 2–3 orders
// of magnitude below a percent-scale number — a user typing "99 %
// availability" as 100 ‱+ is planning NOT to serve that share and gets a
// cheap-looking, badly under-built plan. Returns the warning text, or null
// when the value is unset/plausible.
export function ensTargetWarning(permyriad: number | null | undefined): string | null {
  if (permyriad == null || !isFinite(permyriad) || permyriad <= 0) return null
  if (permyriad <= 100) return null
  const pct = permyriad / 100
  return (
    `${permyriad}‱ = ${pct}% of demand deliberately unserved. Real ` +
    'standards are far tighter (adequate systems run ~0.1–1‱ of energy; ' +
    "GB's standard is 3 loss-of-load hours/yr). A generous target yields " +
    'a cheap-looking, badly under-built plan.'
  )
}

/**
 * ★ What a met reserve margin does and does not certify (Phase 8 §6).
 *
 * Shared by the SETTINGS field (where the number is entered) and by the
 * results panel (where it is read back), deliberately as one string: two
 * copies of a caveat drift, and the one that drifts is always the one the
 * user is looking at. The claim it blocks is the natural reading of a green
 * "margin met" badge — that the plan has been shown to be reliable. It has
 * not. The LP meets this standard by ARITHMETIC over derating factors, most
 * of which are carrier class averages nobody entered; no outage is ever drawn
 * on this path, so it can neither confirm nor refute a loss-of-load target.
 */
export const RESERVE_MARGIN_CAVEAT =
  'A met margin is NOT a met reliability target. It is a proxy standard '
  + 'justified by convention (a fixed percentage over the peak) and by the '
  + 'derating factors it is computed from — not by a sampler: nothing on this '
  + 'path draws an outage, so a met margin can neither confirm nor refute a '
  + 'loss-of-load standard. Run the sequential Monte Carlo on the resulting '
  + 'plan for a number that can.'

const BINDING_LABEL: Record<AdequacyReportPayload['target']['binding'], string> = {
  system_cap: 'ENS cap',
  zone_cap: 'zone ceiling',
  voll: 'VoLL',
}

// Which standard actually shaped the plan (spec §5.5) — without this badge,
// two users with the same stated target get different plans for reasons
// neither can observe.
export function AdequacyChips({ report }: { report: AdequacyReportPayload | null }) {
  if (!report) return null
  const t = report.target
  const bindingZones = t.zones.filter(z => z.binding).map(z => z.zone || '<blank>')
  const bindingLabel =
    t.binding === 'zone_cap' && bindingZones.length > 0
      ? `zone ceiling ${bindingZones.join(', ')}`
      : BINDING_LABEL[t.binding]
  // Multi-period only: the summed headline hides which period bound.
  const periodRows = t.system.by_period ?? []
  const multiPeriod = periodRows.length > 1
  const bindingPeriods = periodRows.filter(r => r.binding).map(r => r.period)
  const fidelityTip =
    'LP proxy (deterministic, perfect foresight, one realisation) — a ' +
    'relative diagnostic, NOT comparable to a statutory reliability standard.'
  return (
    <div className="flex flex-wrap items-center gap-2 mb-3" data-testid="adequacy-chips">
      <span
        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-accent/10 text-accent text-[10px] font-semibold"
        title={fidelityTip}
      >
        <Target size={11} /> standard: {bindingLabel}
      </span>
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px]" title={fidelityTip}>
        ENS {t.system.achieved_ens_mwh.toFixed(1)} / cap {t.system.cap_mwh.toFixed(1)} MWh
      </span>
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px]" title={fidelityTip}>
        shed-hours {report.metrics.shed_hours.toFixed(1)} h
      </span>
      {report.energy.demand_response_mwh > 0 && (
        <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px]" title={fidelityTip}>
          DSR {report.energy.demand_response_mwh.toFixed(1)} MWh (not unserved)
        </span>
      )}
      {multiPeriod && (
        <span
          className={
            'px-2 py-0.5 rounded text-[10px] ' +
            (bindingPeriods.length
              ? 'bg-warn/10 text-warn'
              : 'bg-panel border border-border')
          }
          title={
            'The cap is enforced per investment period, so the ENS/cap figures ' +
            'beside this chip are sums across periods and overstate the ' +
            'headroom. Per period: ' +
            periodRows
              .map(r => `${r.period} ${r.achieved_ens_mwh.toFixed(1)}/${r.cap_mwh.toFixed(1)} MWh`)
              .join(' · ')
          }
        >
          {bindingPeriods.length
            ? `binding period${bindingPeriods.length > 1 ? 's' : ''}: ${bindingPeriods.join(', ')}`
            : `${periodRows.length} periods, none binding`}
        </span>
      )}
      {!t.zone_field_populated && t.zones.length > 0 && (
        <span
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-warn/10 text-warn text-[10px]"
          title="Every electrical bus has a blank country, so the per-zone ceiling collapsed into a second system cap."
        >
          <AlertTriangle size={11} /> zones unpopulated
        </span>
      )}
    </div>
  )
}

// Payload of GET /results/copt (Phase 2) — the analytic screening engine.
export interface CoptPayload {
  engine: string
  fidelity: string
  metrics: {
    lole_hours: number; eue_mwh: number; lolp_max: number
    // "hours_per_year" only when the modelled horizon really is a year;
    // otherwise "hours_per_horizon". Optional `horizon_years` says how long
    // that horizon is, so the chip can name it.
    time_basis: string
    horizon_years?: number | null
    /** Each period's totals, with the years the period stands for. */
    by_period?: Record<string, { lole_hours: number; eue_mwh: number; years?: number }>
  }
  per_mode: Array<Record<string, unknown>>
  fleet: {
    units: number; must_take: number; delta_mw: number
    /** Phase 12c-pre: units whose availability series rode INTO the sampled
     *  fleet (outages sampled on the series; the COPT mixes them per hour).
     *  Absent on payloads from before the phase. */
    profile_units?: string[]
    /** Phase 12h: units whose STATIC `p_max_pu` was folded into capacity
     *  (no series), with the factor; and units whose outage rate was zeroed
     *  because their availability is declared to include outages
     *  (`p_max_pu_includes_outages`). Absent on pre-phase payloads. */
    folded_units?: { name: string; folded_constant: number; source: string }[]
    deterministic_units?: string[]
    rate_zero_units?: string[]
    /** P7: per-unit outage-rate provenance (library vs asset override). */
    units_provenance?: RateProvenanceEntry[]
  }
  /** E7-02: which part of the network was screened, and what of its supply counts. */
  scope?: {
    mode: 'hub_side' | 'whole_network'
    statements: ScopeStatement[]
  }
  /** The one sentence about profiled units; null when the fleet has none. */
  fidelity_note?: string | null
  /** Between which values the result lies, for a fleet too large to calculate exactly. */
  rough_table_note?: string | null
  /** Phase 12d: the activity disclosure (see `ActivitySummary`). */
  activity?: ActivitySummary
  /** P7 honesty: rate library + provenance only — not full RAM/CMMS. */
  ram_note?: string | null
  voll_eur_per_mwh: number
  /** What an out-of-date study sized and this screening leaves out (dc-expert 02). */
  left_out?: LeftOut
}

/** P7 rate-source ledger entry (COPT fleet / MC result). */
export type RateSource = 'asset' | 'carrier_default' | 'assumed_range' | 'missing'

export interface RateProvenanceEntry {
  name: string
  rate_source: RateSource | string
  library_citation?: string | null
  /** "asset": your own repair time beside a rate from the library. */
  mttr_source?: string | null
}

/** "2 inactive in 2030, 1 partial in 2040" — the chip text for an activity
 *  disclosure; empty when nothing is masked. */
export function activityChipText(a: ActivitySummary | undefined | null): string {
  if (!a || !a.note) return ''
  const bits: string[] = []
  for (const [period, v] of Object.entries(a.by_period ?? {})) {
    if (v.inactive.length) bits.push(`${v.inactive.length} inactive in ${period}`)
    if (v.partial.length) bits.push(`${v.partial.length} partial in ${period}`)
  }
  return bits.join(', ')
}

/** Phase 12h disclosures (whole-branch review, M9 — the two lists were on
 *  the wire and rendered nowhere): "2 folded · 1 includes outages". Empty
 *  string when the payload carries neither, so the chip does not render. */
export function foldChipText(
  fleet: {
    folded_units?: { name: string }[]
    deterministic_units?: string[]
    rate_zero_units?: string[]
  } | undefined | null,
): string {
  const folded = fleet?.folded_units?.length ?? 0
  const det = fleet?.deterministic_units?.length ?? 0
  // IEEE 39-bus review, F8: the two ways a unit reaches q = 0 are different
  // facts about the user's own data — the flag they set, or the rate they
  // typed as 0 — and the chip names them apart rather than pooling them.
  const zero = fleet?.rate_zero_units?.length ?? 0
  const parts: string[] = []
  if (folded) parts.push(`${folded} static CF folded`)
  if (det) parts.push(`${det} includes outages`)
  if (zero) parts.push(`${zero} rate 0`)
  return parts.join(' · ')
}

export function foldChipTitle(
  fleet: {
    folded_units?: { name: string; folded_constant: number }[]
    deterministic_units?: string[]
    rate_zero_units?: string[]
  } | undefined | null,
): string {
  const lines: string[] = []
  const folded = fleet?.folded_units ?? []
  if (folded.length) {
    lines.push('Fixed availability folded into capacity (no availability series): '
      + folded.map((f) => `${f.name} × ${f.folded_constant}`).join(', '))
  }
  const det = fleet?.deterministic_units ?? []
  if (det.length) {
    lines.push('No outages sampled — availability already includes them '
      + '(p_max_pu_includes_outages): ' + det.join(', '))
  }
  const zero = fleet?.rate_zero_units ?? []
  if (zero.length) {
    lines.push('No outages sampled — the outage rate is 0 as entered: '
      + zero.join(', '))
  }
  return lines.join('\n')
}

/** P7: "2 library · 1 asset" (+ optional storage counts). Empty when absent. */
export function ramChipText(p: {
  units_provenance?: RateProvenanceEntry[] | null
  storage_provenance?: RateProvenanceEntry[] | null
} | null | undefined): string {
  const units = p?.units_provenance ?? []
  const storage = p?.storage_provenance ?? []
  if (!units.length && !storage.length) return ''
  const count = (list: RateProvenanceEntry[], src: string) =>
    list.filter(e => e.rate_source === src).length
  const parts: string[] = []
  const lib = count(units, 'carrier_default')
  const asset = count(units, 'asset')
  const assumed = count(units, 'assumed_range')
  const missing = count(units, 'missing')
  if (lib) parts.push(`${lib} library`)
  if (asset) parts.push(`${asset} asset`)
  if (assumed) parts.push(`${assumed} assumed`)
  if (missing) parts.push(`${missing} missing`)
  const sLib = count(storage, 'carrier_default')
  const sAsset = count(storage, 'asset')
  const sAssumed = count(storage, 'assumed_range')
  if (sLib || sAsset || sAssumed) {
    const sParts: string[] = []
    if (sLib) sParts.push(`${sLib} library`)
    if (sAsset) sParts.push(`${sAsset} asset`)
    if (sAssumed) sParts.push(`${sAssumed} assumed`)
    parts.push(`storage ${sParts.join(' · ')}`)
  }
  return parts.join(' · ')
}

export function ramChipTitle(
  p: {
    units_provenance?: RateProvenanceEntry[] | null
    storage_provenance?: RateProvenanceEntry[] | null
  } | null | undefined,
  ramNote?: string | null,
): string {
  const lines: string[] = []
  const fmt = (e: RateProvenanceEntry) => {
    const cite = e.library_citation ? ` (${e.library_citation})` : ''
    if (e.rate_source === 'carrier_default') {
      return e.mttr_source === 'asset'
        ? `${e.name}: rate from the library${cite}, repair time from the asset`
        : `${e.name}: from the library${cite}`
    }
    if (e.rate_source === 'asset') return `${e.name}: from the asset${cite}`
    if (e.rate_source === 'assumed_range') return `${e.name}: from the assumed range`
    if (e.rate_source === 'missing') return `${e.name}: no outage rate`
    return `${e.name}: ${e.rate_source}${cite}`
  }
  const units = p?.units_provenance ?? []
  if (units.length) {
    lines.push('Outage-rate provenance: ' + units.map(fmt).join('; '))
  }
  const storage = p?.storage_provenance ?? []
  if (storage.length) {
    lines.push('Storage rate provenance: ' + storage.map(fmt).join('; '))
  }
  if (ramNote) lines.push(ramNote)
  return lines.join('\n')
}

// The screening EUE dwarfing the LP proxy's ENS means storage/network are
// carrying the adequacy — precisely when the classical number misleads and
// when a PRAS/Antares export is worth doing (spec §5.3). The DIVERGENCE is
// the product; neither number alone is the headline.
const DIVERGENCE_RATIO = 5

/**
 * LOLE is quoted per YEAR by convention and every standard is written that
 * way, but the engine sums over whatever horizon the model spans. Rendering a
 * bare "h" next to a sub-annual figure invites exactly the comparison that
 * must not be made — 80.86 h on a 168 h week reads as a system 27x inside a
 * 3 h/yr standard when the annualised truth is ~1400x outside it.
 *
 * So the unit carries the basis: "h/yr" only when the horizon is a year,
 * otherwise "h / <N> h horizon" naming what was actually modelled.
 */
export function basisSuffix(
  m: { time_basis?: string; horizon_years?: number | null },
): string {
  if (m.time_basis === 'hours_per_year') return 'h/yr'
  const hours = m.horizon_years != null && isFinite(m.horizon_years)
    ? Math.round(m.horizon_years * 8760)
    : null
  return hours && hours > 0 ? `h / ${hours} h horizon` : 'h / horizon'
}

/** The modelled years when a figure sums over more than one, else null. */
export function severalYears(m: { time_basis?: string; horizon_years?: number | null }): number | null {
  if (m.time_basis === 'hours_per_year' || m.horizon_years == null || !isFinite(m.horizon_years)) return null
  const years = Math.round(m.horizon_years * 10) / 10
  return years > 1 ? years : null
}

const figure = (v: number) => v >= 10
  ? v.toLocaleString('en-GB', { maximumFractionDigits: 1 })
  : String(Number(v.toPrecision(3)))

/** A total over several years as "1,469.3 h/yr on average (7,346.3 h over 5 years)"; null for a
 *  plan of one year or less, or of unknown length, which keeps its own form. `below` marks a resolution floor. */
export function yearlyAverage(
  total: number, unit: 'h' | 'MWh', m: { time_basis?: string; horizon_years?: number | null }, below = '',
): string | null {
  const years = severalYears(m)
  if (years == null || !isFinite(total)) return null
  return `${below}${figure(total / m.horizon_years!)} ${unit}/yr on average (${below}${figure(total)} ${unit} over ${years} years)`
}

/** The period with the most hours short per year, as "2035: 4.38 h/yr"; null for a plan of one period, one
 *  without a shortfall or with every period alike, or a payload that does not say how many years a period stands for (E4-11). */
export function worstPeriod(m: CoptPayload['metrics']): string | null {
  const periods = Object.entries(m.by_period ?? {}).flatMap(([label, v]) =>
    v.years != null && v.years > 0 ? [{ label, rate: v.lole_hours / v.years }] : [])
  if (periods.length < 2) return null
  const worst = periods.reduce((a, b) => (b.rate > a.rate ? b : a))
  // Periods that are all alike have no worst one: the average says it.
  const average = m.horizon_years ? figure(m.lole_hours / m.horizon_years) : null
  return figure(worst.rate) !== average && worst.rate > 0 ? `${worst.label}: ${figure(worst.rate)} h/yr` : null
}

export interface ScopeStatement {
  id: 'storage' | 'link_counted' | 'link_never_fails' | 'link_open' | 'link_more' | 'link_bypassed'
    | 'link_unmarked' | 'feeder_not_counted' | 'no_limits' | 'import_rounded' | 'grid_limited' | 'site_assumed' | 'ranking' | 'ranking_events'
  text: string
  /** The links the sentence quotes, each as “name”. */
  names: string[]
}

/** The sentences the user has to act on. */
const WARNINGS = new Set<ScopeStatement['id']>(['feeder_not_counted', 'link_unmarked', 'link_bypassed', 'site_assumed'])

/** COPT screening's limits, for the hover texts. */
export const coptLimits = (mode?: string) =>
  `no storage, and no line or link limits${mode === 'hub_side' ? ' inside the site' : ''}`

/** What the screening counts of the site and its grid link, in the backend's own sentences
 *  (`scope_statements.py`), so the tabs, the report and the workbook say the same.
 *  Guided reads each link by its display name. */
export function ScopeStatements({ lines, testId, ranking = false }: {
  lines?: ScopeStatement[] | null; testId: string
  /** The failure modes' own tab: how they are ranked, instead of the Monte Carlo row beside the chips. */
  ranking?: boolean
}) {
  const guided = useUIStore(s => s.uiMode !== 'expert')
  const shown = lines?.filter(s => ranking || !s.id.startsWith('ranking'))
  if (!shown?.length) return null
  const words = (s: ScopeStatement) => guided
    ? s.names.reduce((text, name) => text.replace(`“${name}”`, () => `“${displayName(name)}”`), s.text)
    : s.text
  // The warnings lead, with how many more there are: the user acts on them, the rest only explains.
  const rest = shown.findIndex((s, i) => !WARNINGS.has(s.id) && !(i && s.id === 'link_more'))
  const warnings = rest < 0 ? shown : shown.slice(0, rest)
  const explained = shown.slice(warnings.length)
  return (
    <div className="basis-full flex flex-col gap-1 text-[11px]" data-testid={testId}>
      {warnings.length > 0 && (
        <p className="text-warn">{warnings.map((s, i) => <span key={i} className="block">{words(s)}</span>)}</p>
      )}
      {explained.length > 0 && <p className="text-muted">{explained.map(words).join(' ')}</p>}
    </div>
  )
}

export function CoptChips({ copt, proxyEnsMwh, besideVerdict = false }: {
  copt: CoptPayload | null
  proxyEnsMwh: number | null
  /** A study's verdict is shown on the same page: say this is not it. */
  besideVerdict?: boolean
}) {
  if (!copt) return null
  const tip =
    `COPT screening (analytic convolution): ${coptLimits(copt.scope?.mode)}. ` +
    'NOT comparable to a statutory standard. Its divergence ' +
    'from the LP proxy is the diagnostic.'
  const worst = worstPeriod(copt.metrics)
  const diverges =
    proxyEnsMwh != null && proxyEnsMwh >= 0 &&
    copt.metrics.eue_mwh > DIVERGENCE_RATIO * Math.max(proxyEnsMwh, 1e-9)
  return (
    <div className="flex flex-wrap items-center gap-2 mb-3" data-testid="copt-chips">
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] font-semibold" title={tip}>
        COPT screening
      </span>
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted" title={tip}>
        screening, no storage
      </span>
      {besideVerdict && (
        <span className="text-[10px] text-muted" data-testid="copt-not-verdict">
          This is not the study's verdict.
        </span>
      )}
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px]" title={tip}>
        LOLE {yearlyAverage(copt.metrics.lole_hours, 'h', copt.metrics)
          ?? `${figure(copt.metrics.lole_hours)} ${basisSuffix(copt.metrics)}`}
      </span>
      {worst && (
        <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px]" title={tip} data-testid="copt-worst-period">
          Worst period {worst}
        </span>
      )}
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px]" title={tip}>
        EUE {yearlyAverage(copt.metrics.eue_mwh, 'MWh', copt.metrics)
          ?? `${figure(copt.metrics.eue_mwh)} MWh`}
      </span>
      <span className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted" title={tip}>
        {copt.fleet.units} unit(s), {copt.fleet.must_take} must-take
      </span>
      {copt.activity?.note && (
        <span
          className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
          data-testid="copt-activity-note"
          title={copt.activity.note}
        >
          {activityChipText(copt.activity)}
        </span>
      )}
      {foldChipText(copt.fleet) && (
        <span
          className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
          data-testid="copt-fold-note"
          title={foldChipTitle(copt.fleet)}
        >
          {foldChipText(copt.fleet)}
        </span>
      )}
      {ramChipText({ units_provenance: copt.fleet.units_provenance }) && (
        <span
          className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
          data-testid="copt-ram-note"
          title={ramChipTitle(
            { units_provenance: copt.fleet.units_provenance },
            copt.ram_note,
          )}
        >
          {ramChipText({ units_provenance: copt.fleet.units_provenance })}
        </span>
      )}
      {copt.fidelity_note && !!copt.fleet.profile_units?.length && (
        <span
          className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
          data-testid="copt-fidelity-note"
          title={copt.fidelity_note}
        >
          {(copt.fleet.profile_units?.length ?? 0)} on a profile
        </span>
      )}
      {diverges && (
        <span
          className="px-2 py-0.5 rounded bg-warn/10 text-warn text-[10px]"
          title="The storage-blind screening EUE far exceeds the storage-aware LP proxy's unserved energy: storage/network carry the adequacy here, and the classical screening number overstates the risk."
        >
          screening ≫ proxy — storage/network carry the adequacy
        </span>
      )}
      {copt.rough_table_note && (
        <p className="basis-full text-[11px] text-muted" data-testid="copt-rough-table">{copt.rough_table_note}</p>
      )}
      {copt.left_out && (
        <div className="basis-full"><LeftOutLine leftOut={copt.left_out} testId="copt-left-out" /></div>
      )}
      <ScopeStatements lines={copt.scope?.statements} testId="copt-scope" />
    </div>
  )
}
