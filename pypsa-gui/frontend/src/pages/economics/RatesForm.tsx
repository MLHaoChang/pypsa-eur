// Economics in Expert, Basis tab (plan 2026-10-14-economics-in-expert.md):
// the discount and inflation rates. They live in the solver config, which
// Solver Settings also edits; this form reads and writes the same query
// (`nk(project, 'solverConfig')`), so both always show the same value, and
// it sends only these two fields (the route merges a partial config).
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { formatApiDetail } from '../../api/client'
import { simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { INFLATION_FIELD } from '../../layout/flowNavigation'
import { nk } from '../../utils/queryKeys'
import { RATE_WORDS } from './rateWords'

/** A rate stored as a share, in percent at the form's precision ("5.5"); the section-7
 *  summary shows both rates with it, so summary and form never differ. */
export function pct(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? '' : String(Number((v * 100).toFixed(4)))
}

/** The rate the sizing charges (`periodized_costs.real_rate`); null when the two leave no usable one. */
function realRate(nominal: number, inflation: number): number | null {
  const real = (1 + nominal) / (1 + inflation) - 1
  return Number.isFinite(real) && inflation > -1 && real >= 0 ? real : null
}

/** Why the server refused: a rate and an inflation that leave no usable real rate are named there. */
function reason(err: unknown): string {
  return formatApiDetail((err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail, '')
}

export default function RatesForm() {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const { data: cfg } = useQuery({ queryKey: nk(project, 'solverConfig'), queryFn: simulationApi.getSolverConfig })
  const [rate, setRate] = useState('')
  const [inflation, setInflation] = useState('')
  useEffect(() => {
    setRate(pct(cfg?.discount_rate))
    setInflation(pct(cfg?.inflation_rate))
  }, [cfg?.discount_rate, cfg?.inflation_rate])

  const onSuccess = () => {
    qc.invalidateQueries({ queryKey: nk(project, 'solverConfig') })
    qc.invalidateQueries({ queryKey: nk(project, 'assetCosts') })
  }
  const save = useMutation({
    mutationFn: () => simulationApi.updateSolverConfig({
      discount_rate: parseFloat(rate) / 100, inflation_rate: inflation === '' ? 0 : parseFloat(inflation) / 100,
    }),
    onSuccess,
  })
  // A project from before REAL-RATE-1 with an inflation: its yearly costs left the inflation out.
  const oldWay = cfg?.annuity_rate_basis === 'nominal' && (cfg.inflation_rate ?? 0) > 0
  const makeReal = useMutation({
    mutationFn: () => simulationApi.updateSolverConfig({ annuity_rate_basis: 'real' }), onSuccess,
  })
  const invalid = rate === '' || !Number.isFinite(parseFloat(rate)) || (inflation !== '' && !Number.isFinite(parseFloat(inflation)))
  const used = realRate(parseFloat(rate) / 100, cfg?.annuity_rate_basis === 'nominal' || inflation === '' ? 0 : parseFloat(inflation) / 100)
  const dirty = rate !== pct(cfg?.discount_rate) || inflation !== pct(cfg?.inflation_rate)

  return (
    <section className="border border-border rounded" data-testid="economics-rates">
      <div className="px-3 py-1.5 border-b border-border bg-panel text-[10px] font-semibold uppercase tracking-wide text-muted">
        Rates
      </div>
      <div className="grid grid-cols-2 gap-3 p-3 max-w-md">
        <label className="flex flex-col gap-0.5 text-[10px] text-muted">
          {RATE_WORDS.lp}
          <input type="number" step="0.1" value={rate} onChange={e => setRate(e.target.value)} aria-label={RATE_WORDS.lp}
            className="bg-bg border border-border rounded px-1.5 py-0.5 text-xs font-mono text-text" />
          <span>In %, with price rises included (nominal). {oldWay ? 'This project sizes with this rate as it is, see the note below.' : 'Sizing takes the inflation rate out: (1 + discount rate) / (1 + inflation) − 1. For a rate that is already real, set inflation to 0 %.'} It turns each overnight cost into a yearly cost over the lifetime; an asset's own rate overrides it. Typical: 5–10 %.{used != null && ` Sizing uses ${(used * 100).toFixed(2)} %.`}</span>
        </label>
        <label className="flex flex-col gap-0.5 text-[10px] text-muted" data-field={INFLATION_FIELD}>
          {RATE_WORDS.inflationLp} (%)
          <input type="number" step="0.1" value={inflation} onChange={e => setInflation(e.target.value)} aria-label={`${RATE_WORDS.inflationLp} (%)`}
            className="bg-bg border border-border rounded px-1.5 py-0.5 text-xs font-mono text-text" />
          <span>{oldWay ? 'Used only for the weight of each investment period, see the note below.' : 'Takes price rises out of the discount rate, for the yearly cost of every investment and for the weight of each investment period. 0 % means the discount rate is already real.'} Typical: 1.5–3 %.</span>
        </label>
      </div>
      <div className="px-3 pb-3 flex items-center gap-2">
        <button type="button" onClick={() => save.mutate()} disabled={!dirty || invalid || save.isPending}
          className="text-xs px-2 py-1 rounded bg-accent text-white disabled:opacity-40">Save rates</button>
        {save.isError && <span role="alert" className="text-[10px] text-danger">Could not save the rates. {reason(save.error)}</span>}
      </div>
      {oldWay && (
        <div className="px-3 pb-3 flex flex-col items-start gap-1 text-[10px] text-muted" data-testid="economics-rates-nominal">
          <span>An app update changed how sizing counts inflation. This project still sizes without taking inflation out of the discount rate, so the yearly cost of each investment comes out higher than with the new way. To change that, use the button, then solve again. You cannot switch back.</span>
          <button type="button" onClick={() => makeReal.mutate()} disabled={makeReal.isPending}
            className="text-xs px-2 py-1 rounded border border-border text-text disabled:opacity-40">Take inflation out of the yearly costs</button>
          {makeReal.isError && <span role="alert" className="text-danger">Could not change it. {reason(makeReal.error)}</span>}
        </div>
      )}
    </section>
  )
}
