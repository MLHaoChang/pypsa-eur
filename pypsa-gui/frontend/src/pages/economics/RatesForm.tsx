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
import { nk } from '../../utils/queryKeys'
import { RATE_WORDS } from './rateWords'

/** A rate stored as a share, in percent at the form's precision ("5.5"); the section-7
 *  summary shows both rates with it, so summary and form never differ. */
export function pct(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? '' : String(Number((v * 100).toFixed(4)))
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
  const makeReal = useMutation({
    mutationFn: () => simulationApi.updateSolverConfig({ annuity_rate_basis: 'real' }), onSuccess,
  })
  const invalid = rate === '' || !Number.isFinite(parseFloat(rate)) || (inflation !== '' && !Number.isFinite(parseFloat(inflation)))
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
          <span>In %. Annualises each overnight cost over its lifetime with the annuity factor r(1+r)^L / ((1+r)^L−1), where r is this rate less inflation; an asset's own rate overrides it. Typical: 5–10 %. A nominal rate needs the inflation rate beside it.</span>
        </label>
        <label className="flex flex-col gap-0.5 text-[10px] text-muted">
          {RATE_WORDS.inflationLp} (%)
          <input type="number" step="0.1" value={inflation} onChange={e => setInflation(e.target.value)} aria-label={`${RATE_WORDS.inflationLp} (%)`}
            className="bg-bg border border-border rounded px-1.5 py-0.5 text-xs font-mono text-text" />
          <span>Makes the discount rate real, (1+nominal)/(1+inflation)−1 (the Fisher relation), for the yearly cost of every investment and the present value between periods. Leave 0 when the discount rate is already real. Typical: 1.5–3 %.</span>
        </label>
      </div>
      <div className="px-3 pb-3 flex items-center gap-2">
        <button type="button" onClick={() => save.mutate()} disabled={!dirty || invalid || save.isPending}
          className="text-xs px-2 py-1 rounded bg-accent text-white disabled:opacity-40">Save rates</button>
        {save.isError && <span role="alert" className="text-[10px] text-danger">Could not save the rates. {reason(save.error)}</span>}
      </div>
      {cfg?.annuity_rate_basis === 'nominal' && (
        <div className="px-3 pb-3 flex flex-col items-start gap-1 text-[10px] text-muted" data-testid="economics-rates-nominal">
          <span>In this project the yearly costs still use the discount rate without taking inflation off. Results stay as they are until you change this and solve again.</span>
          <button type="button" onClick={() => makeReal.mutate()} disabled={makeReal.isPending}
            className="text-xs px-2 py-1 rounded border border-border text-text disabled:opacity-40">Take inflation off the yearly costs</button>
          {makeReal.isError && <span role="alert" className="text-danger">Could not change it. {reason(makeReal.error)}</span>}
        </div>
      )}
    </section>
  )
}
