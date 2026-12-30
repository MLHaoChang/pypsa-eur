// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Results › Capacity expansion › Costs & prices › Products (guided-results 09, R8): what the site makes, in the
// product's own unit, how long its process units ran and what a kg of hydrogen or a tonne of ammonia cost. Every figure
// is READ from `GET /results/process_view`, `GET /results/lcoh` and `GET /results/lcoa` (the report's sources), served
// together as one bound view (`GET /results/displayed/products`, A5.2 S6b); nothing here prices a product. Other
// products show their output only: no read gives their cost per tonne yet.
import { useQuery } from '@tanstack/react-query'
import Kpi from '../../components/Kpi'
import { PageBody, PageSection } from '../../components/PageKit'
import { resultsApi } from '../../api/simulation'
import { displayedResultsApi } from '../../api/displayedResults'
import NotSolved from './NotSolved'
import type { ProcessProduct, ProcessUnit } from '../../api/types'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { fmtTonnage, fmtPrice } from '../../utils/format'
import { idleElectrolysers, idleElectrolysersNote } from '../../utils/idleElectrolysers'
import { unitPrice } from '../../utils/money'
import { productionTiles, productName } from './ProductionTiles'

/** A process unit in the panel's words: "haber_bosch" reads "Haber bosch" (never the engine key). */
const unitWords = (name: string) => { const w = name.replace(/[_-]+/g, ' ').trim(); return w.charAt(0).toUpperCase() + w.slice(1) }
/** The tonnes made in the unit the page speaks: kg for hydrogen, t otherwise. */
const madeIn = (p: ProcessProduct, t: number) => isHydrogen(p) ? `${Math.round(t * 1000).toLocaleString('en-US')} kg` : fmtTonnage(t)
const isHydrogen = (p: ProcessProduct) => /^(h2|hydrogen)$/i.test((p.carrier || p.bus).trim())
const isAmmonia = (p: ProcessProduct) => /^(nh3|ammonia)$/i.test((p.carrier || p.bus).trim())

type Lcoa = Awaited<ReturnType<typeof resultsApi.getLcoa>>

export const NOT_ESTABLISHED = 'Not available: the cost per tonne needs a result this solve does not have.'
/** The hub tile's sentence (`ResultsCard`), saying what the figure sums. */
const LCOA_HINT = 'Levelised cost of the ammonia this design produces, per tonne: its fixed cost, variable cost, '
  + 'electricity and hydrogen at their prices, over the tonnes made.'

/** The cost per tonne of `p` from the lcoa read, or why there is none; null where the read is not about `p` (no
 *  ammonia synthesis makes it). The figure is the server's fleet total, shown only when every synthesis Link makes
 *  it on this bus: a split per bus would be a new figure, so it is never derived here. */
export function costPerTonne(p: ProcessProduct, lcoa: Lcoa | undefined, failed: boolean):
  { value: string } | { reason: string; detail?: string } | null {
  const total = lcoa?.total
  const buses = total?.buses ?? lcoa?.rows?.map(r => r.bus) ?? []
  const mine = buses.includes(p.bus)
  if (failed) return isAmmonia(p) ? { reason: 'The cost of ammonia could not be read. Try again in a moment.' } : null
  if (lcoa?.unavailable_reason) return isAmmonia(p) ? { reason: lcoa.message || 'Not available for an integer solve.' } : null
  // The engine's text names links, buses and frames: it is the tooltip, never the sentence (UX 42).
  if (lcoa?.not_established) {
    return isAmmonia(p) ? { reason: NOT_ESTABLISHED, detail: `The engine could not value: ${lcoa.not_established}.` } : null
  }
  if (!mine) return null
  if (total == null || !Number.isFinite(total.lcoa_eur_per_t)) return { reason: 'The solve made no ammonia, so it has no cost per tonne.' }
  if (buses.length !== 1) return { reason: 'The cost is for the ammonia made on several product buses together, so it is not shown per bus.' }
  // The report's notation (`unitPrice`, as the Energy Hub results card prints it): the same figure, the same rounding.
  return { value: `${unitPrice(total.lcoa_eur_per_t, lcoa?.currency || 'EUR')}/t` }
}

/** The average output over the horizon (tonnes made / weighted hours, the same weighting), in the unit the product is sold in: kg/h for hydrogen, t/d otherwise.
 *  A unit change of two read figures (tonnes made, hours modelled), not a new result. */
