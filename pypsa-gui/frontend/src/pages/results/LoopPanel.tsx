import { useState } from 'react'
import { verdictWord } from '../hubDesign/verdictWords'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Repeat, ShieldCheck, Square } from 'lucide-react'
import { MAX_LOOP_SOLVES, resultsApi } from '../../api/simulation'
import type {
  CouplingIteration, CouplingLoopPayload, CouplingLoopRequestBody,
  CouplingMcBlock, McStatus,
} from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { loopStatusWord, NOT_CONFIDENT_KEY } from '../../components/activityWords'
import { useReliabilityGoal } from '../../hooks/useReliabilityGoal'
import { hasTarget, NO_GOAL, ReliabilityGoalSummary, ZERO_TARGET } from '../../components/reliabilityGoal/ReliabilityGoalSummary'
import { useStudyFinishedInvalidation } from '../../hooks/useStudyFinishedInvalidation'
import { nk } from '../../utils/queryKeys'
import { EditedSinceStudyBanner } from './EditedSinceStudyBanner'
import { BatteryNote } from './BatteryNote'
import { SiteAssumedNote, siteTakenText } from './SiteAssumedNote'
import { rowNote, rowSolveWords, SOLVED_AGAIN_HINT } from './solveWords'
import { basisSuffix, type CoptPayload } from './adequacy'
import { blockerMessage, ciRange, trim } from './McPanel'
import { signFirstEuro } from '../../utils/format'
import { figureHint, figureName } from '../../utils/figureWords'
import { REFERENCE_CONDITION_WORDS } from './OperationalGap'
import { LOOP_ABORT_TITLE, LoopDrawing } from './LoopDrawing'
import { CostReasons } from './CostReasons'
import { StepClockNote } from './StepClockNote'
import { LoopNotStarted, notStartedReason, refusedStart, type NotStarted } from './LoopNotStarted'

// ── The adequacy-coupled planning loop (Phase 7, plan §3 / spec §4) ──────────
//
// Solve the LP under an energy cap, run the sequential MC on the PLAN that
// solve produced, retune the cap, re-solve — until the plan meets the user's
// target on the MC's OWN LOLE rather than on the LP proxy's shed energy. The
// two are not the same standard: the LP has perfect foresight over storage and
// no outages at all, so a plan that sheds exactly its cap in the LP can lose
// load for tens of hours in the MC.
//
// Every quantity rendered here comes from the payload. In particular the
// VERDICT is a ready sentence the route composes (spec v1.3 §4) and this panel
// prints verbatim: the unreachable copy names three distinct mechanisms
// because the user's next action differs by which one is operating ([N6]), and
// a frontend paraphrase would be a second, drifting copy of a piece of
// engineering judgement that lives in the engine.
//
// No SVG is drawn on purpose: the study's product is a verdict, a cap and a
// table of iterates, and a chart of at most eight points would be decoration.
// (Were one added: literal hex only. `var(--…)` does not resolve inside SVG
// attributes, a bug this directory has already paid for twice.)

/** Compact euro figure — same ladder FrontierPanel uses for the same axis.
 *  Exported for MarginLoopPanel, which prints the same cost column: two
 *  copies of a rounding ladder drift, and the day they do, one study reads as
 *  two different numbers on one tab. */
export function eur(v: number): string {
  if (!isFinite(v)) return '—'
  const a = Math.abs(v)
  return a >= 1e9 ? signFirstEuro(v, `${(a / 1e9).toFixed(2)}bn`)
    : a >= 1e6 ? signFirstEuro(v, `${(a / 1e6).toFixed(1)}m`)
      : signFirstEuro(v, a.toLocaleString(undefined, { maximumFractionDigits: 0 }))
}

