// The Guided report entry (UX overhaul S6, findings G4 and G6): one tile per
// category — Investment, Grid plan, Reliability, Operation — so Guided shows
// the whole picture at its own density, not only the reliability study. Each
// tile is a figure when one was computed, else a state in words (ResultState),
// and says where its detail lives. Pure: the hooks are in ChaptersSection.
import { verdictWord } from './verdictWords'
import type { EhStage } from '../../api/simulation'
import { decidingCase, type AssumedCases } from '../results/assumedData'
import type { ResultStateKind } from '../../components/ResultState'
import type { CampusState, GfmSettingsState, GridReadinessCount } from '../../api/campusElectrical'
import type { InvestmentCaseReportPayload, InvestmentCaseStudy, SimulationStatus } from '../../api/types'
import { RESULT_GROUPS, type ResultsGroup, type ResultsTab } from '../results/groups'
import { OUT_OF_DATE_FIGURES_REASON } from '../../components/ResultsOutOfDate'
import { signedMoney } from '../../utils/money'
import { failureLine, runningLine } from '../campusRunProgress'
import { endValueCarries, headlines, costConversion, payloadOf, reportCurrency, studyStale } from '../results/investment/financeModel'
import { blockerOf, couldNotFinish, NEED_TEXT, NEEDS_LEAD } from '../results/investment/investmentCaseNeeds'
import { figureBasis, figureHint, figureName, figureUnit } from '../../utils/figureWords'
import { FROM_EARLIER_SOLVE } from './flow'

export type ChapterId = Exclude<ResultsGroup, 'summary'>

/** Where a tile's detail is: a Results tab, the campus panel, or a Guided step. */
export type ChapterOpen =
  /** `report`: land on the Expert reference-design report, not only the tab.
   *  `section`: the tab's own section; without it Investment lands on Participants. */
  | { panel: 'results'; tab: ResultsTab; section?: string; report?: boolean }
  | { panel: 'campusStudy' | 'campusResults' }
  | { step: 'goal' }

export interface ChapterTile {
  id: ChapterId
  /** The result group's own label (RESULT_GROUPS), so the names match Expert. */
  group: string
  label: string
  /** A plain lead line above the label (UX (31): "What the design is worth" over the ruled NPV name). */
  lead?: string
  /** What the figure is, on hover (owner decision GR04-SHORTFALL-1: the LOLE tag lives here). */
  hint?: string
  /** The figure is the study's, and the project itself is not solved (G5). */
  fromStudy?: boolean
  /** '' unless the state shows a figure (ready / zero / stale). */
  value: string
  unit?: string
  basis?: string
  /** What the figure leaves out, on a line of its own that wraps (the unit never does). */
  caveat?: string
  state: ResultStateKind
  reason?: string
  open: ChapterOpen
  /** A caveat that stands beside the figure, in the warning colour (a cost counted in the wrong currency). */
  warning?: string
  /** The operation tile's control line (GFM-b): the grid-forming settings, and
   *  the re-solve an applied recommendation needs (owner decision 2026-10-15). */
  control?: { text: string; state: ResultStateKind; resolve?: boolean }
}

