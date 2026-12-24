import { useMemo } from 'react'
import ResultState from '../../components/ResultState'
import { useQuery } from '@tanstack/react-query'
import { displayedResultsApi } from '../../api/displayedResults'
import { networkApi } from '../../api/network'
import type { Carrier } from '../../api/types'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { KPI } from './shared'
import { useResultsFilter } from './filterContext'
import NotSolved from './NotSolved'
import { NOT_RECORDED_KPI, NotRecordedDash, NotRecordedNote } from './NotRecorded'
import { failedReadState } from '../../components/ResultState'

// ── Emissions tab ───────────────────────────────────────────────────────────
// Surfaces PyPSA's CO₂ totals from LP dispatch × per-carrier intensity /
// efficiency. Three sections:
//   1. KPI strip — total tCO₂ for the active scope, cap shadow prices.
//   2. Per-carrier breakdown table — tCO₂ + share %.
//   3. Per-generator breakdown — energy × intensity → tCO₂.
//
// Multi-period: the backend emits `by_period[]` and applies snapshot ×
// investment_period_weightings.years scaling. When a single period is
// selected via the global Results filter, we slice to that period's row
// from `by_period`; with "Aggregated" the horizon totals are shown.
//
// CO₂ caps: every active `primary_energy + co2_emissions` global constraint
// shows up in `caps[]`. Horizon-wide caps display a single shadow-price KPI
// at the top; per-period caps render in a dedicated table beneath.

/** The CO₂ limit goal's rows read "CO₂ limit" (DC review 02); any other cap keeps its constraint name. */
export const CO2_LIMIT_CAP = 'CO₂ limit'
/** A goal row whose tonnes the solve did not count says so, not a bare dash (UX 30). */
export const NOT_REPORTED = 'Not reported'
const capName = (c: { name: string; goal?: boolean }) => (c.goal ? CO2_LIMIT_CAP : c.name)