/**
 * Display number: 2 dp above 1, 2 significant figures below, zeros trimmed.
 *
 * ★ TYPED `number`, AND THAT IS LOAD-BEARING. `isFinite(null)` is TRUE in JS
 * — null coerces to 0 — so the guard below waves a null straight through to
 * `.toPrecision(2)`, which throws. Inside a `rows.map` that throw is not one
 * empty cell: React unmounts the whole panel, mid-study, with no partial
 * render. This is why the margin loop has its own non-nullable `lever_value`
 * (see `MarginIteration`) rather than a nullable alias onto `eps_permyriad`.
 */
export function compact(v: number): string {
  if (!isFinite(v)) return '—'
  const s = Math.abs(v) >= 1 ? v.toFixed(2) : v.toPrecision(2)
  return s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s
}

/**
 * A horizon within half a percent of a year reads as annual.
 *
 * Not an exact `=== 1`: `horizon_years` is a weighted sum divided by 8760 and
 * lands on 0.9999… for an ordinary hourly year. An exact test would print the
 * dual echo for a network the user calls "a year", which is precisely the
 * distinction the echo exists NOT to invent.
 */
const ANNUAL_TOL = 0.005

/**
 * ★ [S12] The dual target echo.
 *
 * The user types **h/yr** — the unit every reliability standard is written in
 * (GB's is 3 loss-of-load hours per year) — and the study is measured over
 * whatever horizon the network actually spans. On a representative week those
 * differ by 52x, in the dangerous direction: a "3 h/yr" typed straight onto
 * the wire is a target a 168-hour study meets trivially, and the verdict then
 * certifies a plan against a standard nobody stated.
 *
 * So the panel converts and SHOWS BOTH numbers live, and when no study has
 * reported a horizon length yet it says out loud that it is assuming a year
 * rather than assuming one silently.
 */
export function targetEcho(
  hYr: number, horizonYears: number | null | undefined,
): string {
  const typed = compact(hYr)
  if (horizonYears == null || !isFinite(horizonYears) || horizonYears <= 0) {
    return `${typed} h/yr — nothing has reported this network's horizon length `
      + 'yet, so the loop is ASSUMING one year and will send this number '
      + 'unconverted. Run the COPT screening or a Monte-Carlo study to convert '
      + 'it exactly.'
  }
  if (Math.abs(horizonYears - 1) <= ANNUAL_TOL) {
    return `${typed} h/yr — the modelled horizon is one year, so the standard `
      + 'and the horizon-basis target the loop is measured against are the '
      + 'same number.'
  }
  const hours = Math.round(horizonYears * 8760)
  return `${typed} h/yr = ${compact(hYr * horizonYears)} h / ${hours} h horizon`
}

/**
 * Where the ENTRY field's conversion gets its horizon, in order of what
 * EXISTS on a live network.
 *
 * The MC's own metrics first: it is the engine the target is measured
 * against, so its idea of the horizon is the authoritative one. The COPT
 * second, because it needs no solve at all and is therefore the only source
 * that exists before anything has been run — without the fallback the first
 * loop of a session would convert against nothing.
 *
 * NULL when neither has reported one, never a fabricated 1. A silent "assume
 * a year" is exactly the [S12] failure mode: the caller is expected to say so
 * out loud (see `targetEcho`) rather than quietly convert by 1.
 */
export function entryHorizonYears(
  mc: McStatus | null | undefined,
  copt: CoptPayload | null | undefined,
): number | null {
  // COPT FIRST, and the order is the whole point. `/results/copt` is computed
  // on demand from the LIVE network on every fetch; `/results/mc` serves the
  // last STUDY RECORD, which outlives the network it was computed on. A
  // browser round caught exactly that: a stored 168 h study answered for a
  // live 48 h network, and "3 h/yr" went on the wire as 0.0575 h instead of
  // 0.0164 h — a 3.5x wrong standard, silently, both numbers plausible. For a
  // question about THIS network's horizon the on-demand surface is the
  // authority; the stored study is only for the moment before any COPT has
  // been fetched, where a stale horizon still beats assuming a year.
  const fromCopt = copt?.metrics?.horizon_years
  if (fromCopt != null && isFinite(fromCopt) && fromCopt > 0) return fromCopt
  const fromMc = mc?.result?.metrics?.horizon_years
  if (fromMc != null && isFinite(fromMc) && fromMc > 0) return fromMc
  return null
}