export interface ChapterInputs {
  investment: { study: InvestmentCaseStudy | null; report: InvestmentCaseReportPayload | null }
  /** `notHub`: the campus route answered that this project has no campus (409). */
  grid: { campus: CampusState | null; notHub: boolean; count?: GridReadinessCount | null
          /** The count is still being read, or its read failed: neither means the checks have not run. */
          countRead?: 'reading' | 'unavailable' | 'read_failed' }
  reliability: { /** The period of a staged plan the hours are for, and all of them (E4-11). */
                 period?: string | null; stages?: EhStage[] | null; worstStage?: EhStage | null
                 /** Whose hours the list of periods shows, on assumed failure data. */
                 stagesNote?: string | null
                 hasResults: boolean; running: boolean; lole: number | null; target: number | null
                 verdict: 'pass' | 'fail' | 'inconclusive' | null
                 /** The project has its own solve; `false` marks the figure as the study's alone (G5). */
                 solved?: boolean
                 /** template-e2e 11: this site type has no reliability verdict. */
                 noVerdict?: boolean
                 /** The review says the study is out of date (N4). */
                 stale?: boolean
                 /** The cause in words when it is out of date because of an app update, not only because of an edit. */
                 corrected?: string | null
                 /** DC-02: a dispatch solve ran since the study, with no edit; the figure stands, so labelled. */
                 earlierSolve?: boolean
                 /** Years the Monte Carlo modelled (`certification.horizon_years`); names the basis line (N10). */
                 horizonYears?: number | null
                 /** A must-stay-on bus behind one feeder holds the verdict back
                  *  (review `summary.feeder_bound`, GK A F6'). */
                 feederBound?: boolean
                 /** The goal is under the run's resolution floor (template-e2e 21). */
                 belowFloor?: boolean
                 /** Set when the critical load studied is below the IT load (review `summary.critical_load_note`, E6-04). */
                 criticalLoadShort?: boolean
                 /** Supply without failure data holds back a reached goal. */
                 noFailureData?: boolean
                 /** Both cases of assumed failure data (ASSUMED-RANGE-1): `lole` alone is the bad one. */
                 assumed?: AssumedCases | null }
  /** `gfm`: the campus GFM settings (null when the project has no campus or no island). */
  /** `noLoad`: a plant with no load (template-e2e 27), whose figure above is its net revenue. */
  operation: {
    status: SimulationStatus | null; gfm?: GfmSettingsState | null; noLoad?: boolean
    /** The optimisation is running (the project run's solve): the tile shows it, never "Not run yet". */
    solving?: boolean
    /** The dispatch is current by the net revenue's rule (`useDispatchRun`); false marks a solved one out of date. */
    current?: boolean
    /** The study's cost above is not established, so no line points at it. */
    noCost?: boolean
    /** Why it is out of date (`useOutOfDateReasons`); an edit when not given. */
    staleReason?: string
  }
}

/** Why a study figure is dimmed (UX review N4): the network was solved or edited after the study. */
export const STALE_TILE_REASON = 'The network changed since the study ran. Run the study again to refresh.'

/** Whether the project itself has an hour-by-hour solve (stale counts: its figures exist). */
export function dispatchSolved(status: SimulationStatus | null | undefined): boolean {
  return !!status && status.dispatch != null && status.dispatch !== 'none' && num(status.objective) != null
}

/** Why the Guided NPV tile shows the pre-tax figure: the one sentence for this cause (UX (32), (ah)). */
export const NO_TAX_PACK_BASIS = 'No tax pack, so the after-tax figure is not established.'
/** A pack is set and tax is still not established: for one of several causes the investment case names. */
export const TAX_NOT_ESTABLISHED_BASIS =
  'The after-tax figure is not established. The investment case says why.'
/** Read from the report itself: a reopened project keeps it, not the run record. */
export const preTaxBasis = (report: InvestmentCaseReportPayload | null | undefined) =>
  report?.sections?.tax?.payload?.tax_pack_id ? TAX_NOT_ESTABLISHED_BASIS : NO_TAX_PACK_BASIS

/** The hover text of a figure marked "From the study" (G5). */
export const FROM_STUDY_HINT =
  'From the study, which ran on the design. The project itself has not been solved yet.'

/** A tile's hover text: what the figure is, then the from-study caveat when it applies. */
export const tileHint = (t: Pick<ChapterTile, 'hint' | 'fromStudy'>): string | undefined =>
  [t.hint, t.fromStudy ? FROM_STUDY_HINT : undefined].filter(Boolean).join(' ') || undefined

const ORDER: ChapterId[] = ['investment', 'grid_plan', 'reliability', 'operation']
const groupLabel = (id: ChapterId) => RESULT_GROUPS.find(g => g.id === id)?.label ?? id
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

