import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid,
  Tooltip as RTooltip, ReferenceDot, ReferenceLine,
} from 'recharts'
import { AlertTriangle, Activity, Square } from 'lucide-react'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { useStudyFinishedInvalidation } from '../../hooks/useStudyFinishedInvalidation'
import { nk } from '../../utils/queryKeys'
import { EditedSinceStudyBanner } from './EditedSinceStudyBanner'
import { CHART_GRID, downloadCSV, refLine } from './shared'
import { CostReasons } from './CostReasons'
import { csvCost } from './sectionWords'
import { stopWords } from './solveWords'
import { signFirstEuro } from '../../utils/format'

// The cost-vs-availability frontier (spec §5.6, Phase 5) — the trade-off the
// feature is named for, as a CURVE. Phases 1–4 give one point on it.
//
// It lives here on the Lost load tab rather than behind a Scenarios action as
// spec §8.1 suggested. That recommendation predates Phase 4, which shipped
// exactly the multi-solve substrate the spec said did not exist: a worker
// thread with status polling driven from a Results tab. Reusing it keeps one
// pattern instead of two, and this tab already owns the study's two axes —
// the target and what was achieved against it. Easy to move if the curve ever
// becomes the primary workflow, which is the condition §8.1 set.
export interface FrontierPoint {
  cap_mwh: number
  achieved_ens_mwh: number
  /** The same shed on the cost's own basis (present value), for the knee only. */
  ens_on_cost_basis_mwh?: number | null
  achieved_shed_hours: number
  /** Null on a target that solved without an established cost. */
  total_system_cost_eur: number | null
  engine: string
  fidelity: string
}
export interface FrontierRow {
  target_permyriad: number
  status: string
  point: FrontierPoint | null
  binding?: string
  period_basis?: string
  /** Why the plan's full cost is not established: a code, and in words. */
  reason?: string | null
  cost_reason?: string | null
}
export interface FrontierPayload {
  status: string
  /** LC-39: true after a network edit since the study; null while running or without a captured revision. */
  edited_since_study?: boolean | null
  /** The server's reason when it is out of date with no edit; absent otherwise. */
  out_of_date_note?: string | null
  points: FrontierRow[]
  error?: string | null
  warning?: string | null
  knee?: number | null
  /** IEEE 39-bus review, F3: the reserve margin IN FORCE while the sweep
   *  ran. The frontier does not strip it — a margin is a standing standard,
   *  not a swept one — so the curve is cost-vs-ε AT THAT MARGIN and the
   *  panel has to say so. `null` when no margin was set. */
  reserve_margin?: number | null
  voll_eur_per_mwh?: number
  targets_permyriad?: number[]
  /** template-e2e 59: the sweep solves a private copy, so there is no
   *  closing re-solve and the user's network is never touched; the backend
   *  reports True with `not_needed (private copy)`. */
  base_restored?: boolean | null
  /** Phase 12e (shipped-code review, findings 13 and S1): the solver's own
   *  word on the closing re-solve, kept for records written before the
   *  private copy. */
  base_restore_status?: string | null
}

// Literal hex, not a CSS custom property: `var(--…)` does not resolve inside
// an SVG stroke here, which silently renders the curve as a bare scatter —
// the line simply never draws. Every other chart in this directory uses a
// literal for the same reason.
const CURVE = 'var(--color-danger)'   // matches the Lost load tab this panel lives on
const KNEE = 'var(--color-warn)'    // amber, so the economic point reads as distinct

const eur = (v: number) => {
  const a = Math.abs(v)
  return a >= 1e9 ? signFirstEuro(v, `${(a / 1e9).toFixed(2)}bn`)
    : a >= 1e6 ? signFirstEuro(v, `${(a / 1e6).toFixed(1)}m`)
      : signFirstEuro(v, a.toLocaleString(undefined, { maximumFractionDigits: 0 }))
}

/**
 * The economic reading of the curve. `knee` is the index of the step where
 * marginal system cost first exceeds VoLL × marginal ENS avoided. Index 0
 * means even the loosest target swept is already past that point, which is a
 * different statement from "there is a knee in the middle" and is worth
 * saying differently — otherwise a user reads "knee at the first point" as
 * "tighten to here".
 */