/**
 * One iterate's MC-LOLE, as a RANGE with the basis-carrying unit.
 *
 * A range and never `mean ± half`: the interval the engine reports may be
 * asymmetric, so a half-width belongs to neither bound, and near zero — the
 * all-clear case this loop exists to reach — `±` prints a negative lower
 * bound for a quantity that cannot be negative.
 *
 * A DASH for `mc: null`: an infeasible or failed iterate was never evaluated
 * (evaluating it would score the PREVIOUS plan against this ε), and "0" or a
 * blank cell would both read as a measurement that was never taken.
 *
 * And zero shortfall hours is NOT "0 h": it is "below what these draws can
 * resolve", which is what `resolution_floor_h` says.
 */
export function loleCell(
  mc: CouplingMcBlock | null | undefined,
  unit: string,
  floor: number | null | undefined,
  /** E4-27: `lole_ci` is the range that decided the plan; the estimate stands beside it. */
  decides = false,
): string {
  if (!mc) return '—'
  if (decides && mc.lole_ci) {
    const [low, high] = mc.lole_ci
    return `${trim(mc.lole_hours)} (${high == null ? `above ${trim(low)}` : ciRange([low, high])}) ${unit}`
  }
  if (mc.lole_hours <= 0) {
    if (floor != null && isFinite(floor) && floor > 0) {
      return `< ${trim(floor)} ${unit}`
    }
    return `${trim(mc.lole_hours)} ${unit} — unknown resolution (this horizon `
      + 'carries no positive weight, so the sampler cannot state a floor)'
  }
  return ciRange(mc.lole_ci as [number, number] | null, unit) ?? `${trim(mc.lole_hours)} ${unit}`
}

/** The head of that column. A loop from before E4-27 has no `draws_limit` and still shows a 95 % range. */
export const loleRangeHead = (decides: boolean) => (decides ? '(almost surely)' : '(95% CI)')
export const DECIDING_RANGE_HINT = 'The estimate, and the range that decides: a plan meets the goal when the whole '
  + 'range lies at or below it, and misses it when the whole range lies above. '
  + 'A plan that misses has no upper end: it is settled before rare outages are drawn often enough.'

/**
 * Which LEVER a loop drives, in the words the restore sentence needs.
 *
 * ★ The whole reason this type exists: `restoreSentence` used to hard-code
 * `ens_cap_permyriad` in BOTH branches, and it renders UNCONDITIONALLY —
 * before any run, on both modes, whatever the payload says. On a margin study
 * that sentence told the user to set the energy-cap field, with a MARGIN as
 * its value: a number four orders of magnitude off, in a field that does not
 * hold margins, regardless of the backend verdict sitting two lines below it.
 * The field name is now data, and it comes from the payload's own `lever`.
 */
export interface LeverCopy {
  /** The solver-config field this study writes — VERBATIM from the payload
   *  (`lever` on the margin loop; the cap loop predates the discriminator). */
  field: string
  /** How the certified value is named before a run has produced one. */
  symbol: string
  /** "cap" | "margin". */
  noun: string
  /** The value AS IT MUST BE TYPED into that config field — not as it is
   *  badged. The margin badge reads "135.7%"; the field takes 1.357. */
  format: (v: number) => string
}

