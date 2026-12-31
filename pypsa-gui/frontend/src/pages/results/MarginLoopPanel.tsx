import { useState } from 'react'
import { verdictWord } from '../hubDesign/verdictWords'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Gauge, ShieldCheck, Square } from 'lucide-react'
import { MAX_LOOP_SOLVES, resultsApi } from '../../api/simulation'
import type {
  McStatus, MarginIteration, MarginLoopPayload, MarginLoopRequestBody,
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
import { blockerMessage, trim } from './McPanel'
import { LOOP_ABORT_TITLE, LoopDrawing } from './LoopDrawing'
import { StepClockNote } from './StepClockNote'
import {
  compact, entryHorizonYears, eur, leverSpelling, loleCell, loleRangeHead, DECIDING_RANGE_HINT, restoreSentence,
  notHeldWord,
  restoredWord,
  targetEcho, type LeverCopy,
} from './LoopPanel'
import { LoopNotStarted, notStartedReason, refusedStart, type NotStarted } from './LoopNotStarted'
import { CostReasons } from './CostReasons'

// ── The margin-driven planning loop (Phase 9, margin-loop spec §3) ──────────
//
// The SAME search as LoopPanel's, on the OTHER lever. The backend substitutes
// `x = 1/(1+m)` so `services/adequacy/coupling.py` drives a planning RESERVE MARGIN instead of an energy
// cap, and translates every row back to a margin before storing it.
//
// ★ WHY THIS IS A SIBLING AND NOT A `lever` PROP ON LoopPanel.
//
// The two records are genuinely different shapes, not one shape with a
// discriminator: `eps_permyriad`/`eps0`/`eps_star` against
// `lever_value`/`margin0`/`lever_star`, plus `probe_solves`, `margin_tight`
// and `margin_ceiling`, which have no cap-loop counterpart at all. One
// component over both needs an adapter, and the shortest adapter anyone
// writes is a nullable alias (`eps_permyriad: number | null`) — which is
// precisely the failure spec §3 forbids: `compact()` is typed `number` and
// `isFinite(null)` is TRUE in JS, so the null sails through the guard into
// `.toPrecision(2)`, throws inside `rows.map`, and React unmounts the whole
// panel mid-study. Both panels also mount on the SAME tab at the same time,
// so a shared component would need every `data-testid` parameterised.
//
// What is actually shared is PURE and already exported: the h/yr → horizon
// conversion and its dual echo ([S12]), the LOLE cell with its `< floor`
// all-clear ([N4]), the euro ladder, the number ladder, and — the one that
// mattered — `restoreSentence`, which is now driven by a `LeverCopy` instead
// of hard-coding `ens_cap_permyriad` into a sentence it renders on both modes,
// before any run, whatever the verdict says.

/**
 * ★ The margin lever's restore copy.
 *
 * `format` is NOT the badge's formatter. The badge reads "135.7%"; the config
 * field takes `1.357`, and a sentence that told the user to type a rounded
 * 1.36 would name a margin the study never certified. So the value goes in at
 * the precision the payload carries it, trailing float noise trimmed.
 */
export const MARGIN_LEVER: LeverCopy = {
  // The default field name, used only in the 204 state — the restore choice
  // is made BEFORE the run, so both sentences render with no payload at all.
  // Once a study exists, the panel takes the field from the payload's own
  // `lever` (see `leverCopy`), which is the backend's word, not this file's.
  field: 'reserve_margin',
  symbol: 'm*',
  noun: 'margin',
  format: leverSpelling,
}

/** The restore copy for THIS payload — field name straight off the wire. */
function leverCopy(payload: MarginLoopPayload | null): LeverCopy {
  return payload?.lever
    ? { ...MARGIN_LEVER, field: payload.lever }
    : MARGIN_LEVER
}

/**
 * A margin, in the unit the payload names it in.
 *
 * Margins are FRACTIONS on the wire (`m = 1.357`) and percentages on screen
 * ("135.7%"): 1.357 rendered raw reads as a rounding artefact, and rendered
 * with the cap loop's `‱` it reads as a number four orders of magnitude
 * smaller in a unit this lever does not have. One convention, everywhere this
 * panel prints a margin — the column, the badge, the ceiling.
 *
 * The suffix comes from `lever_unit`, so a backend that renames the unit
 * renames it here without a frontend edit; the ×100 belongs to the "%" it
 * ships with.
 */

/** IEEE 39-bus review, F4: the wire's `binding` on THIS loop is the cap
 *  loop's vocabulary, borrowed so the shared controller's plateau pre-test
 *  (`binding !== 'system_cap'`) keeps working on a lever that has no cap.
 *  Rendered raw it told the user "system_cap" on a study with no energy cap
 *  at all, and "voll" — a price with no role here — when the margin was
 *  slack. The wire keeps its word; the panel says what actually bound. */
export function bindingLabel(binding: string | null | undefined): string {
  if (binding === 'system_cap') return 'reserve margin'
  if (binding === 'voll') return 'not binding'
  return binding ?? '—'
}

export function leverPct(v: number, unit: string): string {
  return `${compact(v * 100)}${unit}`
}

/**
 * The ceiling chip's text (whole-branch review, B2).
 *
 * TWO numbers, and the panel used to show one. `margin_ceiling` is what the
 * FLEET can reach and is null when every extendable is unbounded;
 * `search_ceiling` is where the search actually stops, `min(fleet, the
 * schema's cap)`, and is always a number. On an unbounded fleet the chip read
 * "ceiling unbounded" while the `unreachable` verdict two lines below said
 * "the search goes up to 500%, the largest margin the configuration
 * schema allows". Both true, about different numbers, and contradictory as a
 * pair.
 *
 * So: one number when they agree, both when they do not, and the fleet's
 * "unbounded" never appears without the bound the search stopped at.
 */
export function ceilingLabel(fleet: number | null,
                             search: number | null,
                             unit: string): string {
  if (search == null) {
    // An older payload, before the field existed: the previous text, which
    // is right as far as it goes.
    return `ceiling ${fleet != null ? leverPct(fleet, unit) : 'unbounded'}`
  }
  if (fleet != null && Math.abs(fleet - search) < 1e-12) {
    return `ceiling ${leverPct(fleet, unit)}`
  }
  const left = fleet != null ? leverPct(fleet, unit) : 'unbounded'
  return `fleet ${left} · search stops at ${leverPct(search, unit)}`
}

/** Status chip colouring — the cap loop's ladder, same verdict vocabulary. */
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

export function MarginLoopPanel() {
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
    queryKey: nk(currentProject, 'results', 'margin_loop'),
    queryFn: () => resultsApi.getMarginLoop(),
    // `iterations` GROWS between polls — the table reads straight off the
    // query cache so each landed iterate appears as it lands.
    refetchInterval: (q) =>
      (q.state.data as MarginLoopPayload | null)?.status === 'running'
        ? 2000 : false,
  })
  const stored = (data ?? null) as MarginLoopPayload | null
  useStudyFinishedInvalidation(data === undefined ? undefined : stored?.status ?? null)
  const refused = refusedStart(notStarted, currentProject, stored)
  // An earlier verdict is not this start's.
  const payload = refused ? null : stored
  const running = payload?.status === 'running'

  // The same query keys the rest of the tab uses, so this reads the cache the
  // tab already populated rather than issuing its own round-trips.
  const { data: mc } = useQuery({
    queryKey: nk(currentProject, 'results', 'mc'),
    queryFn: () => resultsApi.getMc(),
  })
  const { data: copt } = useQuery({
    queryKey: nk(currentProject, 'results', 'copt'),
    queryFn: () => resultsApi.getCopt(),
  })

  const horizonYears =
    entryHorizonYears(mc as McStatus | null, copt as CoptPayload | null)
    ?? payload?.horizon_years
    ?? null

  const unit = basisSuffix(
    payload
      ? { time_basis: payload.basis, horizon_years: payload.horizon_years }
      : { horizon_years: horizonYears },
  )
  // The lever's own unit, from the payload — never the cap loop's `‱`.
  const leverUnit = payload?.lever_unit ?? '%'
  const lever = leverCopy(payload)

  const targetValid = hasTarget(goalTarget)

  const run = useMutation({
    mutationFn: () => {
      // No `m0`: the search starts at the project's own margin, or without
      // one, and the request schema refuses to take a start.
      const body: MarginLoopRequestBody = {
        restore,
      }
      return resultsApi.startMarginLoop(body)
    },
    onSuccess: () => {
      setBlocked(null)
      setNotStarted(null)
      void qc.invalidateQueries({
        queryKey: nk(currentProject, 'results', 'margin_loop') })
    },
    // The server's own words: the 409 detail NAMES which of the six mesh
    // members holds the surface, and the 422 detail explains a refusal the
    // user can act on — the unreachable margin ceiling and the unpriceable
    // assets both say which they are.
    onError: (e: unknown) => {
      const reason = notStartedReason(e)
      setNotStarted(reason === null ? null
        : { project: currentProject, reason, earlier: stored?.started_at ?? null })
      setBlocked(reason === null ? blockerMessage(e) : null)
    },
  })

  const abort = useMutation({
    mutationFn: () => resultsApi.abortMarginLoop(),
    onSuccess: () => void qc.invalidateQueries({
      queryKey: nk(currentProject, 'results', 'margin_loop') }),
  })

  // The start is a solved plan like the others, so it is the table's first row.
  const start = payload?.start ?? null
  const rows: MarginIteration[] = [...(start ? [start] : []), ...(payload?.iterations ?? [])]
  const solves = payload ? payload.solves_used + payload.probe_solves : 0
  // E4-27: drawn up to the limit without a decision; the estimate may lie above the goal, and the verdict says it all.
  const decides = payload?.draws_limit != null
  const undecided = payload?.status === 'not_confident' && decides
  const floor = payload?.resolution_floor_h ?? null

  return (
    <section className="border border-border rounded" data-testid="margin-loop-panel">
      <button
        onClick={() => setOpen(o => !o)}
        data-testid="margin-loop-toggle"
        className="w-full flex items-center gap-2 px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted hover:text-accent"
      >
        <Gauge size={11} /> Reliability-targeted reserve margin loop{' '}
        {open ? '▾' : '▸'}
      </button>
      <EditedSinceStudyBanner edited={payload?.edited_since_study} note={payload?.out_of_date_note}
        marksChanged={!!payload?.sites_marked?.length}
        testId="margin-loop-edited" />
      {open && (
        <div className="p-3 flex flex-col gap-3">
          <p className="text-[11px] text-muted">
            The same coupled search as the loop above, driving the{' '}
            <strong>planning reserve margin</strong> instead of an energy cap:
            solve the plan at a margin, run the sequential MC on the plan that
            solve produced, and retune the margin to find the lowest one whose
            plan meets your target on the <strong>MC's own LOLE</strong>. Outages
            are drawn until the plan is clearly below or above the target,
            starting with the goal's draws at the first look. Your
            ENS cap, if you set one, is left in force for every iterate and is
            never rewritten. The search starts at your own margin, or without
            one if you set none.
          </p>

          {/* ── the goal (h/yr; the backend puts it on the horizon basis) ── */}
          <ReliabilityGoalSummary testId="margin-loop-goal" items={['target', 'draws']} requireTarget />
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => run.mutate()}
              disabled={running || !targetValid}
              data-testid="margin-loop-run"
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
                data-testid="margin-loop-abort"
                className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-danger hover:text-danger"
                title={LOOP_ABORT_TITLE}
              >
                <Square size={9} /> Abort
              </button>
            )}
            {running && <LoopDrawing drawing={payload?.drawing} testId="margin-loop-drawing" />}
            {blocked && (
              <span className="text-[10px] text-warn" data-testid="margin-loop-blocked">
                Blocked: {blocked}
              </span>
            )}
            {payload?.error && (
              <span className="text-[10px] text-danger" data-testid="margin-loop-error">
                {payload.error}
              </span>
            )}
          </div>

          {targetValid && (
            <span
              className="text-[10px] text-muted font-mono"
              data-testid="margin-loop-target-echo"
            >
              {targetEcho(goalTarget as number, horizonYears)}
            </span>
          )}

          {/* ── ★ [S9] the restore choice, both modes described ─────────
              The field name is the PAYLOAD's `lever`, not this file's memory
              of which loop it belongs to: this block renders unconditionally,
              on both modes, before any run — which is exactly where a
              hard-coded `ens_cap_permyriad` used to tell a margin user to set
              the energy cap. */}
          <div className="flex flex-col gap-1">
            <label className="text-[10px] text-muted flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                data-testid="margin-loop-restore-toggle"
                checked={restore === 'final'}
                onChange={e => setRestore(e.target.checked ? 'final' : 'base')}
              />
              Leave me holding the loop's plan (restore at m*)
            </label>
            <div
              className="flex flex-col gap-0.5 text-[10px]"
              data-testid="margin-loop-restore-explain"
            >
              <span className={restore === 'base' ? 'text-text' : 'text-muted'}>
                <span className="font-semibold">base</span>
                {' — '}{restoreSentence('base', payload?.lever_star, lever, payload?.standard_needed, payload?.own_margin)}
              </span>
              <span className={restore === 'final' ? 'text-text' : 'text-muted'}>
                <span className="font-semibold">final</span>
                {' — '}{restoreSentence('final', payload?.lever_star, lever)}
              </span>
            </div>
          </div>

          {/* 204 before any run. "Not run" is a different statement from a
              result of zero, so it is said rather than implied. */}
          {refused && <LoopNotStarted reason={refused} testId="margin-loop-not-started" />}
          {!payload && !refused && (
            <p className="text-[10px] text-muted" data-testid="margin-loop-not-run">
              No reserve-margin loop has been run in this session. Nothing below
              is a result of zero: there is no result. A run costs up to{' '}
              {MAX_LOOP_SOLVES + 1} full capacity expansions with a
              sampling study each, and it runs on a copy of the network.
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
                  data-testid="margin-loop-status"
                  data-status={payload.status}
                >
                  {payload.not_decided ? verdictWord('inconclusive') : loopStatusWord(payload.status, !!payload.no_failure_data, payload.unsolved)}{siteTakenText(payload.site_assumed)}{payload.one_unit?.text}
                </span>
                <span
                  className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] font-mono"
                  data-testid="margin-loop-target"
                >
                  target {trim(payload.target_lole_h)} {unit}
                </span>
                {payload.lever_star != null && (
                  <span
                    className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] font-mono"
                    data-testid="margin-loop-lever-star"
                    title="The planning reserve margin the loop found — a fraction of peak demand, shown as a percentage."
                  >
                    m* {leverPct(payload.lever_star, leverUnit)}
                  </span>
                )}
                {/* ★ The search is BOUNDED ABOVE by what the candidate set can
                    physically reach. Without this an `unreachable` verdict
                    reads as "no margin works" rather than "no margin under
                    this ceiling works", which are different next actions. */}
                <span
                  className="px-2 py-0.5 rounded bg-panel border border-border text-[10px] font-mono"
                  data-testid="margin-loop-ceiling"
                  title="The largest margin this candidate set can reach — above it no plan exists with the supply and connections you allow, and the margin is refused by the same preflight the solver runs. The search stops at the smaller of that and the configuration schema's own cap, which is the second number when the two differ."
                >
                  {ceilingLabel(payload.margin_ceiling,
                                payload.search_ceiling ?? null, leverUnit)}
                </span>
                {payload.confident && !payload.no_failure_data && (
                  <span
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-accent/10 text-accent text-[10px]"
                    data-testid="margin-loop-confident"
                    title="The upper end of the range also meets the target, not only the estimate."
                  >
                    <ShieldCheck size={10} /> confident
                  </span>
                )}
                {/* Every solve the run made, the start included. */}
                <span
                  className="text-[10px] text-muted font-mono"
                  data-testid="margin-loop-solves-used"
                >
                  {solves} solve{solves === 1 ? '' : 's'}
                </span>
                {!running && <span
                  className={'text-[10px] font-mono '
                    + (payload.base_restored ? 'text-muted' : 'text-danger')}
                  data-testid="margin-loop-restored"
                >
                  {payload.base_restored
                    ? restoredWord(payload)
                    : notHeldWord(payload)}
                </span>}
              </div>
              <BatteryNote batteries={payload.batteries} unit="h" />
              <SiteAssumedNote rows={payload.site_assumed} settled={payload.sites_marked} />
              {payload.status === 'not_confident' && !undecided && !payload.not_decided && (
                <p className="text-[10px] text-warn" data-testid="margin-loop-not-confident-key">
                  {NOT_CONFIDENT_KEY}
                </p>
              )}
              {payload.verdict && (
                <p className="text-[11px] text-text" data-testid="margin-loop-verdict">
                  {payload.verdict}
                </p>
              )}
              {/* The first margin tried after the start and why: the starting
                  plan already holds `margin_tight`, and at exactly that value
                  nothing moves, so the search steps just past it. */}
              {payload.margin0 != null && (
                <span
                  className="text-[10px] text-muted font-mono"
                  data-testid="margin-loop-start"
                >
                  first margin tried {leverPct(payload.margin0, leverUnit)}
                  {payload.margin_tight != null && (
                    <> (the starting plan already holds{' '}
                      {leverPct(payload.margin_tight, leverUnit)})</>
                  )}
                </span>
              )}
              {payload.final && (
                <span className="text-[10px] text-muted font-mono">
                  final MC-LOLE{' '}
                  <span data-testid="margin-loop-final-lole">
                    {loleCell(payload.final.mc, unit, floor, decides)}
                  </span>
                </span>
              )}
            </div>
          )}

          {payload?.warning && (
            <p
              className="inline-flex items-start gap-1 text-[10px] text-warn border border-warn/40 rounded px-2 py-1"
              data-testid="margin-loop-warning"
            >
              <AlertTriangle size={11} className="mt-[1px] shrink-0" />
              <span>{payload.warning}</span>
            </p>
          )}

          <StepClockNote clock={payload?.clock} testId="margin-loop-step-clock" />

          {/* ── the iterates ───────────────────────────────────────────── */}
          {payload && rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-[10px]" data-testid="margin-loop-iterations">
                <thead className="text-muted">
                  <tr>
                    {/* The header is the payload's own words: this column
                        holds margins, and "ε ‱" would mislabel every cell. */}
                    <th className="text-right font-medium py-1 pr-3">
                      {payload.lever_label} {payload.lever_unit}
                    </th>
                    <th className="text-left  font-medium py-1 pr-3">Solve</th>
                    <th className="text-left  font-medium py-1 pr-3">Bound by</th>
                    <th className="text-right font-medium py-1 pr-3">Cost</th>
                    <th className="text-left  font-medium py-1 pr-3" title={decides ? DECIDING_RANGE_HINT : undefined}>MC-LOLE {loleRangeHead(decides)}</th>
                    <th className="text-left  font-medium py-1">Note</th>
                  </tr>
                </thead>
                <tbody className="font-mono">
                  {rows.map((r, i) => (
                    <tr key={`${i}:${r.lever_value}`}
                        className="border-t border-border/50 align-top"
                        data-testid={`margin-loop-iter-${i}`}>
                      {/* `lever_value` is a NUMBER, always — see
                          MarginIteration. Nothing nullable reaches
                          `leverPct`/`compact` from this row. */}
                      <td className="py-0.5 pr-3 text-right">
                        {r === start && payload.own_margin == null ? 'no margin' : leverPct(r.lever_value, leverUnit)}
                      </td>
                      <td className="py-0.5 pr-3 font-sans">
                        {rowSolveWords(r, rows[i + 1])}
                      </td>
                      <td className="py-0.5 pr-3 font-sans">{bindingLabel(r.binding)}</td>
                      <td className="py-0.5 pr-3 text-right"
                          data-testid={`margin-loop-iter-${i}-cost`}>
                        {r.cost_eur != null ? eur(r.cost_eur) : '—'}
                      </td>
                      <td className="py-0.5 pr-3" data-testid={`margin-loop-iter-${i}-lole`}>
                        {loleCell(r.mc, unit, floor, decides)}
                      </td>
                      <td className="py-0.5 font-sans text-muted"
                          title={r.presolve_off ? SOLVED_AGAIN_HINT : undefined}>
                        {r === start && (
                          <div>Start: {payload.own_margin == null ? 'no margin' : 'your own margin'}</div>
                        )}
                        {rowNote(r)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <CostReasons rows={rows} testId="margin-loop-cost-reason" />
            </div>
          )}
        </div>
      )}
    </section>
  )
}