/** Stands for a currency the report does not record (`figureWords`, the backend's `figure_words.unit`). */
export const REPORT_CURRENCY = 'report currency'

/** The NPV the investment case established: after tax at the WACC, else (no tax pack) the pre-tax one,
 *  named by `id`; never the after-tax name over a pre-tax number (GK B (73)). */
export function npvFigure(report: NonNullable<ChapterInputs['investment']['report']>):
    { value: number | null; id: 'project_npv' | 'project_npv_pre_tax' } {
  const post = num(report.npv_at_wacc)
  const payload = (report.sections?.project?.payload ?? {}) as Record<string, unknown>
  const pre = num(payload.project_pre_tax_npv)
  return post != null ? { value: post, id: 'project_npv' } : { value: pre, id: pre != null ? 'project_npv_pre_tax' : 'project_npv' }
}

/** FIN-10 (owner): the equity NPV after tax at the cost of equity, shown beside the project NPV when the
 *  cost of equity differs from the WACC, so the more favourable figure is never the only one. Null when the
 *  rates are equal or either is unknown, or when the case did not establish the equity NPV. */
export function equityNpvBeside(report: NonNullable<ChapterInputs['investment']['report']>): number | null {
  // The rates live in the project section's payload (`services/finance/report.py` `_project_payload`).
  const project = payloadOf(report, 'project')
  const coe = num(project.cost_of_equity)
  const wacc = num(project.wacc_nominal)
  if (coe == null || wacc == null || Math.abs(coe - wacc) < 1e-9) return null
  return num(headlines(report).find(h => h.id === 'equity_npv_post_tax')?.value)
}

/** END-VALUE-1 (owner): the NPV without any end value, shown beside `npvFigure`'s, before or after tax as it is.
 *  Null when the case counts no end value or was run before this figure existed. An NPV that is missing because its
 *  end value is leaves this one standing. */
export function npvWithoutEndValue(report: NonNullable<ChapterInputs['investment']['report']>):
    { value: number; id: 'project_npv_no_end_value' | 'project_npv_pre_tax_no_end_value' } | null {
  const payload = payloadOf(report, 'project')
  const npv = npvFigure(report)
  const [post, pre] = [num(payload.project_post_tax_npv_without_end_value), num(payload.project_pre_tax_npv_without_end_value)]
  // Beside an NPV that lacks only its end value, the one the case did establish.
  const after = npv.value != null ? npv.id === 'project_npv' : post != null
  const value = after ? post : pre
  return value == null ? null : { value, id: after ? 'project_npv_no_end_value' : 'project_npv_pre_tax_no_end_value' }
}

/** "Equity NPV, after tax (at cost of equity): −11 m", the line beside the project NPV (FIN-10). */
export const equityNpvLine = (value: number, currency: string): string =>
  `${figureName('equity_npv')}: ${signedMoney(value, currency)}`