/**
 * How a certified lever value is SPELLED for the user to type.
 *
 * ★ NOT `compact`, which is what this used to be. `compact` is the BADGE
 * formatter — two significant figures below 1 — and a certified cap of
 * 0.034728149‱ rendered as `0.035` in a sentence whose entire purpose is to
 * let the user reproduce the study's plan. An ENS cap is a CEILING on
 * unserved energy, so a value rounded UP is a strictly LOOSER standard; a
 * reserve margin is a THRESHOLD on required firm capacity, so a value rounded
 * DOWN is. Either way the number the panel told the user to type bought a
 * cheaper build than the one the study certified, and it disagreed with the
 * backend verdict printed six lines below it.
 *
 * A display number in a table may round. An INSTRUCTION to type a value may
 * not. The backend mirrors this exact expression in
 * `services/adequacy/lever_text.format_lever_value`, and the same table of
 * (value, spelling) pairs is asserted in both languages so neither side can
 * move alone.
 */
export const LEVER_SIGFIGS = 12

export function leverSpelling(v: number): string {
  return String(Number(v.toPrecision(LEVER_SIGFIGS)))
}

/** The energy-cap lever — the loop this module was written for. */
export const CAP_LEVER: LeverCopy = {
  field: 'ens_cap_permyriad', symbol: 'ε*', noun: 'cap', format: leverSpelling,
}

/**
 * ★ [S9] What each restore mode leaves the user holding.
 *
 * The loop mutates the network once per iterate, so SOMETHING has to be
 * re-solved at the end, and which one is a real decision with no safe
 * default-by-omission: "base" hands back the user's own config (and the
 * loop's plan is then only a number they must apply themselves), "final"
 * writes the found value into solver settings and re-solves there.
 *
 * One sentence each, both shown, because the choice is made BEFORE the run
 * and a user cannot pick between two options when only the selected one is
 * described. The base sentence names the exact setting to apply — once a run
 * has produced a value it names the value, and before that it names the
 * symbol. WHICH setting comes from `lever`, never from this file's memory of
 * which loop called it.
 */
export function restoreSentence(
  mode: 'base' | 'final', leverStar: number | null | undefined,
  lever: LeverCopy = CAP_LEVER, needed?: false | null, own?: number | null,
): string {
  const v = leverStar != null && isFinite(leverStar)
    ? lever.format(leverStar) : lever.symbol
  if (mode === 'final') {
    return `Keep the loop's plan: ${lever.symbol} is written into your `
      + `solver settings (${lever.field} = ${v}) and your network is re-solved `
      + 'at that value, so the network you are left holding IS the plan '
      + 'the verdict is about. Applied only on a met verdict, and only if the '
      + 'project was not edited during the run. Anything else leaves your '
      + 'network unchanged.'
  }
  if (needed === false) {
    return 'Leave your settings alone: the study runs on a copy, so your original '
      + 'network is left unchanged. The plan needs no new setting.'
  }
  if (own != null && own === leverStar) {
    return 'Leave your settings alone: the study runs on a copy, so your original '
      + `network is left unchanged. The plan uses the ${lever.noun} you already have; solve the `
      + 'network if you have not done so since you set it.'
  }
  return 'Leave your settings alone: the study runs on a copy, so your original '
    + 'network is left unchanged and does not hold the loop\'s plan. '
    + `To keep that plan, set ${lever.field} = ${v} and re-solve.`
}

/**
 * The restore chip's text when `base_restored` is true (template-e2e 59): the
 * loops solve a private copy, so there is usually nothing to restore
 * (`not_needed (private copy)`), and a `restore="final"` apply is withheld
 * when the project was edited during the run (`withheld (…)`). Any other word
 * is a closing re-solve that ran.
 */
export function restoredWord(
  payload: { restore: 'base' | 'final', base_restore_status?: string | null },
): string {
  const word = payload.base_restore_status ?? ''
  if (word.startsWith('not_needed')) {
    return 'Your network is unchanged: the study ran on a copy.'
  }
  if (word.startsWith('withheld')) {
    return 'Final not applied: your project was edited during the run, so '
      + 'nothing was written or re-solved.'
  }
  return `restored (${payload.restore})`
}