export function averageOutput(p: ProcessProduct, hours: number | null | undefined): { value: string; unit: string } | null {
  const t = p.production.t
  if (t == null || !Number.isFinite(t) || hours == null || !Number.isFinite(hours) || hours <= 0) return null
  return isHydrogen(p)
    ? { value: ((t * 1000) / hours).toFixed(1), unit: 'kg/h' }
    : { value: ((t * 24) / hours).toFixed(1), unit: 't/d' }
}

/** Share of the horizon the unit ran (read: running_hours and weighted_hours, the same weighting). */
export function runningShare(u: ProcessUnit): number | null {
  const { running_hours: r, weighted_hours: h } = u
  if (r == null || h == null || !Number.isFinite(r) || !Number.isFinite(h) || h <= 0) return null
  return (100 * r) / h
}

/** The hydrogen cost to two decimals, as the report and the Economics tab print it (a Kpi tile would round it again). */
function CostTile({ testId, kg, multiPeriod }: { testId: string; kg: number; multiPeriod: boolean }) {
  return (
    <div data-testid={testId} className="flex flex-col gap-0.5 rounded border border-border px-3 py-2">
      <span className="text-[11px] text-muted">Hydrogen cost</span>
      <span className="text-sm font-semibold text-text whitespace-nowrap">{fmtPrice(kg, 2, 'kg')}</span>
      <span className="text-[10px] text-muted">
        {multiPeriod ? 'Across all investment periods.' : 'For the modelled year.'}
        {' '}Electrolysers only: annualised fixed cost, variable cost and electricity, per kg H₂ made.
        {' '}As in Economics and the report.
      </span>
    </div>
  )
}

