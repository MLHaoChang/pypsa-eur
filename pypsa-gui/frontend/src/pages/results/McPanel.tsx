import { useState } from 'react'
import { StageGoalList } from '../../components/StageGoalList'
import { stagesNote } from './assumedData'
import { AssumedDataLines } from './AssumedDataLines'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Dices, Square } from 'lucide-react'
import { resultsApi } from '../../api/simulation'
import type {
  ElccCandidate, ElccInstalled, ElccRow, EhStage, McGoalVerdict, McMetrics, McRequestBody, McStatus, ElccPortfolioBlock, ElccPortfolioPeriod,
} from '../../api/simulation'
import { blockerMessage } from '../../utils/blockerMessage'
import { verdictWord } from '../hubDesign/verdictWords'
import { ASSUMED_GOAL_SOURCE } from '../../hooks/useReliabilityGoal'
import { AssumedChip } from '../../components/AssumedChip'
import { useUIStore } from '../../store/uiStore'
import { ReliabilityGoalSummary } from '../../components/reliabilityGoal/ReliabilityGoalSummary'
import { useStudyFinishedInvalidation } from '../../hooks/useStudyFinishedInvalidation'
import { nk } from '../../utils/queryKeys'
import { EditedSinceStudyBanner } from './EditedSinceStudyBanner'
import LeftOutLine from './LeftOutLine'
import { BatteryNote, undecidedText } from './BatteryNote'
import { SiteAssumedNote, siteTakenText } from './SiteAssumedNote'
import { StepClockNote } from './StepClockNote'
import { LoopDrawing } from './LoopDrawing'
import {
  activityChipText, basisSuffix, foldChipText, foldChipTitle, severalYears, worstPeriod, yearlyAverage,
  ramChipText, ramChipTitle,
  type AdequacyReportPayload, type CoptPayload,
} from './adequacy'
import { figureHint, figureName, figureUnit } from '../../utils/figureWords'

// ── The sequential Monte-Carlo adequacy study (spec §5, Phase 6) ────────────
//
// Chronological two-state sampling with storage carried through the hours, so
// it answers the question the COPT convolution structurally cannot: what a
// battery is worth when outages persist. Plus the ELCC table — the marginal,
// last-in capacity credit of one asset at a time.
//
// IA DECISION — RESOLVED IN PHASE 7, recorded here because the condition was
// recorded here. v1 kept this panel on the Lost load tab, with the revisit
// condition stated verbatim from the phase plan: "when the Phase-7 coupling
// loop or a fourth study lands, this tab has tipped and the adequacy surfaces
// split into a dedicated Results→Adequacy tab."
//
// The coupling loop landed, so the condition FIRED and the split happened:
// this panel now lives on Results → Adequacy (pages/results/AdequacyTab.tsx)
// beside the chips, the COPT screening, the frontier and LoopPanel, and the
// Lost load tab keeps only the lost-load evidence plus a cross-link. The
// split was counted honestly at six coupled edits (ResultsTab union,
// VALID_TABS, TABS, RESULTS_TO_COMPARE_TAB, the tab body switch, and
// LostLoadTab.tsx) — and the ★ mount-invariant tests MOVED with the surfaces
// rather than being deleted: AdequacyTab has NO early return at all, which is
// a stronger statement of the same invariant (a reliable system is exactly
// where the adequacy surfaces must still render).
//
// No SVG is drawn here on purpose — the study's product is numbers with
// intervals and a table of refusals, and a chart of two scalars would be
// decoration. (Were one added: literal hex only. `var(--…)` does not resolve
// inside SVG attributes, a bug this directory has already paid for twice.)

// The 409 detail sentence — moved to utils (P24-BE gate N6); re-exported so
// every panel keeps importing it from here.
export { blockerMessage }

/**
 * Compact number for display: 2 dp above 1, 3 significant figures below.
 *
 * Exported for LoopPanel, which renders the same quantities (LOLE, a
 * resolution floor) in a table beside this panel's headline. Two copies of a
 * rounding rule would drift, and the day they diverge the same study reads as
 * two different numbers on one screen.
 */
export function trim(v: number): string {
  if (!isFinite(v)) return '—'
  const s = Math.abs(v) >= 1 ? v.toFixed(2) : v.toPrecision(3)
  return s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s
}

/**
 * A confidence interval as a RANGE — "9.11–9.54 h" — never as `mean ± half`.
 *
 * Two reasons, both load-bearing. The interval the engine reports may be
 * asymmetric, so a single half-width belongs to neither bound and quietly
 * misstates one of them. And near zero — the all-clear case this panel must
 * get right — `±` prints a negative lower bound for a quantity that cannot be
 * negative, which reads as a bug in the engine rather than a rounding artefact
 * of the display.
 */
export function ciRange(
  ci: [number, number | null] | null | undefined, unit = '',
): string | null {
  if (!ci || ci.length !== 2) return null
  const [lo, hi] = ci
  if (hi === null) return isFinite(lo) ? `above ${trim(lo)}${unit ? ` ${unit}` : ''}` : null
  if (!isFinite(lo) || !isFinite(hi)) return null
  return `${trim(lo)}–${trim(hi)}${unit ? ` ${unit}` : ''}`
}

/**
 * The LOLE headline, including the all-clear case.
 *
 * Zero shortfall hours across every draw is NOT "LOLE = 0 h". It is "LOLE is
 * below what this many draws can resolve", and the engine ships the floor that
 * says how far below. Printing a bare "0 h" claims a precision the sampler
 * never had, and invites a comparison against a 3 h/yr standard that the
 * study cannot support.
 *
 * When the floor itself is null (a horizon carrying no positive weight, so
 * there is nothing to divide by) the honest statement is the value plus an
 * explicit "unknown resolution" — "< null h" would be worse than the bare
 * zero it replaced.
 */