/** The chip when the final re-solve did not put the held plan in place
 *  (`base_restored === false`, only on `restore: 'final'`). The study ran on
 *  a copy, so the user's network holds their own plan, not the last
 *  iterate's (GK A (53) @15a43dfb ask 1). A short status word: the verdict
 *  below says what to do (UX (48), #1463). A known solver condition is put in
 *  plain words, since it says whether to re-run or raise the limit; any other
 *  word, a raised exception included, gets the generic text, never the raw
 *  key. */
export function notHeldWord(payload: { base_restore_status?: string | null }): string {
  const plain = REFERENCE_CONDITION_WORDS[payload.base_restore_status ?? '']
  return `not in place: final re-solve ${plain ?? 'failed'}`
}

/** Status chip colouring — a verdict is not a mood, but it is a signal. */
const STATUS_CLASS: Record<string, string> = {
  running: 'bg-panel border border-border text-muted',
  met: 'bg-accent/10 text-accent',
  // Adequacy loops 04, E4-27: not decided against the goal; never met.
  not_confident: 'bg-warn/10 text-warn',
  unreachable: 'bg-warn/10 text-warn',
  budget_exhausted: 'bg-warn/10 text-warn',
  aborted: 'bg-panel border border-border text-muted',
  failed: 'bg-danger/10 text-danger',
}