export default function ProductsTab() {
  const project = useUIStore(s => s.currentProject)
  // A5.2 S6b: the process view, the hydrogen cost and the cost of ammonia come from one bound view, read together
  // from one run, and the root carries its binding so a chat ACK proves these figures. Each part's state is bound:
  // a part that could not be read keeps its own "could not be read" words, never "none made".
  const view = useQuery({
    // The app's default retry reads the view again after a 409 `products_run_changed`.
    queryKey: nk(project, 'results', 'displayed', 'products'), queryFn: displayedResultsApi.products,
  })
  const displayed = view.data
  const states = displayed?.binding
  const lcohFailed = states?.lcoh_state === 'unreadable'
  const lcoaFailed = states?.lcoa_state === 'unreadable'
  const lcoa = displayed?.data.lcoa ?? undefined
  const products = displayed?.data.process_view?.products ?? []
  const units = displayed?.data.process_view?.process_units ?? []
  const h2Kg = displayed?.data.lcoh?.total?.lcoh_eur_per_kg_h2
  const idle = h2Kg != null ? idleElectrolysers(displayed?.data.lcoh?.rows ?? []) : []
  const idleNote = idle.length > 0
    && <p data-testid="products-lcoh-idle" className="mt-2 text-[11px] text-muted">{idleElectrolysersNote(idle)}</p>
  const hasH2Product = products.some(isHydrogen)
  // The basis is the server's own: the lcoh total lists `by_period` only on a multi-period solve (never inferred here).
  const multiPeriod = (displayed?.data.lcoh?.total?.by_period?.length ?? 0) > 0
  const bindingMark = displayed
    ? { 'data-result-tab': 'products', 'data-result-binding': JSON.stringify(displayed.binding) }
    : {}

  if (view.isError) {
    // The whole view failed: never "nothing made" or "not solved".
    return <PageBody><p data-testid="products-unavailable" className="text-xs text-muted">
      The products could not be read. Try again in a moment.</p></PageBody>
  }
  if (view.isLoading) return <PageBody><p className="text-xs text-muted">Reading the products…</p></PageBody>
  if (!displayed) return <NotSolved what="Products" why="They need its process units' dispatch." />
  if (states?.process_view_state === 'not_run') {
    // GK B S1, (110) ask 3: a process view not run is served only beside costs not run or unreadable (the server
    // refuses one beside a shown cost, 409). An unreadable cost keeps its own line and the binding mark, never "not solved".
    if (!lcohFailed && !lcoaFailed) return <NotSolved what="Products" why="They need its process units' dispatch." />
    return <PageBody><div data-testid="products-part-unreadable" {...bindingMark} className="flex flex-col gap-1 text-xs text-muted">
      {lcohFailed && <p>The hydrogen cost (LCOH) could not be read. Try again in a moment.</p>}
      {lcoaFailed && <p>The cost of ammonia could not be read. Try again in a moment.</p>}
    </div></PageBody>
  }
  if (states?.process_view_state === 'unreadable') {
    return <PageBody><div {...bindingMark}><p data-testid="products-unavailable" className="text-xs text-muted">
      The process view could not be read. Try again in a moment.</p></div></PageBody>
  }
  if (!products.length && !units.length) {
    return <PageBody><div {...bindingMark}><p data-testid="products-empty" className="text-xs text-muted">
      This solve has no product the site makes.</p></div></PageBody>
  }
  return (
    <PageBody>
      <div data-testid="products-tab" {...bindingMark} className="flex flex-col gap-5">
        {products.map(p => {
          const mine = units.filter(u => u.product_bus === p.bus)
          const out = averageOutput(p, mine.find(u => u.weighted_hours != null)?.weighted_hours)
          const tiles = productionTiles(p)
          const made = tiles.find(t => t.id === 'made')
          const perTonne = isHydrogen(p) ? null : costPerTonne(p, lcoa, lcoaFailed)
          return (
            <PageSection key={p.bus} title={productName(p.carrier || p.bus)} hint="what the site makes">
              <div className="grid gap-2 [grid-template-columns:repeat(auto-fit,minmax(150px,1fr))]">
                {made && (p.production.t != null
                  ? <Kpi testId={`products-${p.bus}-made`} label="Made" value={madeIn(p, p.production.t)} state="ready" basis={made.basis} />
                  : <Kpi testId={`products-${p.bus}-made`} label="Made" value={made.value} state={made.state} reason={made.reason} basis={made.basis} />)}
                {out
                  ? <Kpi testId={`products-${p.bus}-rate`} label="Average output" value={out.value} unit={out.unit} state="ready" basis="whole horizon" />
                  : <Kpi testId={`products-${p.bus}-rate`} label="Average output" value="" state="not_modelled"
                      reason="The solve has no process unit hours for this product." />}
                {mine.map(u => {
                  const share = runningShare(u)
                  return share != null
                    ? <Kpi key={u.name} testId={`products-${u.name}-running`} label={`${unitWords(u.name)} running`} value={share.toFixed(0)} unit="%"
                        state="ready" basis="of the horizon" />
                    : <Kpi key={u.name} testId={`products-${u.name}-running`} label={`${unitWords(u.name)} running`} value="" state="not_modelled"
                        reason="The solve recorded no finite running hours for this unit." />
                })}
                {isHydrogen(p) && (h2Kg != null && Number.isFinite(h2Kg)
                  ? <CostTile testId={`products-${p.bus}-cost`} kg={h2Kg} multiPeriod={multiPeriod} />
                  : <Kpi testId={`products-${p.bus}-cost`} label="Hydrogen cost" value="" state={lcohFailed ? 'read_failed' : 'not_modelled'}
                      reason={lcohFailed
                        ? 'The hydrogen cost (LCOH) could not be read. Try again in a moment.'
                        : 'The solve has no hydrogen produced by an electrolyser, so no cost per kg.'} />)}
                {perTonne && ('value' in perTonne
                  ? <Kpi testId={`products-${p.bus}-cost`} label="Cost of ammonia" value={perTonne.value} state="ready"
                      basis="whole horizon" hint={LCOA_HINT} />
                  : <Kpi testId={`products-${p.bus}-cost`} label="Cost of ammonia" value=""
                      state={lcoaFailed ? 'read_failed' : 'not_modelled'} reason={perTonne.reason} hint={perTonne.detail} />)}
              </div>
              {isHydrogen(p) && idleNote}
              {!isHydrogen(p) && !perTonne && (
                <p data-testid={`products-${p.bus}-no-cost`} className="mt-2 text-[11px] text-muted">
                  No cost per tonne is worked out for this product, so only what the solve made is shown.
                </p>
              )}
            </PageSection>
          )
        })}
        {!hasH2Product && h2Kg != null && Number.isFinite(h2Kg) && (
          <PageSection title="Hydrogen cost" hint="Electrolyser fleet">
            <div className="grid gap-2 [grid-template-columns:repeat(auto-fit,minmax(150px,1fr))]">
              <CostTile testId="products-fleet-cost" kg={h2Kg} multiPeriod={multiPeriod} />
            </div>
            {idleNote}
          </PageSection>
        )}
      </div>
    </PageBody>
  )
}