export function loleStatement(m: McMetrics): string {
  const unit = basisSuffix(m)
  if (m.lole_hours <= 0) {
    const floor = m.resolution_floor_h
    if (floor != null && isFinite(floor) && floor > 0) return `< ${trim(floor)} ${unit}`
    return `${trim(m.lole_hours)} ${unit} — unknown resolution (this horizon `
      + 'carries no positive weight, so the sampler cannot state a floor)'
  }
  return `${trim(m.lole_hours)} ${unit}`
}

/** E4-11: the same for a staged plan, which reaches its goal in every period (UX (68)). */
function stagedGoalText(g: McGoalVerdict, worst: EhStage): string {
  const goal = `The goal is ${trim(g.target_lole_h)} h/yr in every period.`
  const hours = `${trim(worst.lole_h_per_year)} h/yr`
  if (g.verdict === 'pass') {
    return `${verdictWord('pass')} in every period. The highest is ${worst.period}: ${hours}. ${goal}`
  }
  if (g.verdict === 'miss') {
    const missed = (g.stages ?? []).filter(s => s.verdict === 'miss').map(s => s.period)
    const more = missed.length - 5
    const years = more > 0 ? `${missed.slice(0, 5).join(', ')} and ${more} more`
      : missed.length > 1 ? `${missed.slice(0, -1).join(', ')} and ${missed[missed.length - 1]}` : worst.period
    return `Reliability goal not reached in ${years}${missed.length > 1 ? `, worst in ${worst.period}` : ''}: ${hours}${g.store_order ? `, ${g.store_order}` : ''}. ${goal}`
  }
  // A verdict held back for the critical load names that reason, as for a plan of one period.
  if (g.withheld) return `${verdictWord('inconclusive')} in ${worst.period}: ${hours}, but not a pass. ${g.withheld} ${goal}`
  if (g.undecided) return g.undecided
  const settle = g.settle_draws != null
    ? ` About ${g.settle_draws.toLocaleString('en-GB')} draws would settle it.` : ''
  return `${verdictWord('inconclusive')} in ${worst.period}: ${hours}, but not by enough to call it a pass. ${goal}${settle}`
}

/** The run against the project's goal in words (walkthrough asset-investment
 *  01): the shared reliability verdict words (`verdictWord`).
 *  A goal nobody set is marked beside it with the shared AssumedChip. */
export function mcGoalText(g: McGoalVerdict): string {
  if ((g.undecided_by_battery || g.undecided_by_start) && !g.undecided) return undecidedText(g)
  if (g.worst_stage) return stagedGoalText(g, g.worst_stage)
  const goal = `${trim(g.target_lole_h)} h/yr goal`
  if (g.verdict === 'pass') return `${verdictWord('pass')}: at or under the ${goal}`
  if (g.verdict === 'miss') return `Reliability goal not reached: above the ${goal}${g.store_order ? `, ${g.store_order}` : ''}`
  if (g.withheld) return `${verdictWord('inconclusive')}: at or under the ${goal}, but not a pass. ${g.withheld}`
  if (g.undecided) return g.undecided
  const settle = g.settle_draws != null
    ? `; about ${g.settle_draws.toLocaleString('en-GB')} draws would settle it` : ''
  return `${verdictWord('inconclusive')}: at or under the ${goal}, but not by enough to call it a pass${settle}`
}

/** The verdict with what it takes for granted, which starts with a comma: on the goal where the verdict is whole sentences. */
export function withConditions(verdict: string, taken: string, goalHours: number): string {
  return taken && verdict.endsWith('.') ? `${verdict} Goal: ${trim(goalHours)} h a year${taken}.` : verdict + taken
}

/** What ended a run's drawing where the goal's own words don't say it; null when it drew to its end. */
export function drawsNote(m: McMetrics, goal?: McGoalVerdict | null): string | null {
  const drawn = `${m.n_samples.toLocaleString('en-GB')} draws`
  if (m.stopped || goal?.stopped) return goal?.undecided ? null : `Stopped after ${drawn}`
  if (m.precise === false) return `The figure is less precise than asked: ${drawn} are the most there are`
  // A run from before E4-32 stopped on the estimate's spread, with or without a goal.
  return m.converged === false && m.precise === undefined && !goal?.range_h
    ? 'draw cap reached before the target coefficient of variation' : null
}

/** Why the Expert verdict can differ from the Guided one (HOLISTIC-1, fleet
 *  note): MC samples the open network, where a sizable asset counts at its
 *  last solve's size (`copt.solved_capacity`), 0 MW before one; the Guided
 *  verdict uses the study's sized design. */
export const MC_FLEET_NOTE = 'Samples the network as it stands: an asset a solve sizes counts at the '
  + 'last solve\'s size, and as 0 MW until a solve builds it; the Guided verdict uses the sized design.'

/** An ELCC row's capacity (walkthrough 07): a vre row's `nameplate_mw` is its
 *  PEAK output, so it says so, with the installed capacity beside it. */
export function elccSize(r: { kind: string; nameplate_mw: number }, installed?: ElccInstalled | null): string {
  if (r.kind !== 'vre') return `${trim(r.nameplate_mw)} MW`
  const peak = `${trim(r.nameplate_mw)} MW peak`
  // GK A 30 A6: the MC's own capacity; a sizable unit no solve built is 0 MW.
  if (installed?.basis === 'not_built') return `not built by the solve · ${peak}`
  if (installed?.mw == null) return peak
  // A solve's size is what the solve chose, not something installed (GK B3 (3)).
  const how = installed.basis === 'p_nom_opt' ? 'sized by the last solve' : 'installed'
  return `${trim(installed.mw)} MW ${how} · ${peak}`
}

/** What an ELCC share is a share of: a vre credit is priced against its peak. */
export const elccShareBase = (kind: string): string => (kind === 'vre' ? 'of peak' : 'of nameplate')

/** The credit as a share of nameplate, or nothing when there is no credit. */
export function elccShare(share: number | null | undefined): string | null {
  if (share == null || !isFinite(share)) return null
  return `${(share * 100).toFixed(1)}%`
}