/** Only a solve that ended as infeasible shows that no plan meets the target. */
export const noPlanFor = (r: FrontierRow): boolean => /infeasible(?!_or_unbounded)/.test(r.status.toLowerCase())

/** Why a target has no figures. */
export function noPointReason(r: FrontierRow): string {
  const why = r.cost_reason ?? r.reason
  if (noPlanFor(r)) return 'no plan with the supply you allow meets this target'
  if (r.status === 'cost_not_established') return `a plan was found, but not its full cost${why ? `: ${why}` : ''}`
  if (r.status === 'no_report') return 'a plan was found, but its report is missing'
  const stopped = stopWords(r.status)
  if (stopped) return `no result: the solve ${stopped}`
  if (r.status.includes('infeasible_or_unbounded')) {
    return 'not solved: the solver found no plan, and did not prove that none exists'
  }
  return `not solved (${r.status.replace(/_/g, ' ')}), so it is open whether a plan meets this target`
}

/** Whether NO swept target changed the plan's shed energy — the shape a
 *  frontier takes when a standing reserve margin already covers every ε in
 *  the range (IEEE 39-bus review, F3). Measured there: three targets, one
 *  cost, ENS 0 throughout. */
export function curveIsFlat(rows: FrontierRow[]): boolean {
  const ok = rows.filter(r => r.status === 'ok' && r.point)
  if (ok.length < 2) return false
  return ok.every((r, i) => i === 0
    || (ok[i - 1].point!.achieved_ens_mwh - r.point!.achieved_ens_mwh) <= 0)
}

export function kneeMessage(
  knee: number | null | undefined, rows: FrontierRow[], voll: number | undefined,
  reserveMargin?: number | null,
): string | null {
  const ok = rows.filter(r => r.status === 'ok' && r.point)
  if (knee == null || ok.length < 2 || !voll) {
    if (ok.length < 2) return null
    if (rows.some(r => !r.point && !noPlanFor(r))) {
      return 'No economic knee among the targets with a result. The targets without a result may hide one.'
    }
    // F3: a flat curve is not "every step still buys more than it costs" —
    // no step bought anything, and tighter targets cannot change that. Say
    // which standard is already doing the work when one is in force.
    if (curveIsFlat(rows)) {
      return 'The curve is flat — no swept target changed the plan, so there '
        + 'is no knee to find and tighter targets will not produce one. '
        + (reserveMargin != null
          ? `The ${(reserveMargin * 100).toFixed(1)} % reserve margin in force `
            + 'already covers every target swept here: this is cost vs ε AT '
            + 'that margin, and the margin is the standard shaping the plan.'
          : 'The plan already meets every target swept here.')
    }
    return 'No economic knee inside the swept range — every step still buys more '
      + 'avoided-shed value than it costs. Sweep tighter targets to find one.'
  }
  // An ok row has a cost; one without is `cost_not_established`.
  const a = ok[knee].point!, b = ok[knee + 1]?.point
  if (!b) return null
  const dCost = b.total_system_cost_eur! - a.total_system_cost_eur!
  const dEns = (a.ens_on_cost_basis_mwh ?? a.achieved_ens_mwh)
    - (b.ens_on_cost_basis_mwh ?? b.achieved_ens_mwh)
  const perMwh = dEns > 0 ? dCost / dEns : NaN
  const rate = isFinite(perMwh)
    ? `${eur(perMwh)}/MWh avoided against a VoLL of ${eur(voll)}/MWh`
    : ''
  return knee === 0
    ? `Every step in this range costs more than the energy it saves — ${rate}. `
      + 'The loosest target swept is already past the economic optimum; sweep '
      + 'looser targets to find it.'
    : `Economic knee at ${ok[knee].target_permyriad}‱: tightening beyond it costs ${rate}.`
}