function investment({ study, report }: ChapterInputs['investment']): Omit<ChapterTile, 'id' | 'group'> {
  const open: ChapterOpen = { panel: 'results', tab: 'investment', section: 'case' }
  const lead = 'What the design is worth'
  const label = figureName('project_npv')
  if (study?.status === 'running') {
    return { lead, label, value: '', state: 'running', reason: 'The investment case is running.', open }
  }
  // A refusal in plain words (issue 22, S2b): the input it needs, or the run's
  // own reason without its code; never a raw code.
  const blocker = blockerOf(null, study)
  if (blocker) {
    const reason = blocker.kind === 'needs'
      ? blocker.detail ?? `${NEEDS_LEAD} ${blocker.needs.map(n => NEED_TEXT[n].item.charAt(0).toLowerCase() + NEED_TEXT[n].item.slice(1)).join('; ')}.`
      : couldNotFinish('guided', blocker.kind === 'unknown' ? blocker.detail : null, blocker.kind === 'unknown' && !!blocker.internal)
    return { lead, label, value: '', state: 'unavailable', reason, open }
  }
  if (!report) {
    return { lead, label, value: '', state: 'not_run', open,
      reason: 'The investment case has not run. It turns the design’s costs and savings into NPV and IRR.' }
  }
  const { value: figure, id } = npvFigure(report)
  if (figure == null) {
    return { lead, label, value: '', state: 'unavailable', open,
      reason: 'The investment case ran, but its NPV is not established; it says why.' }
  }
  const stale = studyStale(study).stale
  const equity = id === 'project_npv' ? equityNpvBeside(report) : null
  const bare = npvWithoutEndValue(report)
  const currency = reportCurrency(report) ?? REPORT_CURRENCY
  const npvBasis = id === 'project_npv' ? figureBasis('project_npv') : preTaxBasis(report)
  return {
    // Which figure, by which one is established: the after-tax NPV, else (no tax pack) the
    // pre-tax one under its own name (GK B (73)); never the after-tax name over a pre-tax number.
    lead, label: figureName(id),
    value: signedMoney(figure, currency), state: stale ? 'stale' : 'ready', open,
    basis: [npvBasis, bare && `${figureName(bare.id)}: ${signedMoney(bare.value, currency)}`, equity != null && equityNpvLine(equity, currency)]
      .filter(Boolean).join(' · '),
    reason: stale ? 'The inputs or the app’s calculation changed since the case ran.' : undefined,
    warning: costConversion(report)?.warning ?? undefined,
    caveat: endValueCarries(figure, bare?.value),
  }
}

function gridPlan({ campus, notHub, count, countRead }: ChapterInputs['grid']): Omit<ChapterTile, 'id' | 'group'> {
  // Results once there are some; before that, the settings that run the study.
  const open: ChapterOpen = { panel: ((campus?.results?.compliance_invested ?? campus?.results?.compliance)?.length ?? 0) > 0 ? 'campusResults' : 'campusStudy' }
  const label = 'Grid checks'
  if (notHub) {
    return { label, value: '', state: 'not_applicable', open,
      reason: 'This project has no grid-check study.' }
  }
  // A study run in progress, or the last one failed: say the stage, the time and the error.
  const going = runningLine(campus?.run_job)
  if (going) return { label, value: '', state: 'running', reason: going, open }
  const failed = failureLine(campus?.run_job)
  if (failed) return { label, value: '', state: 'unavailable', reason: failed, open }
  // The count is the backend's one grid-readiness count (coherence 07): its after-the-run rows are these checks.
  if (countRead === 'reading') {
    return { label, value: '', state: 'running', open, reason: 'Reading the grid-check results…' }
  }
  const after = count?.after_run
  if (countRead === 'read_failed' || countRead === 'unavailable') {
    // The page's own read failed or was refused (409): the run may be fine.
    return { label, value: '', state: countRead, open, reason: 'The grid-check results could not be read. Try again in a moment.' }
  }
  if (after?.state === 'unreadable') {
    return { label, value: '', state: 'read_failed', open, reason: 'The grid-check results could not be read: run the study again.' }
  }
  if (!after || after.state === 'not_run' || after.pass == null || after.judged == null) {
    return { label, value: '', state: 'not_run', open,
      reason: 'The grid checks (voltage, loading, reactive power) have not run.' }
  }
  const left = [after.without_limit && `${after.without_limit} without a limit`,
    after.not_checked && `${after.not_checked} not checked`].filter(Boolean)
  return {
    label, value: `${after.pass} of ${after.judged}`, open,
    unit: 'checks pass',
    caveat: left.join(' · ') || undefined,
    state: after.state === 'stale' ? 'stale' : 'ready',
    basis: campus?.results?.not_calculated ? 'Grid checks only. Some studies do not support switches yet.'
      : 'Grid checks, with the proposed measures',
    reason: after.state === 'stale' ? 'The network changed since the checks ran.' : undefined,
  }
}