/**
 * The identity of a candidate in the selection set.
 *
 * KIND AND NAME, never the name alone: kind is not decoration, it decides the
 * removal semantics the backend applies (exclude a sampled unit by position /
 * drop a store from the dispatch / un-net a must-take profile), and a name can
 * legitimately appear under two of them across component classes.
 */
export function candidateKey(c: { kind: string; name: string }): string {
  return `${c.kind}:${c.name}`
}

/**
 * The message shown once the selection is full.
 *
 * The cap is a PRODUCT decision owned by the backend
 * (services/adequacy/elcc.py MAX_ELCC_ASSETS: each asset costs a baseline plus
 * roughly ten full MC evaluations) and arrives in the candidates payload. This
 * helper takes it as an argument for exactly that reason — a literal here
 * would drift silently the day the budget is re-tuned, and it would drift in
 * the permissive direction: the picker would let a user tick more than the
 * route accepts and turn a two-click study into a 422.
 */
export function capMessage(max: number): string {
  return `Selection is at the cap of ${max} asset${max === 1 ? '' : 's'} per `
    + 'study — each one costs a baseline plus about ten full MC evaluations. '
    + 'Uncheck one to pick a different asset.'
}

/**
 * The `elcc_assets` body field for a selection, or `undefined` for none.
 *
 * Two decisions live here. The pairs are emitted in CANDIDATE order rather
 * than click order, so the same selection always produces the same request
 * (and the same row order in the result table). And an empty selection yields
 * `undefined`, not `[]`: the backend's default is "no ELCC study", and an
 * empty list would document an intent the user never expressed.
 */
export function selectedAssets(
  candidates: ElccCandidate[], selected: readonly string[],
): Array<{ kind: string; name: string }> | undefined {
  const keys = new Set(selected)
  const picked = candidates
    .filter(c => keys.has(candidateKey(c)))
    .map(c => ({ kind: c.kind, name: c.name }))
  return picked.length > 0 ? picked : undefined
}

const NO_CANDIDATES =
  'No eligible assets — nothing in this network has a capacity credit this '
  + 'study could measure. A generator qualifies once it carries outage data '
  + '(an unavailability and an MTTR, per asset or from its carrier default); '
  + 'a must-take generator qualifies on a non-zero availability profile; a '
  + 'storage unit on a positive power rating. Slacks and non-electrical buses '
  + 'never qualify.'

/** Phase 12c: the portfolio block's refusals, in the user's words. The
 *  engine's `reason` is rendered beside each; these are the headings. */
const PORTFOLIO_STATUS_LABEL: Record<ElccPortfolioBlock['status'], string> = {
  ok: '',
  no_population: 'nothing to price',
  activity_mismatch: 'the margin and the engines disagree about who is present',
  capacity_basis_mismatch: 'the margin and the engines disagree about built capacity',
  stale_report: 'the margin result is older than the network',
  margin_unavailable: 'no reserve margin on the last solve',
}
const PORTFOLIO_PERIOD_LABEL: Record<ElccPortfolioPeriod['status'], string> = {
  ok: '',
  unidentifiable: 'unidentifiable',
  not_bracketed: 'not bracketed',
  no_contribution: 'no contribution',
  // Phase 12e: a period whose bisection was stopped. Without an entry here
  // the cell renders `undefined` — the map is a Record over a closed union,
  // so every widening of that union has to land here too.
  aborted: 'stopped mid-bisection',
}

const STATUS_LABEL: Record<ElccRow['status'], string> = {
  ok: 'ok',
  unidentifiable: 'unidentifiable',
  not_bracketed: 'not_bracketed',
  aborted: 'aborted',
}

// The one sentence that keeps the comparison honest: the three engines are
// not measuring three different things.
const ALIGNMENT_TIP =
  'The rows align on two shared quantities, they are not apples to oranges. '
  + 'ENS (LP proxy) ↔ EUE (COPT / MC): the same unserved megawatt-hours under '
  + 'three engines. shed-hours (LP proxy) ↔ LOLE (COPT / MC): the LP\'s '
  + 'deterministic shed-hour count is the analogue of the probabilistic '
  + 'loss-of-load expectation. What differs is the engine behind each number, '
  + 'not the question asked.'

const COPT_STORAGE_TIP =
  'Structural, not a setting: the COPT is a convolution over independent unit '
  + 'capacity states with no chronology at all, so storage — whose state of '
  + 'charge only exists across hours — has nowhere to live in it. The cell is '
  + 'a dash rather than a "no" because there is no version of this engine that '
  + 'could answer it.'

// A run that cannot stand beside the COPT shown (dc-expert 02) is named so in
// its own row; the sentence that explains it is the panel's one notice.
const MC_SOLVE_LABEL = {
  other: 'Sequential MC (earlier state)',
  unknown: 'Sequential MC (state not recorded)',
} as const

const NOT_RUN_TIP =
  'not run — this engine has produced no result in the current session, which '
  + 'is a different statement from a result of zero.'

interface EngineRow {
  engine: 'lp_proxy' | 'copt' | 'mc'
  label: string
  metric: string
  /** null = this engine has not produced a result in this session. */
  value: string | null
  fidelity: string
  storage: { text: string; title?: string; structural?: boolean }
  dsr: string
  foresight: string
  basis: string | null
}

/**
 * The three-engine answer in one table (spec §5).
 *
 * The point of the table is the CONTRAST, not the numbers: same system, three
 * engines, and the columns say what each one can and cannot see. A user who
 * reads the MC's LOLE beside the COPT's without the storage-aware column is
 * being invited to conclude the sampler is wrong.
 */