export function FrontierPanel({ goalMwh }: {
  /** The unserved-energy cap the last solve applied, drawn as the goal. */
  goalMwh?: number | null
} = {}) {
  const currentProject = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)

  const { data } = useQuery({
    queryKey: nk(currentProject, 'results', 'frontier'),
    queryFn: () => resultsApi.getFrontier(),
    refetchInterval: (q) =>
      (q.state.data as FrontierPayload | null)?.status === 'running' ? 2000 : false,
  })
  const payload = (data ?? null) as FrontierPayload | null
  const running = payload?.status === 'running'
  useStudyFinishedInvalidation(data === undefined ? undefined : payload?.status ?? null)

  const run = useMutation({
    mutationFn: () => resultsApi.startFrontier(),
    onSuccess: () => qc.invalidateQueries({
      queryKey: nk(currentProject, 'results', 'frontier') }),
  })

  const abort = useMutation({
    mutationFn: () => resultsApi.abortFrontier(),
    onSuccess: () => void qc.invalidateQueries({
      queryKey: nk(currentProject, 'results', 'frontier') }),
  })

  const rows = payload?.points ?? []
  const chart = useMemo(
    () => rows.filter(r => r.status === 'ok' && r.point).map(r => ({
      ens: r.point!.achieved_ens_mwh,
      cost: r.point!.total_system_cost_eur!,
      target: r.target_permyriad,
    })),
    [rows],
  )
  const okRows = rows.filter(r => r.status === 'ok' && r.point)
  const noPlan = rows.filter(noPlanFor)
  // A stopped or unproven solve gives no answer. A plan with missing cost or report still answers the target.
  const unsolved = rows.filter(r => r.status !== 'ok' && r.status !== 'cost_not_established'
    && r.status !== 'no_report' && !noPlanFor(r))
  const knee = payload?.knee
  const kneePt = knee != null && okRows[knee]?.point
    ? { ens: okRows[knee].point!.achieved_ens_mwh,
        cost: okRows[knee].point!.total_system_cost_eur! }
    : null

  const exportCsv = () => downloadCSV(
    'cost-vs-availability.csv',
    ['target_permyriad', 'status', 'cap_mwh', 'achieved_ens_mwh',
     'achieved_shed_hours', 'total_system_cost_eur_excl_shed', 'binding',
     'engine', 'fidelity'],
    rows.map(r => [r.target_permyriad, r.status, r.point?.cap_mwh ?? '',
      r.point?.achieved_ens_mwh ?? '', r.point?.achieved_shed_hours ?? '',
      csvCost(r.point?.total_system_cost_eur, r.cost_reason), r.binding ?? '',
      r.point?.engine ?? '', r.point?.fidelity ?? '']),
  )

  return (
    <section className="border border-border rounded" data-testid="frontier-panel">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center gap-2 px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted hover:text-accent"
      >
        <Activity size={11} /> Cost vs availability {open ? '▾' : '▸'}
      </button>
      <EditedSinceStudyBanner edited={payload?.edited_since_study} note={payload?.out_of_date_note} testId="frontier-edited" />
      {open && (
        <div className="p-3 flex flex-col gap-3">
          <p className="text-[11px] text-muted">
            Sweeps the reliability target and re-solves at each value, so capacity
            expansion re-optimises for every standard. The cost axis is total system
            cost <strong>excluding</strong> shed cost — including it would put the
            x-axis inside the y-axis. One full solve per point.
          </p>
          <div className="flex items-center gap-2">
            <button
              onClick={() => run.mutate()} disabled={running}
              className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent disabled:opacity-50"
            >
              {running ? 'Studying…' : 'Run study'}
            </button>
            {running && (
              <button
                onClick={() => abort.mutate()}
                data-testid="frontier-abort"
                className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-danger hover:text-danger"
                title="Stops between targets — the solve already in flight finishes, the points swept so far are kept. Your network is not touched."
              >
                <Square size={9} /> Abort
              </button>
            )}
            {payload?.status === 'aborted' && (
              <span className="text-[10px] text-warn" data-testid="frontier-aborted">
                Stopped — these are the targets swept before you aborted, not
                the whole frontier. The knee is the knee of what was swept.
              </span>
            )}
            {rows.length > 0 && (
              <button onClick={exportCsv}
                className="px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent">
                CSV
              </button>
            )}
            {payload?.error && (
              <span className="text-[10px] text-danger">{payload.error}</span>
            )}
          </div>

          {payload?.warning && (
            <p className="inline-flex items-start gap-1 text-[10px] text-warn border border-warn/40 rounded px-2 py-1">
              <AlertTriangle size={11} className="mt-[1px] shrink-0" />
              <span>{payload.warning}</span>
            </p>
          )}

          {chart.length > 1 && (
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chart} margin={{ top: 18, right: 12, bottom: 24, left: 8 }}>
                  <CartesianGrid {...CHART_GRID} />
                  <XAxis dataKey="ens" type="number" tick={{ fontSize: 10 }}
                    label={{ value: 'Unserved energy (MWh)', position: 'insideBottom',
                             offset: -14, style: { fontSize: 10 } }} />
                  {/* Fitted domain, not zero-based. The interesting spread on a
                      frontier is small in relative terms — a few percent of total
                      system cost — so a zero-based axis renders the curve as a
                      flat row of dots and hides the very curvature and knee the
                      study exists to show. A truncated axis does exaggerate
                      differences, which is why the ticks carry absolute euro
                      values rather than an index. */}
                  <YAxis tick={{ fontSize: 10 }} tickFormatter={(v: number) => eur(v)}
                    domain={['auto', 'auto']} width={70} />
                  <RTooltip
                    formatter={(v: number, n: string) =>
                      n === 'cost' ? [eur(v), 'System cost (excl. shed)'] : [v, n]}
                    labelFormatter={(v: number) => `${v.toFixed(2)} MWh unserved`}
                    contentStyle={{ fontSize: 11 }} />
                  <Line type="monotone" dataKey="cost" stroke={CURVE}
                    dot={{ r: 3 }} isAnimationActive={false} />
                  {goalMwh != null && Number.isFinite(goalMwh) && (
                    <ReferenceLine {...refLine('target', 'goal', goalMwh, 'MWh', 'x')} />
                  )}
                  {kneePt && (
                    <ReferenceDot x={kneePt.ens} y={kneePt.cost} r={5}
                      fill={KNEE} stroke="none" />
                  )}
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}

          {okRows.length > 0 && (
            <p className="text-[10px] text-muted">
              {kneeMessage(knee, rows, payload?.voll_eur_per_mwh, payload?.reserve_margin)}
            </p>
          )}

          {rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-[10px]">
                <thead className="text-muted">
                  <tr>
                    <th className="text-left font-medium py-1">Target ‱</th>
                    <th className="text-right font-medium">ENS (MWh)</th>
                    <th className="text-right font-medium">Shed-hours</th>
                    <th className="text-right font-medium">Cost (excl. shed)</th>
                    <th className="text-left font-medium pl-3">Bound by</th>
                  </tr>
                </thead>
                <tbody className="font-mono">
                  {rows.map(r => (
                    <tr key={r.target_permyriad} className="border-t border-border/50">
                      <td className="py-0.5">{r.target_permyriad}</td>
                      {r.point ? (
                        <>
                          <td className="text-right">{r.point.achieved_ens_mwh.toFixed(2)}</td>
                          <td className="text-right">{r.point.achieved_shed_hours.toFixed(1)}</td>
                          <td className={`text-right ${r.point.total_system_cost_eur == null ? 'font-sans text-warn' : ''}`}>
                            {r.point.total_system_cost_eur == null ? 'not established' : eur(r.point.total_system_cost_eur)}
                          </td>
                          <td className="pl-3 font-sans">{r.binding ?? '—'}</td>
                        </>
                      ) : (
                        <td colSpan={4} className="pl-3 font-sans text-warn">
                          {noPointReason(r)}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
              {/* A row without a point says its reason itself. */}
              <CostReasons rows={rows.filter(r => r.point)} testId="frontier-cost-reason" />
            </div>
          )}

          {noPlan.length > 0 && okRows.length > 0 && (
            <p className="text-[10px] text-muted">
              No plan with the supply you allow meets {noPlan.length} of these targets. They are shown
              as such rather than interpolated over: that is a real answer.
            </p>
          )}

          {unsolved.length > 0 && (
            <p className="text-[10px] text-muted">
              {unsolved.length} target{unsolved.length > 1 ? 's have' : ' has'} no result. That says
              nothing about whether a plan can meet {unsolved.length > 1 ? 'them' : 'it'}.
              {unsolved.some(r => stopWords(r.status))
                && ' Raise or remove the limit in the solver settings and run the cost curve again.'}
            </p>
          )}
        </div>
      )}
    </section>
  )
}