function reliability(r: ChapterInputs['reliability']): Omit<ChapterTile, 'id' | 'group'> {
  const label = figureName('expected_shortfall')
  const hint = figureHint('expected_shortfall')
  if (r.noVerdict) {
    // The Verdict line above says it; the tile keeps its pill and a way to the report.
    return { label, value: '', state: 'not_modelled', open: { panel: 'results', tab: 'adequacy', report: true } }
  }
  if (r.running) {
    return { label, value: '', state: 'running', reason: 'The reliability study is running.',
      open: { panel: 'results', tab: 'adequacy' } }
  }
  if (!r.hasResults) {
    return { label, value: '', state: 'not_run', open: { step: 'goal' },
      reason: 'The reliability study has not run. Set a goal and run it.' }
  }
  const open: ChapterOpen = { panel: 'results', tab: 'adequacy' }
  // No goal, so the study judged nothing: the cause is known and the fix is a step (UX review N13).
  if (r.lole == null && r.target == null) {
    return { label, value: '', state: 'not_modelled', open: { step: 'goal' },
      reason: 'No reliability goal is set, so the study gave no shortfall figure. Set an allowed shortfall in Goal and run it again.' }
  }
  if (r.lole == null) {
    return { label, value: '', state: 'unavailable', open,
      reason: 'The study ran, but its shortfall figure is not established.' }
  }
  const verdict = r.verdict === 'pass' || r.verdict === 'fail' || r.verdict === 'inconclusive'
    ? verdictWord(r.verdict) : null
  // Both cases miss the goal in different periods: the figure is the good case's, so its period is too.
  const period = r.assumed?.missedIn?.[0] ?? r.period
  const basis = r.target == null ? 'No reliability goal set'
    : `${verdict ? `${verdict}: ` : ''}the goal is ${Number(r.target.toPrecision(6))} h/yr${period
      ? ` in every period. This is the ${period} period${r.verdict === 'pass' ? ', the highest' : ', the worst one'}` : ''}`
  // Which engine made the figure (UX review N10): Expert's other panels name theirs.
  const hours = r.horizonYears != null && isFinite(r.horizonYears) && r.horizonYears > 0
    ? Math.round(r.horizonYears * 8760) : null
  const cases = r.assumed ?? null
  const decides = cases && decidingCase(cases)
  const figure = !cases ? String(r.lole) : decides != null ? String(decides)
    : cases.bad == null ? String(cases.good) : `${cases.good.toFixed(1)}–${cases.bad.toFixed(1)}`
  const which = !cases ? '' : cases.verdict === 'pass' ? 'In the bad case. ' : cases.verdict === 'fail' ? 'Even in the good case. '
    : cases.bad == null ? 'Good case only. ' : 'Good to bad case. '
  const sampled = `${which}${basis} · Monte Carlo${hours ? `, ${String(hours).replace(/\B(?=(\d{3})+(?!\d))/g, ' ')} h` : ''}`
    + (r.earlierSolve && !r.stale ? ` · ${FROM_EARLIER_SOLVE}` : '')
  return { label, hint, value: figure, unit: figureUnit('expected_shortfall'), state: r.stale ? 'stale' : 'ready', basis: sampled, open,
    reason: r.stale ? (r.corrected || STALE_TILE_REASON) : undefined, fromStudy: r.solved === false && !r.stale }
}

/** Why a "capacity is needed" verdict will not show in a hub solve (UX review N7). */
export const ISLAND_ROWS_OFF_TAIL = ', and the hub solve is not sized to island (island rows are off)'
export const ISLAND_ROWS_OFF_NOTE =
  'The island rows are off in the solver settings, so the hub solve is not sized to island: the capacity '
  + 'above will not appear in its results until they are turned on.'

/** A search that had no event to run, for example in a data center whose only scenario is ups_bridged. */
export const GFM_NOTHING_CHECKED = 'Nothing was checked: this run has no event these settings can change.'