export function LoopPanel() {
  const currentProject = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  // The target and the draws are the project's one reliability goal
  // (W3b-R): shown read-only and left out of the request, which the backend
  // fills from the stored goal (the h/yr target on the horizon basis).
  const { target: goalTarget } = useReliabilityGoal()
  const [restore, setRestore] = useState<'base' | 'final'>('base')
  const [blocked, setBlocked] = useState<string | null>(null)
  const [notStarted, setNotStarted] = useState<NotStarted | null>(null)

  const { data } = useQuery({
    queryKey: nk(currentProject, 'results', 'coupling_loop'),
    queryFn: () => resultsApi.getCouplingLoop(),
    // The record's `iterations` list grows between polls ([S6]) — the table
    // below reads straight off the query cache so each landed iterate appears
    // as it lands, rather than after a run that takes tens of minutes.
    refetchInterval: (q) =>
      (q.state.data as CouplingLoopPayload | null)?.status === 'running'
        ? 2000 : false,
  })
  const stored = (data ?? null) as CouplingLoopPayload | null
  useStudyFinishedInvalidation(data === undefined ? undefined : stored?.status ?? null)
  const refused = refusedStart(notStarted, currentProject, stored)
  // An earlier verdict is not this start's.
  const payload = refused ? null : stored
  const running = payload?.status === 'running'

  // Same query keys McPanel and AdequacyTab use, so this reads the cache the
  // tab already populated rather than issuing its own round-trips.
  const { data: mc } = useQuery({
    queryKey: nk(currentProject, 'results', 'mc'),
    queryFn: () => resultsApi.getMc(),
  })
  const { data: copt } = useQuery({
    queryKey: nk(currentProject, 'results', 'copt'),
    queryFn: () => resultsApi.getCopt(),
  })

  // The MC then the COPT (see `entryHorizonYears`), then — only if neither has
  // run in this session — a finished loop's own record, which carries the
  // horizon it was itself measured over. When none of the three has an answer
  // the conversion is the identity and `targetEcho` says so out loud.
  const horizonYears =
    entryHorizonYears(mc as McStatus | null, copt as CoptPayload | null)
    ?? payload?.horizon_years
    ?? null

  // The unit every rendered LOLE carries. From the finished study's own basis
  // when there is one — a payload's numbers must be labelled by the payload —
  // otherwise from whatever horizon the conversion found.
  const unit = basisSuffix(
    payload
      ? { time_basis: payload.basis, horizon_years: payload.horizon_years }
      : { horizon_years: horizonYears },
  )

  const targetValid = hasTarget(goalTarget)

  const run = useMutation({
    mutationFn: () => {
      // Only `restore`, an explicit user choice: the backend fills the target
      // (converted to the horizon basis) and the draws from the stored goal.
      const body: CouplingLoopRequestBody = {
        restore,
      }
      return resultsApi.startCouplingLoop(body)
    },
    onSuccess: () => {
      setBlocked(null)
      setNotStarted(null)
      void qc.invalidateQueries({
        queryKey: nk(currentProject, 'results', 'coupling_loop') })
    },
    // The server's own words: the 409 detail NAMES which of the five mesh
    // members holds the surface, which is the only actionable part of the
    // refusal, and the 422 detail explains a refusal the user can fix.
    onError: (e: unknown) => {
      const reason = notStartedReason(e)
      setNotStarted(reason === null ? null
        : { project: currentProject, reason, earlier: stored?.started_at ?? null })
      setBlocked(reason === null ? blockerMessage(e) : null)
    },
  })

  const abort = useMutation({
    mutationFn: () => resultsApi.abortCouplingLoop(),
    onSuccess: () => void qc.invalidateQueries({
      queryKey: nk(currentProject, 'results', 'coupling_loop') }),
  })

  const rows: CouplingIteration[] = payload?.iterations ?? []
  // E4-27: drawn up to the limit without a decision; the estimate may lie above the goal, and the verdict says it all.
  const decides = payload?.draws_limit != null
  const undecided = payload?.status === 'not_confident' && decides
  const floor = payload?.resolution_floor_h ?? null

  return (
    <section className="border border-border rounded" data-testid="loop-panel">
      <button
        onClick={() => setOpen(o => !o)}
        data-testid="loop-toggle"
        className="w-full flex items-center gap-2 px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted hover:text-accent"
      >
        <Repeat size={11} /> Reliability-targeted planning loop {open ? '▾' : '▸'}
      </button>
      <EditedSinceStudyBanner edited={payload?.edited_since_study} note={payload?.out_of_date_note}
        marksChanged={!!payload?.sites_marked?.length}
        testId="loop-edited" />
      {open && (
        <div className="p-3 flex flex-col gap-3">
          <p className="text-[11px] text-muted">
            Solves the plan under an energy cap, runs the sequential MC on the
            plan that solve produced, and retunes the cap to find the loosest one
            whose plan meets your target on the <strong>MC's own LOLE</strong>{' '}
            rather than on the LP proxy's shed energy. Outages are drawn until the plan is
            clearly below or above the target, starting with the goal's draws at the first look.
            Each iterate is a full capacity expansion plus these draws, so a study
            takes minutes, or hours on a large site; it runs on a copy, so you can
            keep editing the network.
          </p>

          {/* ── the goal (h/yr; the backend puts it on the horizon basis) ── */}
          <ReliabilityGoalSummary testId="loop-goal" items={['target', 'draws']} requireTarget />
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => run.mutate()}
              disabled={running || !targetValid}
              data-testid="loop-run"
              className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent disabled:opacity-50"
              title={blocked ?? (targetValid ? undefined
                : `${goalTarget === 0 ? ZERO_TARGET : NO_GOAL} The allowed shortfall is the standard the `
                  + 'loop searches for a plan against.')}
            >
              Run loop
            </button>
            {running && (
              <button
                onClick={() => abort.mutate()}
                data-testid="loop-abort"
                className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-danger hover:text-danger"
                title={LOOP_ABORT_TITLE}
              >
                <Square size={9} /> Abort
              </button>
            )}
            {running && <LoopDrawing drawing={payload?.drawing} testId="loop-drawing" />}
            {blocked && (
              <span className="text-[10px] text-warn" data-testid="loop-blocked">
                Blocked: {blocked}
              </span>
            )}
            {payload?.error && (
              <span className="text-[10px] text-danger" data-testid="loop-error">
                {payload.error}
              </span>
            )}
          </div>

          {targetValid && (
            <span
              className="text-[10px] text-muted font-mono"
              data-testid="loop-target-echo"
            >
              {targetEcho(goalTarget as number, horizonYears)}
            </span>
          )}

          {/* ── ★ [S9] the restore choice, both modes described ─────────── */}
          <div className="flex flex-col gap-1">
            <label className="text-[10px] text-muted flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                data-testid="loop-restore-toggle"
                checked={restore === 'final'}
                onChange={e => setRestore(e.target.checked ? 'final' : 'base')}
              />
              Leave me holding the loop's plan (restore at ε*)
            </label>
            <div
              className="flex flex-col gap-0.5 text-[10px]"
              data-testid="loop-restore-explain"
            >
              <span className={restore === 'base' ? 'text-text' : 'text-muted'}>
                <span className="font-semibold">base</span>
                {' — '}{restoreSentence('base', payload?.eps_star, CAP_LEVER, payload?.standard_needed, payload?.own_cap)}
              </span>
              <span className={restore === 'final' ? 'text-text' : 'text-muted'}>
                <span className="font-semibold">final</span>
                {' — '}{restoreSentence('final', payload?.eps_star, CAP_LEVER)}
              </span>
            </div>
          </div>

          {/* 204 before any run. "Not run" is a different statement from a
              result of zero — the same discipline the engine-comparison table
              keeps for its own empty cells — so it is said, not implied by an
              empty box. */}
          {refused && <LoopNotStarted reason={refused} testId="loop-not-started" />}
          {!payload && !refused && (
            <p className="text-[10px] text-muted" data-testid="loop-not-run">
              No coupling loop has been run in this session. Nothing below is a
              result of zero: there is no result. A run costs up to{' '}
              {MAX_LOOP_SOLVES} full capacity expansions plus one sampling study
              each, and it runs on a copy of the network.
            </p>
          )}

          {/* ── the verdict ────────────────────────────────────────────── */}
          {payload && (
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={'px-2 py-0.5 rounded text-[10px] font-semibold '
                    + (STATUS_CLASS[payload.status === 'met' && payload.no_failure_data ? 'not_confident' : payload.status]
                      ?? 'bg-panel border border-border')}
                  data-testid="loop-status"
                  data-status={payload.status}
                >
                  {payload.not_decided ? verdictWord('inconclusive') : loopStatusWord(payload.status, !!payload.no_failure_data, payload.unsolved)}{siteTakenText(payload.site_assumed)}{payload.one_unit?.text}
                </span>
                {/* The target the study was actually RUN against, in the
                    study's own basis — the same conversion the entry field
                    did on the way in, legible on the way out. Without it the
                    user cannot check that the standard they typed is the
                    standard that was tested. */}
                <span
                  className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] font-mono"
                  data-testid="loop-target"
                >
                  target {trim(payload.target_lole_h)} {unit}
                </span>
                {payload.eps_star != null && (
                  <span
                    className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] font-mono"
                    data-testid="loop-eps-star"
                  >
                    ε* {compact(payload.eps_star)}‱
                  </span>
                )}
                {/* `confident` is the upper end of the range clearing the target —
                    a DRAWS property, reported and never iterated for. A badge
                    on a false value would certify a claim the study did not
                    make, so it renders only on true. */}
                {payload.confident && !payload.no_failure_data && (
                  <span
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-accent/10 text-accent text-[10px]"
                    data-testid="loop-confident"
                    title="The upper end of the range also meets the target, not only the estimate."
                  >
                    <ShieldCheck size={10} /> confident
                  </span>
                )}
                <span
                  className="text-[10px] text-muted font-mono"
                  data-testid="loop-solves-used"
                >
                  {payload.solves_used} solve{payload.solves_used === 1 ? '' : 's'}
                </span>
                {/* A false here means the final re-solve did not put the
                    verified plan in place: invisible unless it is said. */}
                {!running && <span
                  className={'text-[10px] font-mono '
                    + (payload.base_restored ? 'text-muted' : 'text-danger')}
                  data-testid="loop-restored"
                >
                  {payload.base_restored
                    ? restoredWord(payload)
                    : notHeldWord(payload)}
                </span>}
              </div>
              <BatteryNote batteries={payload.batteries} unit="h" />
              <SiteAssumedNote rows={payload.site_assumed} settled={payload.sites_marked} />
              {payload.status === 'not_confident' && !undecided && !payload.not_decided && (
                <p className="text-[10px] text-warn" data-testid="loop-not-confident-key">
                  {NOT_CONFIDENT_KEY}
                </p>
              )}
              {payload.verdict && (
                <p className="text-[11px] text-text" data-testid="loop-verdict">
                  {payload.verdict}
                </p>
              )}
              {payload.final && (
                <span className="text-[10px] text-muted font-mono" title={figureHint('expected_shortfall')}>
                  Final {figureName('expected_shortfall').toLowerCase()}{' '}
                  <span data-testid="loop-final-lole">
                    {loleCell(payload.final.mc, unit, floor, decides)}
                  </span>
                </span>
              )}
            </div>
          )}

          {payload?.warning && (
            <p
              className="inline-flex items-start gap-1 text-[10px] text-warn border border-warn/40 rounded px-2 py-1"
              data-testid="loop-warning"
            >
              <AlertTriangle size={11} className="mt-[1px] shrink-0" />
              <span>{payload.warning}</span>
            </p>
          )}

          <StepClockNote clock={payload?.clock} testId="loop-step-clock" />

          {/* ── the iterates ───────────────────────────────────────────── */}
          {rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-[10px]" data-testid="loop-iterations">
                <thead className="text-muted">
                  <tr>
                    <th className="text-right font-medium py-1 pr-3">ε ‱</th>
                    <th className="text-left  font-medium py-1 pr-3">Solve</th>
                    <th className="text-left  font-medium py-1 pr-3">Bound by</th>
                    <th className="text-right font-medium py-1 pr-3">Cost</th>
                    <th className="text-left  font-medium py-1 pr-3" title={decides ? DECIDING_RANGE_HINT : figureHint('expected_shortfall')}>{figureName('expected_shortfall')} {loleRangeHead(decides)}</th>
                    <th className="text-left  font-medium py-1">Note</th>
                  </tr>
                </thead>
                <tbody className="font-mono">
                  {rows.map((r, i) => (
                    <tr key={`${i}:${r.eps_permyriad}`}
                        className="border-t border-border/50 align-top"
                        data-testid={`loop-iter-${i}`}>
                      {/* 10,000‱ is all of the demand: the plan without a cap. */}
                      <td className="py-0.5 pr-3 text-right whitespace-nowrap">
                        {r.eps_permyriad >= 10_000 ? 'no cap' : compact(r.eps_permyriad)}
                      </td>
                      <td className="py-0.5 pr-3 font-sans">
                        {rowSolveWords(r, rows[i + 1])}
                      </td>
                      <td className="py-0.5 pr-3 font-sans">{r.binding ?? '—'}</td>
                      <td className="py-0.5 pr-3 text-right"
                          data-testid={`loop-iter-${i}-cost`}>
                        {r.cost_eur != null ? eur(r.cost_eur) : '—'}
                      </td>
                      <td className="py-0.5 pr-3" data-testid={`loop-iter-${i}-lole`}>
                        {loleCell(r.mc, unit, floor, decides)}
                      </td>
                      {/* A plateau iterate's metrics were REUSED, not sampled:
                          the plan hash repeated, so the MC would have been
                          bit-identical. Marking it is the difference between
                          "measured twice" and "measured once". */}
                      <td className="py-0.5 font-sans text-muted"
                          title={r.presolve_off ? SOLVED_AGAIN_HINT : undefined}>
                        {rowNote(r)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <CostReasons rows={rows} testId="loop-cost-reason" />
            </div>
          )}
        </div>
      )}
    </section>
  )
}
