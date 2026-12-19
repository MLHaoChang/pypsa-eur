// ── Firm power after a unit trip (DC study chain 20, follow-up (a)) ─────────
// Read from `/results/firm_power`, shown on Results › Summary in both modes,
// next to "Cover the loss of a unit". Per period: how many units the run lets
// trip, the peak, the firm capacity the solve built and the margin left after
// the trip; the loss figures fold below. Then the cost by technology, which
// sums to the model's total cost with its two adjustments shown.
//
// Every reason (a refusal, a figure not recorded) goes through `reasonWords`,
// with a generic sentence for a code it does not know: no server key or
// engine sentence reaches the page. The rule's inputs have no GUI control yet,
// so "off" names no action.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  firmPowerApi, isRefused, type CostSplit, type FirmPowerPayload, type FirmPowerPeriod,
} from '../../api/firmPower'
import { simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { signedMoney } from '../../utils/money'
import { useResultsOutOfDate } from '../../hooks/useResultsOutOfDate'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'
import ResultState from '../../components/ResultState'
import { SkeletonLines } from '../../components/Skeleton'
import { carrierDisplayLabel } from './CarrierFilter'

export const TITLE = 'Firm power after a unit trip'
export const OFF = 'Firm-power rule is off for this run.'
export const UNREADABLE = 'The firm-power result could not be read. Try again in a moment.'
export const NOT_RUN = 'Run the model to see firm power and the cost by technology.'

/** The words for each reason the route can give. */
export const REASONS: Record<string, string> = {
  record_missing: 'This copy of the run did not keep its firm-power figures, so they are not known.',
  cost_split_multi_period: 'The cost by technology is drawn for runs without investment periods, and this run has them.',
  cost_split_refused: 'The cost by technology could not be drawn for this run.',
  not_recorded: 'unknown: the solve did not finish, so this figure was not recorded.',
}
export const GENERIC_REASON = 'This figure is not available for this run.'

export function reasonWords(code: string | null | undefined): string {
  return (code && REASONS[code]) || GENERIC_REASON
}

export function periodName(p: string): string {
  return p === 'ALL' ? 'Whole run' : p
}

/** MW with one decimal; "unknown" when the record does not hold it. */
export function mw(v: number | null | undefined): string {
  return v == null || !Number.isFinite(v) ? 'unknown' : v.toFixed(1)
}

const EUR = 'EUR'
const num = 'py-0.5 pl-2 text-right font-mono tabular-nums'
const head = 'font-normal text-right pl-2'

export default function FirmPowerResult() {
  const project = useUIStore(s => s.currentProject)
  const outOfDate = useResultsOutOfDate()
  const { data: status } = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus })
  const q = useQuery({
    queryKey: nk(project, 'results', 'firm_power'),
    queryFn: firmPowerApi.get,
    retry: false,
    refetchOnWindowFocus: false,
    // No read while a solve runs, nor before that is known: no card from an earlier run.
    enabled: status != null && !status.running,
  })
  if (status?.running) return null
  return (
    <FirmPowerCard payload={q.data} loading={status == null || q.isPending} failed={q.isError} outOfDate={outOfDate} />
  )
}

export function FirmPowerCard({ payload, loading = false, failed = false, outOfDate = false }: {
  payload: FirmPowerPayload | null | undefined; loading?: boolean; failed?: boolean; outOfDate?: boolean
}) {
  let body
  if (loading) body = <SkeletonLines what="Firm power" testId="firm-power-loading" />
  else if (failed) body = <p className="text-[11px] text-warn" data-testid="firm-power-unreadable">{UNREADABLE}</p>
  else if (outOfDate) body = <p className="text-[11px] text-muted" data-testid="firm-power-out-of-date">{OUT_OF_DATE_TEXT}</p>
  else if (payload == null) body = <ResultState state="not_run" reason={NOT_RUN} />
  else body = (<>
    <FirmFacts payload={payload} />
    {/* A body without a split (not this route's shape) reads the generic sentence, never breaks the tab. */}
    {payload.cost_split == null || isRefused(payload.cost_split)
      ? <p className="text-[11px] text-muted" data-testid="firm-power-split-refused">
        {reasonWords(payload.cost_split == null ? null : payload.cost_split.code)}</p>
      : <CostTable split={payload.cost_split} />}
  </>)
  return (
    <section data-testid="summary-firm-power" data-state={outOfDate ? 'stale' : 'fresh'}
      className="rounded-card border border-border bg-bg-2 px-4 py-3 flex flex-col gap-2 min-w-0">
      <h3 className="text-h3 font-semibold text-muted">{TITLE}</h3>
      {body}
    </section>
  )
}