function control(gfm: GfmSettingsState | null | undefined): ChapterTile['control'] {
  if (!gfm) return undefined
  const rec = gfm.recommendation
  const applied = gfm.applied ?? rec?.applied
  if (applied && !applied.hub_resolve_needed) {
    return { state: 'ready',
      text: 'Grid-forming settings applied; island constraints are off, so the hub solve does not read them.' }
  }
  if (applied?.hub_resolve_needed) {
    return { state: 'stale', resolve: true,
      text: 'Grid-forming settings applied. Re-solve the hub: these settings change its island rows; '
        + 'then run the grid checks again.' }
  }
  if (gfm.state === 'not_run' || !rec) {
    return { state: 'not_run', text: 'Grid-forming settings: no recommendation yet.' }
  }
  if (gfm.state === 'stale') {
    return { state: 'stale', text: 'Grid-forming settings: the grid checks changed; recommend them again.' }
  }
  const leftOut = [rec.hours_why, rec.left_out].map(words => (words ? ` ${words}` : '')).join('')
  if (rec.status === 'nothing_checked') {
    return { state: 'not_applicable', text: `Grid-forming settings: ${GFM_NOTHING_CHECKED.charAt(0).toLowerCase()}${GFM_NOTHING_CHECKED.slice(1)}${leftOut}` }
  }
  const n = Object.keys(rec.settings).length
  const where = (rec.left_out ? ' in every event this search covers' : '') + (rec.hours_limit ? ` ${rec.hours_limit}` : '')
  const text = rec.status === 'recommended'
    ? `recommended for ${n} unit${n === 1 ? '' : 's'}, not applied yet${where && `; they pass${where}`}`
    : rec.status === 'unchanged' ? `the current settings pass with margin${where}`
      : rec.status === 'not_achievable'
        ? `no setting passes: capacity is needed${gfm.island_rows_now === false ? ISLAND_ROWS_OFF_TAIL : ''}`
        : 'the search stopped at its cap; recommend again'
  return { state: 'ready', text: `Grid-forming settings (heuristic screening): ${text}.${leftOut}` }
}

function operation({ status, gfm, noLoad = false, solving = false, current, staleReason, noCost = false }: ChapterInputs['operation']): Omit<ChapterTile, 'id' | 'group'> {
  return { ...dispatch(status, noLoad, solving, current, staleReason, noCost), control: control(gfm) }
}

function dispatch(status: SimulationStatus | null, noLoad: boolean, solving = false, current?: boolean,
  staleReason = OUT_OF_DATE_FIGURES_REASON, noCost = false): Omit<ChapterTile, 'id' | 'group'> {
  const open: ChapterOpen = { panel: 'results', tab: 'dispatch' }
  const label = 'Hour-by-hour operation'
  if (status?.running || solving) {
    return { label, value: '', state: 'running', reason: 'The dispatch is being solved.', open }
  }
  const obj = num(status?.objective)
  if (!status || status.dispatch === 'none' || status.dispatch == null || obj == null) {
    return { label, value: '', state: 'not_run', open,
      reason: noLoad ? 'The hour-by-hour dispatch has not been solved.'
        : 'The hour-by-hour dispatch has not been solved; the reliability study does not solve it.' }
  }
  const stale = status.dispatch === 'stale' || current === false
  return {
    // Not the cost again (UX audit M9): the Results card's cost tile shows it.
    label, value: 'Solved', state: stale ? 'stale' : 'ready', open,
    basis: noLoad ? 'Every modelled hour dispatched; its net revenue is in the figure above'
      : noCost ? 'Every modelled hour dispatched'
      : 'Every modelled hour dispatched; its cost is in the yearly cost above',
    reason: stale ? staleReason : undefined,
  }
}

const BUILD: Record<ChapterId, (i: ChapterInputs) => Omit<ChapterTile, 'id' | 'group'>> = {
  investment: i => investment(i.investment),
  grid_plan: i => gridPlan(i.grid),
  reliability: i => reliability(i.reliability),
  operation: i => operation(i.operation),
}

/** The four tiles, in the category order. */
export function chapterTiles(inputs: ChapterInputs): ChapterTile[] {
  return ORDER.map(id => ({ id, group: groupLabel(id), ...BUILD[id](inputs) }))
}