export function EngineComparison({ adequacy, copt, mc }: {
  adequacy: AdequacyReportPayload | null
  copt: CoptPayload | null
  mc: McStatus | null
}) {
  const m = mc?.result?.metrics ?? null
  // The rows align only when the engines read one solve.
  const alignment = mc?.solve_match ? undefined : ALIGNMENT_TIP
  // A plan over several years reads per year in both rows, its interval too.
  const several = m != null && severalYears(m) != null
  const coptWorst = copt ? worstPeriod(copt.metrics) : null
  // `name`: with a goal the hours carry the range that decided it, not the usual 95 % interval (E4-32).
  const range = (ci: [number, number | null] | null | undefined, unit: string, name = '95% CI') => {
    const text = ci && several
      ? ciRange([ci[0] / m!.horizon_years!, ci[1] === null ? null : ci[1] / m!.horizon_years!], `${unit}/yr`)
      : ciRange(ci)
    if (!text) return ''
    return several ? `, ${name} ${text}` : ` (${text})`
  }
  const floor = m?.resolution_floor_h
  const mcLole = m && (m.lole_hours > 0
    ? yearlyAverage(m.lole_hours, 'h', m)
    : floor != null && floor > 0 ? yearlyAverage(floor, 'h', m, '< ') : null)
  const mcValue = m
    ? `EUE ${yearlyAverage(m.eue_mwh, 'MWh', m) ?? `${trim(m.eue_mwh)} MWh`}`
      + range(m.eue_ci, 'MWh')
      + ` · LOLE ${mcLole ?? loleStatement(m)}`
      + range(m.lole_ci, 'h', mc?.result?.goal?.range_h ? 'range' : undefined)
    : null

  const rows: EngineRow[] = [
    {
      engine: 'lp_proxy', label: 'LP proxy', metric: 'ENS / shed-hours',
      value: adequacy
        ? `ENS ${trim(adequacy.metrics.ens_mwh)} MWh · shed-hours `
          + `${trim(adequacy.metrics.shed_hours)} h`
        : null,
      fidelity: adequacy?.fidelity ?? 'deterministic_scenario',
      storage: { text: 'yes', title: 'The LP dispatches storage explicitly.' },
      dsr: 'yes — DSR slacks serve demand in the LP',
      foresight: 'perfect (one deterministic realisation)',
      basis: adequacy ? 'modelled horizon' : null,
    },
    {
      engine: 'copt', label: 'COPT', metric: 'EUE / LOLE',
      value: copt
        ? `EUE ${yearlyAverage(copt.metrics.eue_mwh, 'MWh', copt.metrics) ?? `${trim(copt.metrics.eue_mwh)} MWh`}`
          + ` · LOLE ${yearlyAverage(copt.metrics.lole_hours, 'h', copt.metrics)
            ?? `${trim(copt.metrics.lole_hours)} ${basisSuffix(copt.metrics)}`}${
            coptWorst ? `, worst period ${coptWorst}` : ''}, storage not counted`
        : null,
      fidelity: copt?.fidelity ?? 'analytic_convolution',
      storage: { text: '—', title: COPT_STORAGE_TIP, structural: true },
      dsr: 'not modelled',
      foresight: 'n/a — no chronology to look along',
      basis: copt ? copt.metrics.time_basis : null,
    },
    {
      engine: 'mc', label: mc?.solve_match ? MC_SOLVE_LABEL[mc.solve_match] : 'Sequential MC', metric: 'EUE / LOLE',
      value: mcValue,
      fidelity: mc?.result?.fidelity ?? 'sequential_mc',
      storage: {
        text: 'yes (greedy, chronological)',
        title: 'State of charge evolves hour by hour and is reset at each '
          + 'period boundary.',
      },
      dsr: 'not modelled — excluded as a resource',
      foresight: 'none — greedy, chronological dispatch',
      basis: m ? m.time_basis : null,
    },
  ]

  const cell = (r: EngineRow, key: string, text: string | null, title?: string) => (
    <td
      className="py-1 pr-3 align-top"
      data-testid={`cmp-${key}-${r.engine}`}
      title={text == null ? NOT_RUN_TIP : title}
    >
      {text ?? '—'}
    </td>
  )

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[10px]" data-testid="engine-comparison">
        <thead className="text-muted">
          <tr>
            <th className="text-left font-medium py-1 pr-3">Engine</th>
            <th
              className="text-left font-medium py-1 pr-3"
              data-testid="cmp-metric-header" title={alignment}
            >
              Metric
            </th>
            <th
              className="text-left font-medium py-1 pr-3"
              data-testid="cmp-value-header" title={alignment}
            >
              Value (+CI)
            </th>
            <th className="text-left font-medium py-1 pr-3">Fidelity</th>
            <th className="text-left font-medium py-1 pr-3">Storage-aware?</th>
            <th className="text-left font-medium py-1 pr-3">DSR-aware?</th>
            <th className="text-left font-medium py-1 pr-3">Foresight</th>
            <th className="text-left font-medium py-1 pr-3">Time basis</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.engine} className="border-t border-border/50 align-top"
                data-testid={`cmp-row-${r.engine}`}>
              <td className="py-1 pr-3 font-medium">{r.label}</td>
              <td className="py-1 pr-3" data-testid={`cmp-metric-${r.engine}`}
                  title={alignment}>{r.metric}</td>
              {cell(r, 'value', r.value)}
              <td className="py-1 pr-3 font-mono">{r.fidelity}</td>
              <td
                className="py-1 pr-3"
                data-testid={`cmp-storage-${r.engine}`}
                title={r.storage.title}
              >
                {r.storage.text}
              </td>
              <td className="py-1 pr-3" data-testid={`cmp-dsr-${r.engine}`}>{r.dsr}</td>
              <td className="py-1 pr-3" data-testid={`cmp-foresight-${r.engine}`}>
                {r.foresight}
              </td>
              {cell(r, 'basis', r.basis)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function McPanel() {
  const currentProject = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [blocked, setBlocked] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  // Phase 12c: the portfolio opt-in, beside the picker it extends.
  const [portfolio, setPortfolio] = useState(false)

  const { data } = useQuery({
    queryKey: nk(currentProject, 'results', 'mc'),
    queryFn: () => resultsApi.getMc(),
    refetchInterval: (q) =>
      (q.state.data as McStatus | null)?.status === 'running' ? 2000 : false,
  })
  const payload = (data ?? null) as McStatus | null
  const running = payload?.status === 'running'
  useStudyFinishedInvalidation(data === undefined ? undefined : payload?.status ?? null)

  // Same query keys LostLoadTab uses, so the comparison table reads the
  // cache the tab already populated rather than issuing its own round-trips.
  const { data: adequacy } = useQuery({
    queryKey: nk(currentProject, 'results', 'adequacy'),
    queryFn: () => resultsApi.getAdequacy(),
  })
  const { data: copt } = useQuery({
    queryKey: nk(currentProject, 'results', 'copt'),
    queryFn: () => resultsApi.getCopt(),
  })

  // Only while the panel is open: a collapsed panel must not spend a
  // round-trip per project on a list nobody is looking at, and the candidates
  // are cheap but not free (one full input snapshot under the network lock).
  const { data: candidatePayload } = useQuery({
    queryKey: nk(currentProject, 'results', 'mc', 'elcc_candidates'),
    queryFn: () => resultsApi.getElccCandidates(),
    enabled: open,
  })
  // Said before the run (E4-10): how often the saved maintenance windows make it simulate. The editor's own query.
  const { data: maintenance } = useQuery({
    queryKey: nk(currentProject, 'results', 'fmeca', 'maintenance'),
    queryFn: () => resultsApi.getMaintenance(),
    enabled: open,
    retry: false,
  })
  const candidates = candidatePayload?.assets ?? []
  const maxAssets = candidatePayload?.max_assets ?? 0
  const assets = selectedAssets(candidates, selected)
  const atCap = maxAssets > 0 && (assets?.length ?? 0) >= maxAssets

  const abort = useMutation({
    mutationFn: () => resultsApi.abortMc(),
    onSuccess: () => void qc.invalidateQueries({
      queryKey: nk(currentProject, 'results', 'mc') }),
  })

  const run = useMutation({
    // No `draws`: they are the project's one reliability goal (W3b-R), which
    // the backend fills in. The same rule governs `elcc_assets` — the key is
    // ABSENT, not empty, when nothing is selected, so a bare run stays bare.
    mutationFn: () => {
      const body: McRequestBody = {}
      if (assets) body.elcc_assets = assets
      // Same rule as `elcc_assets`: ABSENT unless asked, so a bare run stays
      // bare and the backend's default (no portfolio) is never forked here.
      if (portfolio) body.elcc_portfolio = true
      return resultsApi.startMc(body)
    },
    onSuccess: () => {
      setBlocked(null)
      void qc.invalidateQueries({ queryKey: nk(currentProject, 'results', 'mc') })
    },
    // The server's own words, not ours: the detail names WHICH study holds
    // the mesh, which is the only actionable part of the refusal.
    onError: (e: unknown) => setBlocked(blockerMessage(e)),
  })

  const result = payload?.result ?? null
  const m = result?.metrics ?? null
  const warning = result?.warning ?? m?.warning ?? null
  const loleCi = m ? ciRange(m.lole_ci, basisSuffix(m)) : null
  // The shortfall's unit, shown beside its name (UX (32), rule 70: one unit, visible).
  const shortfallUnit = m ? basisSuffix(m) : figureUnit('expected_shortfall')
  const eueCi = m ? ciRange(m.eue_ci, 'MWh') : null
  const elcc = result?.elcc ?? []
  const portfolioBlock = result?.elcc_portfolio ?? null

  return (
    <section className="border border-border rounded" data-testid="mc-panel">
      <button
        onClick={() => setOpen(o => !o)}
        data-testid="mc-toggle"
        className="w-full flex items-center gap-2 px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted hover:text-accent"
      >
        <Dices size={11} /> Sequential Monte Carlo {open ? '▾' : '▸'}
      </button>
      {/* `solve_note` is about comparing with the COPT, so it needs both results on the page. */}
      <EditedSinceStudyBanner edited={payload?.edited_since_study} note={payload?.out_of_date_note}
        solveNote={m && copt ? payload?.solve_note : payload?.stale_note}
        marksChanged={!!payload?.sites_marked?.length}
        testId="mc-edited" />
      {/* Once per page: the COPT chips above say it when there is a COPT result. */}
      {m && !copt && payload?.left_out && !payload.stale_note && (
        <div className="mx-3 my-1"><LeftOutLine leftOut={payload.left_out} testId="mc-left-out" /></div>
      )}
      {open && (
        <div className="p-3 flex flex-col gap-3">
          <p className="text-[11px] text-muted">
            Chronological two-state sampling of unit outages with storage carried
            through the hours — the question the COPT convolution structurally
            cannot answer. Solves nothing and never mutates the network, so it
            is safe to run beside an editing user. No VoLL required: the metrics
            are hours and megawatt-hours, not euros.
          </p>

          <ReliabilityGoalSummary testId="mc-goal" items={['target', 'mc_budget']} mcBudget={result?.draws ?? null} />
          {maintenance?.simulation_note && (
            <p id="mc-maintenance-note" className={`text-[10.5px]${maintenance.simulation_refused ? ' text-warn' : ''}`} data-testid="mc-maintenance-note">Maintenance windows: {maintenance.simulation_note}</p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => run.mutate()} disabled={running || !!maintenance?.simulation_refused}
              aria-describedby={maintenance?.simulation_refused ? 'mc-maintenance-note' : undefined}
              className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent disabled:opacity-50"
              title={maintenance?.simulation_refused ? maintenance.simulation_note : blocked ?? undefined}
            >
              {running ? 'Sampling…' : 'Run study'}
            </button>
            {running && (
              <button
                onClick={() => abort.mutate()}
                data-testid="mc-abort"
                className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-danger hover:text-danger"
                title="Stops soon: the figures of the last look at the goal and the rows priced so far are kept."
              >
                <Square size={9} /> Abort
              </button>
            )}
            {running && <LoopDrawing drawing={payload?.drawing} testId="mc-drawing" />}
            {payload?.status === 'aborted' && (
              <span className="text-[10px] text-warn" data-testid="mc-aborted">
                {result ? `Stopped: the headline metrics are from the last look at the goal,
                and only the ELCC rows priced before you aborted are
                below. Rows that never ran are absent, not zero.`
                  : 'Stopped before the first batch of draws finished, so there is no result.'}
              </span>
            )}
            {blocked && (
              <span className="text-[10px] text-warn" data-testid="mc-blocked">
                Blocked: {blocked}
              </span>
            )}
            {payload?.not_decided && (
              <span className="text-[10px] text-warn" data-testid="mc-not-decided">
                {payload.not_decided}
              </span>
            )}
            {payload?.error && payload.status !== 'aborted' && (
              <span className="text-[10px] text-danger" data-testid="mc-error">
                {payload.error}
              </span>
            )}
          </div>

          {/* The ELCC asset picker. Without it `elcc_assets` was API-only:
              the table below could be rendered but never requested, and asking
              for a credit meant knowing an asset's name AND its ELCC kind —
              and the kind is a property of the OCCURRENCE DATA (an
              outage-bearing "generator" vs a must-take "vre"), not of anything
              the network editor shows. So every row states it. */}
          {candidatePayload && (
            <div className="flex flex-col gap-1" data-testid="elcc-picker">
              <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
                Capacity credit (ELCC) — optional
              </span>
              {candidates.length === 0 ? (
                // An EMPTY list is an answer (the endpoint serves 200 with
                // `[]`, never 204) and the reason is actionable — occurrence
                // data is what makes a generator sampleable, and a user who
                // has not entered any can go and enter it. An empty box would
                // read as a broken panel.
                <p className="text-[10px] text-muted" data-testid="elcc-no-candidates">
                  {NO_CANDIDATES}
                </p>
              ) : (
                <>
                  <p className="text-[10px] text-muted">
                    Pick up to {maxAssets} asset{maxAssets === 1 ? '' : 's'} to
                    price alongside the headline metrics. Each one adds a
                    baseline plus about ten full evaluations to the run.
                  </p>
                  <ul className="flex flex-col gap-0.5 max-h-40 overflow-y-auto">
                    {candidates.map(c => {
                      const key = candidateKey(c)
                      const isSelected = selected.includes(key)
                      return (
                        <li key={key}>
                          <label className="flex items-center gap-1.5 text-[10px] cursor-pointer">
                            <input
                              type="checkbox"
                              data-testid={`elcc-candidate-${c.name}`}
                              checked={isSelected}
                              // At the cap the UNCHECKED boxes go dead and the
                              // checked ones stay live, or a user who filled
                              // the list could not change their mind.
                              disabled={!isSelected && atCap}
                              onChange={() => setSelected(prev => (
                                prev.includes(key)
                                  ? prev.filter(k => k !== key)
                                  : [...prev, key]
                              ))}
                            />
                            <span className="font-mono">{c.name}</span>
                            <span className="text-muted">
                              · {c.kind} · {elccSize(c)}
                            </span>
                          </label>
                        </li>
                      )
                    })}
                  </ul>
                  {atCap && (
                    <span className="text-[10px] text-warn" data-testid="elcc-cap-message">
                      {capMessage(maxAssets)}
                    </span>
                  )}
                </>
              )}
              {/* Phase 12c: the portfolio is a property of the fleet, not a
                  pick — every generator with an availability series and built
                  capacity, priced as one group per period beside the reserve
                  margin's credit for the same group. Cost stated like the
                  per-asset sentence, in evaluations, not adjectives. */}
              <label className="flex items-start gap-1.5 text-[10px] cursor-pointer mt-1">
                <input
                  type="checkbox"
                  data-testid="elcc-portfolio-toggle"
                  checked={portfolio}
                  onChange={() => setPortfolio(p => !p)}
                />
                <span>
                  Also price the profile-bearing fleet as <span className="font-semibold">one portfolio</span>,
                  per investment period, beside the reserve margin&apos;s credit for the same
                  group — about ten full evaluations per period on top of the run.
                </span>
              </label>
            </div>
          )}

          {warning && (
            <p
              className="inline-flex items-start gap-1 text-[10px] text-warn border border-warn/40 rounded px-2 py-1"
              data-testid="mc-warning"
            >
              <AlertTriangle size={11} className="mt-[1px] shrink-0" />
              <span>{warning}</span>
            </p>
          )}

          <StepClockNote clock={m?.clock} testId="mc-step-clock" />

          {result?.activity?.note && (
            <span
              className="self-start px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
              data-testid="mc-activity-note"
              title={result.activity.note}
            >
              {activityChipText(result.activity)}
            </span>
          )}

          {result && foldChipText(result) && (
            <span
              className="self-start px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
              data-testid="mc-fold-note"
              title={foldChipTitle(result)}
            >
              {foldChipText(result)}
            </span>
          )}

          {result && ramChipText(result) && (
            <span
              className="self-start px-2 py-0.5 rounded bg-panel border border-border text-[10px] text-muted"
              data-testid="mc-ram-note"
              title={ramChipTitle(result, result.ram_note)}
            >
              {ramChipText(result)}
            </span>
          )}

          {m && (
            <div className="flex flex-wrap gap-4" data-testid="mc-metrics">
              <div className="flex flex-col">
                <span className="text-[10px] text-muted" title={figureHint('expected_shortfall')}>{figureName('expected_shortfall')}</span>
                <span className="text-[12px] font-mono" data-testid="mc-lole">
                  {loleStatement(m)}
                </span>
                {loleCi && (
                  <span className="text-[10px] text-muted font-mono" data-testid="mc-lole-ci">
                    {result?.goal?.range_h ? 'Range' : '95% CI'} {loleCi} · n={m.n_samples}
                  </span>
                )}
              </div>
              <div className="flex flex-col">
                <span className="text-[10px] text-muted">EUE</span>
                <span className="text-[12px] font-mono" data-testid="mc-eue">
                  {trim(m.eue_mwh)} MWh
                </span>
                {eueCi && (
                  <span className="text-[10px] text-muted font-mono" data-testid="mc-eue-ci">
                    95% CI {eueCi} · n={m.n_samples}
                  </span>
                )}
              </div>
              {result?.goal && (
                <span data-testid="mc-goal-verdict"
                  className={`text-[11px] self-end ${result.goal.verdict === 'pass' ? 'text-success' : 'text-warn'}`}>
                  {result.assumed_ranges?.text
                    ? `${result.assumed_ranges.text} Goal: ${trim(result.goal.target_lole_h)} h a year${siteTakenText(m.site_assumed)}${m.one_unit?.text ?? ''}.` : result.no_failure_data?.holds
                      ? `${result.no_failure_data.text} Goal: ${trim(result.goal.target_lole_h)} h a year${siteTakenText(m.site_assumed)}${m.one_unit?.text ?? ''}.`
                      : withConditions(mcGoalText(result.goal), `${siteTakenText(m.site_assumed)}${m.one_unit?.text ?? ''}`, result.goal.target_lole_h)}
                  {result.goal.target_source === 'default' && (
                    <>{' '}<AssumedChip source={ASSUMED_GOAL_SOURCE} testId="mc-goal-assumed" /></>
                  )}
                </span>
              )}
              <StageGoalList stages={result?.goal?.stages} worst={result?.goal?.worst_stage} goal note={stagesNote(result)} />
              {result?.goal?.feeds_note && (
                <span data-testid="mc-feeds-note" className="text-[11px] self-end">{result.goal.feeds_note}</span>
              )}
              {result?.goal && (
                <span data-testid="mc-fleet-note" className="text-[10px] text-muted self-end">
                  {MC_FLEET_NOTE}
                </span>
              )}
              {result?.maintenance && (
                <span data-testid="mc-maintenance-summary" className="text-[10px] text-muted self-end">
                  {result.maintenance.summary}.
                </span>
              )}
              {typeof m.worst_starts?.text === 'string' && (
                <span data-testid="mc-worst-starts" className="text-[10px] text-muted self-end">
                  {m.worst_starts.text}
                </span>
              )}
              {typeof m.starts_made?.text === 'string' && (
                <span data-testid="mc-starts-made" className="text-[10px] text-muted self-end">
                  {m.starts_made.text}
                </span>
              )}
              {result?.assumed_ranges && (
                <span data-testid="mc-assumed-figure" className="text-[10px] text-muted self-end">
                  Shortfall: {result.assumed_ranges.figure}.
                </span>
              )}
              {drawsNote(m, result?.goal) && (
                <span data-testid="mc-draws-note" className="text-[10px] text-warn self-end">
                  {drawsNote(m, result?.goal)}
                </span>
              )}
            </div>
          )}
          {m && <BatteryNote batteries={m.batteries} unit={basisSuffix(m)} />}
          <SiteAssumedNote rows={m?.site_assumed} settled={payload?.sites_marked} />

          <AssumedDataLines said={result?.assumed_ranges} noData={result?.no_failure_data?.holds ? null : result?.no_failure_data?.text}
            notCounted={result?.not_counted} testId="mc-assumed-data" />

          <div className="flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
              Cross-engine comparison
            </span>
            <EngineComparison
              adequacy={(adequacy ?? null) as AdequacyReportPayload | null}
              copt={(copt ?? null) as CoptPayload | null}
              mc={payload}
            />
          </div>

          {result?.elcc_draws != null && (
            <p className="text-[10.5px] text-muted" data-testid="elcc-own-run">
              The capacity credit is worked out from a simulation of its own, with {result.elcc_draws.toLocaleString('en-GB')} draws,
              so its shortfall can differ a little from the figure above.
            </p>
          )}
          {elcc.length > 0 && (
            <div className="flex flex-col gap-1">
              <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
                Effective load-carrying capability
              </span>
              <div className="overflow-x-auto">
                <table className="w-full text-[10px]" data-testid="elcc-table">
                  <thead className="text-muted">
                    <tr>
                      <th className="text-left font-medium py-1 pr-3">Asset</th>
                      <th className="text-left font-medium py-1 pr-3">Kind</th>
                      <th className="text-right font-medium py-1 pr-3">Capacity</th>
                      <th className="text-left font-medium py-1 pr-3">Credit</th>
                      <th className="text-right font-medium py-1 pr-3" title={figureHint('expected_shortfall')}>Baseline {figureName('expected_shortfall').toLowerCase()} ({shortfallUnit})</th>
                    </tr>
                  </thead>
                  <tbody className="font-mono">
                    {elcc.map(r => (
                      <tr key={`${r.kind}:${r.name}`} className="border-t border-border/50 align-top"
                          data-testid={`elcc-row-${r.name}`}>
                        <td className="py-1 pr-3">{r.name}</td>
                        <td className="py-1 pr-3 font-sans">{r.kind}</td>
                        <td className="py-1 pr-3 text-right" data-testid={`elcc-size-${r.name}`}>
                          {elccSize(r, result?.elcc_installed?.[r.name])}
                        </td>
                        {/* A refusal is DATA. The bisection either resolved a
                            credit or it did not, and when it did not the engine
                            says why — rendering that as an empty cell or a bare
                            dash would delete the only informative half of the
                            answer and leave the user guessing at a bug. */}
                        <td className="py-1 pr-3" data-testid={`elcc-verdict-${r.name}`}>
                          {r.status === 'ok' && r.elcc_mw != null ? (
                            <>
                              {trim(r.elcc_mw)} MW
                              {elccShare(r.elcc_share) && (
                                <span className="text-muted"> ({elccShare(r.elcc_share)} {elccShareBase(r.kind)})</span>
                              )}
                            </>
                          ) : (
                            <span className="font-sans text-warn">
                              <span className="font-semibold">{STATUS_LABEL[r.status]}</span>
                              {r.reason ? ` — ${r.reason}` : ''}
                            </span>
                          )}
                        </td>
                        <td className="py-1 pr-3 text-right">
                          {trim(r.baseline_lole_h)}
                          <span className="text-muted">
                            {' '}({trim(r.baseline_lole_ci[0])}–{trim(r.baseline_lole_ci[1])})
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {m?.rare_outages?.some(r => r.kind === 'separated parts') && (
                <p className="text-[10px] text-muted" data-testid="elcc-loads-apart">
                  Some supply can&apos;t reach every load, so the baseline shortfalls of this table can be too low.
                </p>
              )}
              {m?.rare_outages?.some(r => r.kind !== 'separated parts') && (
                <p className="text-[10px] text-muted" data-testid="elcc-rare-outages">
                  Rare outages are not in the baseline ranges of this table, so their upper ends can be too low.
                </p>
              )}
              {m?.worst_starts && (
                <p className="text-[10px] text-muted" data-testid="elcc-worst-starts">
                  These credits use the assumed chance that a generator fails to start, not the worst one measured.
                </p>
              )}
              <p className="text-[10px] text-muted" data-testid="elcc-non-additivity">
                Credits are marginal, last-in — each is measured against the same
                baseline with every other asset present, so they do not sum to a
                fleet credit. Adding two 300 MW credits does not buy 600 MW of
                firm capacity.
              </p>
            </div>
          )}

          {portfolioBlock && (
            <PortfolioSection block={portfolioBlock} unit={shortfallUnit} />
          )}
        </div>
      )}
    </section>
  )
}


/**
 * Phase 12c — the profile-bearing fleet priced as one portfolio, per period,
 * beside the reserve margin's own credit for the same group. Three MW
 * figures per period and NO ratio: a ratio invites the "correction" reading
 * the copy forbids (plan v3.1 A6). Every refusal is rendered with the
 * engine's reason — a refusal is data, and an empty block would read as a
 * broken panel.
 */
export function PortfolioSection({ block, unit = figureUnit('expected_shortfall') }: {
  block: ElccPortfolioBlock
  /** The baseline shortfall's unit: the MC run's basis (h/yr, or hours over its horizon). */
  unit?: string
}) {
  const heading = PORTFOLIO_STATUS_LABEL[block.status]
  const refused = block.status !== 'ok' && block.status !== 'margin_unavailable'
  const n = block.population.members.length
  return (
    <div className="flex flex-col gap-1" data-testid="elcc-portfolio">
      <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
        Portfolio credit — the profile-bearing fleet as one group
      </span>
      <p className="text-[10px] text-muted" data-testid="elcc-portfolio-population">
        {n} member{n === 1 ? '' : 's'}
        {n > 0 && (
          <>: {block.population.members.map(m => m.name).join(', ')}</>
        )}
        {block.population.unbuilt.length > 0 && (
          <> · unbuilt, not priced: {block.population.unbuilt.join(', ')}</>
        )}
      </p>
      {block.status !== 'ok' && (
        <p
          className={`text-[10px] ${refused ? 'text-warn' : 'text-muted'}`}
          data-testid="elcc-portfolio-status"
        >
          <span className="font-semibold">{heading}</span>
          {block.reason ? ` — ${block.reason}` : ''}
        </p>
      )}
      {/* Phase 12e: `truncated` is a BOOLEAN beside the status, not a status
          of its own, so it has to be rendered separately — an `ok` block can
          be truncated, and a short `periods` list with no note reads as a
          fleet that simply has fewer periods (shipped-code review, finding
          14). */}
      {block.truncated === true && (
        <p className="text-[10px] text-warn" data-testid="elcc-portfolio-truncated">
          Stopped before every period was priced — the periods missing below
          were never evaluated, not evaluated at zero.
        </p>
      )}
      {block.periods.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-[10px]" data-testid="elcc-portfolio-table">
            <thead className="text-muted">
              <tr>
                <th className="text-left font-medium py-1 pr-3">Period</th>
                <th className="text-right font-medium py-1 pr-3">Group peak</th>
                <th className="text-left font-medium py-1 pr-3">Portfolio ELCC</th>
                <th className="text-right font-medium py-1 pr-3">Margin credit (gross window)</th>
                <th className="text-right font-medium py-1 pr-3">Margin credit (net-load window)</th>
                <th className="text-right font-medium py-1 pr-3" title={figureHint('expected_shortfall')}>Baseline {figureName('expected_shortfall').toLowerCase()} ({unit})</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {block.periods.map(r => (
                <tr key={r.period} className="border-t border-border/50 align-top"
                    data-testid={`elcc-portfolio-row-${r.period}`}>
                  <td className="py-1 pr-3">{r.period}</td>
                  <td className="py-1 pr-3 text-right">{trim(r.nameplate_mw)} MW</td>
                  <td className="py-1 pr-3" data-testid={`elcc-portfolio-verdict-${r.period}`}>
                    {r.status === 'ok' && r.elcc_mw != null ? (
                      <>
                        {trim(r.elcc_mw)} MW
                        {elccShare(r.elcc_share) && (
                          <span className="text-muted"> ({elccShare(r.elcc_share)})</span>
                        )}
                      </>
                    ) : (
                      <span className="font-sans text-warn">
                        <span className="font-semibold">{PORTFOLIO_PERIOD_LABEL[r.status]}</span>
                        {r.reason ? ` — ${r.reason}` : ''}
                      </span>
                    )}
                  </td>
                  <td className="py-1 pr-3 text-right" data-testid={`elcc-portfolio-gross-${r.period}`}>
                    {r.credit_gross_mw == null ? '—' : `${trim(r.credit_gross_mw)} MW`}
                  </td>
                  <td className="py-1 pr-3 text-right" data-testid={`elcc-portfolio-net-${r.period}`}>
                    {r.credit_net_mw == null ? '—' : `${trim(r.credit_net_mw)} MW`}
                  </td>
                  <td className="py-1 pr-3 text-right">{trim(r.baseline_lole_h)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-[10px] text-muted" data-testid="elcc-portfolio-standards">
        The margin credits this group by its peak-window mean × (1 − q); the
        sampler prices the same group by the firm block that restores its own
        loss-of-load. Two standards, neither a correction of the other.
      </p>
    </div>
  )
}