function FirmFacts({ payload }: { payload: FirmPowerPayload }) {
  const [loss, setLoss] = useState(false)
  if (payload.on === false) return <p className="text-[11px] text-muted" data-testid="firm-power-off">{OFF}</p>
  if (payload.on == null || !payload.periods)
    return <p className="text-[11px] text-muted" data-testid="firm-power-unknown">{reasonWords(payload.reason)}</p>
  const periods = payload.periods
  const unrecorded = periods.some(p => p.unknown.length > 0)
  return (
    <div className="flex flex-col gap-1" data-testid="firm-power-facts">
      <p className="text-[11px] text-muted" data-testid="firm-power-lead">
        Units lost (k): {payload.k_setting}
        {payload.availability_target != null && ` · availability target ${(payload.availability_target * 100).toFixed(2)} %`}
        {payload.bess_duration_h != null && ` · batteries credited for ${payload.bess_duration_h} h`}
      </p>
      <table className="w-full text-[11px]" data-testid="firm-power-periods">
        <thead>
          <tr className="text-[9.5px] text-muted text-left">
            <th className="font-normal">Period</th>
            <th className={head}>Units lost (k)</th>
            <th className={head}>Peak (MW)</th>
            <th className={head}>Firm capacity (MW)</th>
            <th className={head}>Margin after trip (MW)</th>
          </tr>
        </thead>
        <tbody>
          {periods.map(p => (
            <tr key={p.period} data-testid={`firm-power-period-${p.period}`}>
              <td className="py-0.5 pr-2 text-text">{periodName(p.period)}</td>
              <td className={num}>{p.k ?? 'unknown'}</td>
              <td className={num}>{mw(p.peak_mw)}</td>
              <td className={num}>{mw(p.solved_firm_mw)}</td>
              <td className={num}>{mw(p.margin_after_trip_mw)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" data-testid="firm-power-loss-fold" aria-expanded={loss} onClick={() => setLoss(o => !o)}
        className="self-start text-[11px] text-muted underline underline-offset-2">
        {loss ? '▾ Hide the loss of the tripped units' : '▸ Loss of the tripped units'}
      </button>
      {loss && <LossTable periods={periods} />}
      {unrecorded && <p className="text-[10.5px] text-muted" data-testid="firm-power-unrecorded">{reasonWords('not_recorded')}</p>}
      <p className="text-[10.5px] text-muted" data-testid="firm-power-basis">
        Firm capacity counts the on-site units that can run on demand and each hourly battery for its duration,
        assuming it starts full. It must cover the peak after the largest units trip. Units the run could build
        but did not still count as able to trip.
      </p>
    </div>
  )
}

function LossTable({ periods }: { periods: FirmPowerPeriod[] }) {
  return (
    <table className="w-full text-[11px]" data-testid="firm-power-loss">
      <thead>
        <tr className="text-[9.5px] text-muted text-left">
          <th className="font-normal">Period</th>
          <th className={head}>Loss assumed (MW)</th>
          <th className={head}>Loss of built units (MW)</th>
          <th className={head}>Forced by unbuilt units (MW)</th>
        </tr>
      </thead>
      <tbody>
        {periods.map(p => (
          <tr key={p.period}>
            <td className="py-0.5 pr-2 text-text">{periodName(p.period)}</td>
            <td className={num}>{mw(p.loss_assumed_mw)}</td>
            <td className={num}>{mw(p.loss_built_mw)}</td>
            <td className={num}>{mw(p.forced_by_unbuilt_mw)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function CostTable({ split }: { split: CostSplit }) {
  const [byAsset, setByAsset] = useState(false)
  const carriers = Object.entries(split.by_carrier).sort((a, b) => b[1].total_eur - a[1].total_eur)
  return (
    <div className="flex flex-col gap-1" data-testid="firm-power-cost">
      <h4 className="text-[11px] font-semibold text-muted">Cost by technology</h4>
      <table className="w-full text-[11px]">
        <thead>
          <tr className="text-[9.5px] text-muted text-left">
            <th className="font-normal">Technology</th>
            <th className={head}>CAPEX</th>
            <th className={head}>OPEX</th>
            <th className={head}>Total</th>
          </tr>
        </thead>
        <tbody>
          {carriers.map(([carrier, c]) => (
            <tr key={carrier} data-testid={`firm-power-cost-${carrier}`}>
              <td className="py-0.5 pr-2 text-text">{carrierDisplayLabel(carrier)}</td>
              <td className={num}>{signedMoney(c.capex_eur, EUR)}</td>
              <td className={num}>{signedMoney(c.opex_eur, EUR)}</td>
              <td className={num}>{signedMoney(c.total_eur, EUR)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[11px] text-muted" data-testid="firm-power-closure">
        Total of the rows: {signedMoney(split.total_eur, EUR)}
        {' · '}cost of existing capacity (not in the model's cost): {signedMoney(split.residual.objective_constant, EUR)}
        {' · '}other terms in the model's cost: {signedMoney(split.residual.unexplained, EUR)}
        {' · '}sums to the model's total cost: {signedMoney(split.objective, EUR)}
      </p>
      <button type="button" data-testid="firm-power-assets-fold" aria-expanded={byAsset} onClick={() => setByAsset(o => !o)}
        className="self-start text-[11px] text-muted underline underline-offset-2">
        {byAsset ? '▾ Hide the cost by asset' : '▸ Cost by asset'}
      </button>
      {byAsset && (
        <table className="w-full table-fixed text-[11px]" data-testid="firm-power-assets">
          <thead>
            <tr className="text-[9.5px] text-muted text-left">
              <th className="font-normal">Asset</th>
              <th className="font-normal pl-2">Technology</th>
              <th className={head}>CAPEX</th>
              <th className={head}>OPEX</th>
              <th className={head}>Total</th>
            </tr>
          </thead>
          <tbody>
            {split.rows.map(r => (
              <tr key={`${r.component}:${r.name}`}>
                <td className="py-0.5 pr-2 text-text break-words">{r.name}</td>
                <td className="py-0.5 pl-2 text-text">{carrierDisplayLabel(r.carrier)}</td>
                <td className={num}>{signedMoney(r.capex_eur, EUR)}</td>
                <td className={num}>{signedMoney(r.opex_eur, EUR)}</td>
                <td className={num}>{signedMoney(r.total_eur, EUR)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