export default function Emissions() {
  const currentProject = useUIStore(s => s.currentProject)
  // A5.2: the bound view, so a chat navigation can prove the figures shown.
  const { data: displayed, isError, error: readError } = useQuery({
    queryKey: nk(currentProject, 'results', 'displayed', 'emissions'),
    queryFn: displayedResultsApi.emissions,
  })
  const emissions = displayed?.data
  // Carrier intensities — used only to distinguish "genuinely clean" from
  // "nobody told the model what this fuel emits" when the total is 0.
  const { data: carriers = [] } = useQuery({
    queryKey: nk(currentProject, 'carriers'),
    queryFn: networkApi.getCarriers,
    staleTime: 60_000,
  })

  const filter = useResultsFilter()
  const selectedPeriod = filter.selectedPeriod

  // Pick the active scope's data: either the selected period's slice, or
  // the horizon totals. Falls back to horizon when the requested period
  // wasn't found (e.g. the user picked a period not in the solved set).
  const view = useMemo(() => {
    if (!emissions) return null
    const periodEntry = selectedPeriod != null
      ? emissions.by_period.find(p => p.period === selectedPeriod
                                    || String(p.period) === String(selectedPeriod))
      : undefined
    if (periodEntry) {
      return {
        scope: 'period' as const,
        period: periodEntry.period,
        total_tCO2: periodEntry.total_tCO2,
        by_carrier: periodEntry.by_carrier,
        by_generator: periodEntry.by_generator,
      }
    }
    return {
      scope: 'horizon' as const,
      period: null,
      total_tCO2: emissions.total_tCO2,
      by_carrier: emissions.by_carrier,
      by_generator: emissions.by_generator,
    }
  }, [emissions, selectedPeriod])

  // Cap relevant to the current scope. For horizon view: horizon-wide caps.
  // For period view: the cap matching the selected period (if any).
  const scopeCaps = useMemo(() => {
    if (!emissions) return []
    if (!view) return []
    if (view.scope === 'horizon') {
      return emissions.caps.filter(c => c.scope === 'horizon')
    }
    return emissions.caps.filter(c =>
      c.scope === 'period' && c.investment_period === view.period,
    )
  }, [emissions, view])

  // A failed read is not "not run yet" (rulings ai, aa): the error toast says why.
  if (isError) {
    return (
      <div className="p-6" data-testid="emissions-error">
        <ResultState state={failedReadState(readError)} reason="The emissions could not be read. Try again in a moment." />
      </div>
    )
  }
  if (!emissions) {
    return (
      <NotSolved what="Emissions" why="CO₂ is each carrier’s intensity times its dispatched energy." />
    )
  }
  if (!view) return null

  const scopeLabel = view.scope === 'horizon'
    ? 'horizon total'
    : `period ${view.period}`
  const allCaps = emissions.caps
  const hasPerPeriodCaps = allCaps.some(c => c.scope === 'period')
  // A cap whose dual the solve did not record shows "—"; the page explains
  // it once, under the KPI row when that is where it shows, else the table.
  const kpiPriceUnknown = scopeCaps.length === 1 && scopeCaps[0].shadow_price_eur_per_tCO2 == null
  const tablePriceUnknown = (allCaps.length > 1 || hasPerPeriodCaps)
    && allCaps.some(c => c.shadow_price_eur_per_tCO2 == null)

  // A bare "0 tCO2" cannot distinguish "this system is clean" from "nobody
  // told me what this fuel emits", and those call for opposite actions.
  const anyIntensity = (carriers as Carrier[]).some(c => (c.co2_emissions ?? 0) > 0)
  const zeroUnexplained = view.total_tCO2 === 0 && !anyIntensity

  return (
    <div data-testid="results-view-emissions" className="flex flex-col gap-5 p-5 overflow-y-auto h-full text-sm [&>*]:shrink-0"
      data-result-tab="emissions" data-result-binding={JSON.stringify(displayed?.binding)}>

      {/* ── KPI strip ──────────────────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-h3 font-semibold text-text">
            CO₂ emissions
            <span className="text-[10px] font-normal text-muted ml-2">
              ({scopeLabel})
              {emissions.is_multi_period && view.scope === 'horizon' && (
                <span className="ml-2">— pick a period from the strip above for the per-year split.</span>
              )}
            </span>
          </h3>
          {scopeCaps.length > 0 && (
            <span className="text-[10px] text-muted">
              {scopeCaps.length === 1 ? 'Active cap:' : `${scopeCaps.length} active caps`}
              {scopeCaps.length === 1 && scopeCaps[0].cap_tCO2 != null && (
                <>
                  {' '}<span className="font-mono text-text">
                    {scopeCaps[0].cap_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })} tCO₂
                  </span>{' '}
                  ({capName(scopeCaps[0])})
                </>
              )}
            </span>
          )}
        </div>
        <div className={`grid gap-3 ${scopeCaps.length === 1 ? 'grid-cols-3' : 'grid-cols-1'}`}>
          <KPI accent label={`Total emissions (${scopeLabel})`}
               value={`${view.total_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })} tCO₂`}
               hint="Σ dispatch × snapshot_weight × period.years × co2_emissions / efficiency. Matches PyPSA's primary-energy accounting."
               {...(zeroUnexplained
                 ? {
                     state: 'not_modelled' as const,
                     reason: 'No carrier in this network has a CO₂ intensity, so emissions were not counted. Set one under the Carrier tab, or use the fix offered in Issues.',
                   }
                 : view.total_tCO2 === 0 ? { state: 'zero' as const } : {})} />
          {scopeCaps.length === 1 && (
            <>
              <KPI label="Shadow price (marginal abatement)"
                   {...(scopeCaps[0].shadow_price_eur_per_tCO2 != null
                     ? { value: `${scopeCaps[0].shadow_price_eur_per_tCO2.toFixed(2)} €/tCO₂` }
                     : NOT_RECORDED_KPI)}
                   hint={`LP dual on the CO₂ cap. Reads as the marginal cost of avoiding one tCO₂. Cap scope: ${scopeCaps[0].scope}${scopeCaps[0].binding ? ' — currently BINDING.' : ''}`} />
              <KPI label="Cap slack"
                   value={scopeCaps[0].slack_tCO2 != null
                     ? `${scopeCaps[0].slack_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })} tCO₂`
                     : '—'}
                   hint="cap − emissions. Positive = headroom remaining. Zero or negative = cap binds." />
            </>
          )}
        </div>
        <NotRecordedNote show={kpiPriceUnknown} />
        {emissions.efficiency_note && (
          <p role="note" className="mt-2 text-xs text-warn">{emissions.efficiency_note}</p>
        )}
      </section>

      {/* ── All CO₂ caps table (when multiple exist OR per-period caps) ── */}
      {(allCaps.length > 1 || hasPerPeriodCaps) && (
        <section>
          <h3 className="text-h3 font-semibold text-text mb-2">
            CO₂ caps ({allCaps.length})
            <span className="ml-2 text-[10px] font-normal text-muted">
              {hasPerPeriodCaps
                ? 'Per-period caps, one primary-energy constraint for each investment period.'
                : 'Horizon-wide caps.'}
            </span>
          </h3>
          <div className="border border-border rounded overflow-auto max-h-64">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 720 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Name</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Scope</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Cap (tCO₂)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Used (tCO₂)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Slack</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase" title="LP dual on the cap — €/tCO₂ marginal abatement cost.">μ (€/tCO₂)</th>
                </tr>
              </thead>
              <tbody>
                {allCaps.map((c, i) => (
                  <tr key={c.name}
                      className={`${i % 2 === 0 ? 'bg-bg' : 'bg-panel'} ${c.binding ? 'ring-1 ring-warn/30' : ''}`}>
                    <td className={`px-2 py-1 text-[11px] ${c.goal ? '' : 'font-mono'}`}>{capName(c)}</td>
                    <td className="px-2 py-1 text-[11px]">
                      {c.scope === 'horizon'
                        ? <span className="text-muted">horizon</span>
                        : <span className="font-mono text-accent">{c.investment_period}</span>}
                    </td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {c.cap_tCO2 != null
                        ? c.cap_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })
                        : '—'}
                    </td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {c.used_tCO2 != null
                        ? c.used_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })
                        : <span className="font-sans text-muted">{NOT_REPORTED}</span>}
                    </td>
                    <td className={`px-2 py-1 font-mono text-[11px] text-right
                      ${c.slack_tCO2 != null && c.slack_tCO2 < 0 ? 'text-danger font-semibold' : ''}`}>
                      {c.slack_tCO2 != null
                        ? c.slack_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })
                        : '—'}
                      {c.binding && <span className="ml-1 text-warn text-[9px]">BIND</span>}
                    </td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {c.shadow_price_eur_per_tCO2 != null
                        ? c.shadow_price_eur_per_tCO2.toFixed(2)
                        : <NotRecordedDash />}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-1"><NotRecordedNote show={tablePriceUnknown && !kpiPriceUnknown} /></div>
        </section>
      )}

      {/* ── Per-period totals (multi-period only, when not period-scoped) ── */}
      {emissions.is_multi_period && view.scope === 'horizon' && emissions.by_period.length > 0 && (
        <section>
          <h3 className="text-h3 font-semibold text-text mb-2">
            By investment period
            <span className="ml-2 text-[10px] font-normal text-muted">
              Use the Period strip above to drill into per-year carrier / generator splits.
            </span>
          </h3>
          <div className="border border-border rounded overflow-auto max-h-64">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 560 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Period</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Total (tCO₂)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Share of horizon</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Top carriers</th>
                </tr>
              </thead>
              <tbody>
                {emissions.by_period.map((p, i) => {
                  const topCarriers = p.by_carrier.slice(0, 3)
                    .map(c => `${c.carrier} (${c.tCO2.toLocaleString(undefined, { maximumFractionDigits: 0 })})`)
                    .join(' · ')
                  const share = emissions.total_tCO2 > 0
                    ? (100 * p.total_tCO2 / emissions.total_tCO2) : 0
                  return (
                    <tr key={String(p.period)} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                      <td className="px-2 py-1 font-mono text-[11px] text-accent">{p.period}</td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">
                        {p.total_tCO2.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                      </td>
                      <td className="px-2 py-1 font-mono text-[11px] text-right">{share.toFixed(1)} %</td>
                      <td className="px-2 py-1 text-[11px] text-muted">{topCarriers || '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* ── Per-carrier breakdown ─────────────────────────────── */}
      {view.total_tCO2 === 0 ? (
        <p className="text-[11px] text-muted">
          {view.scope === 'period'
            ? `No CO₂ emitted in period ${view.period}.`
            : <>All dispatched carriers have zero CO₂ emissions. Set per-carrier emission intensities (tCO₂/MWh of primary energy) in the Carriers tab to activate this report.</>}
        </p>
      ) : view.by_carrier.length > 0 && (
        <section>
          <h3 className="text-h3 font-semibold text-text mb-2">
            By carrier
            <span className="ml-2 text-[10px] font-normal text-muted">({scopeLabel})</span>
          </h3>
          <div className="border border-border rounded overflow-auto max-h-64">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 560 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">tCO₂</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Share</th>
                </tr>
              </thead>
              <tbody>
                {view.by_carrier.map((row, i) => (
                  <tr key={row.carrier} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                    <td className="px-2 py-1 font-mono text-[11px]">{row.carrier || '(blank)'}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {row.tCO2.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                    </td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">{row.share_pct.toFixed(1)} %</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* ── Per-generator breakdown ───────────────────────────── */}
      {view.by_generator.filter(r => r.tCO2 > 0).length > 0 && (
        <section>
          <h3 className="text-h3 font-semibold text-text mb-2">
            By generator
            <span className="ml-2 text-[10px] font-normal text-muted">({scopeLabel})</span>
          </h3>
          <div className="border border-border rounded overflow-auto max-h-80">
            <table className="w-full text-xs border-collapse" style={{ minWidth: 640 }}>
              <thead className="sticky top-0 bg-bg-2 z-10">
                <tr className="border-b border-border">
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Generator</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Carrier</th>
                  <th className="text-left  px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Component</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Energy (MWh)</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">tCO₂</th>
                  <th className="text-right px-2 py-1.5 text-[10px] font-semibold text-muted uppercase">Intensity (tCO₂/MWhₑ)</th>
                </tr>
              </thead>
              <tbody>
                {view.by_generator.filter(r => r.tCO2 > 0).map((row, i) => (
                  <tr key={row.name} className={i % 2 === 0 ? 'bg-bg' : 'bg-panel'}>
                    <td className="px-2 py-1 font-mono text-[11px]">{row.name}</td>
                    <td className="px-2 py-1 text-[11px] text-muted">{row.carrier || '(blank)'}</td>
                    <td className="px-2 py-1 text-[11px] text-muted">{row.component ?? 'Generator'}</td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {row.energy_mwh.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                    </td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {row.tCO2.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                    </td>
                    <td className="px-2 py-1 font-mono text-[11px] text-right">
                      {row.intensity_tCO2_per_MWh_out.toFixed(3)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}
