// The 3D view's legend (Phase 2 plan Task 6.3) on the shared canvas legend
// (components/CanvasLegend): the asset types drawn, the state marks drawn, and,
// only while results show, the loading and SoC bands with their thresholds as
// numbers (never colour only). DOM, no three; it subscribes to "are results
// showing" itself, so a snapshot step does not re-render it.
import { useCallback } from 'react'
import { loadingColor, socColor } from './CanvasResultsContext'
import { useResultsSelector, type ResultsStore } from '../site3d/resultsStore'
import type { SiteResults } from '../site3d/useSiteResults'
import type { LegendEntry } from '../utils/assetTypes'
import CanvasLegend, { AssetTypeRows, LegendHeading, StateRows, useLegendOpen, type StatesShown } from './CanvasLegend'

interface Props {
  entries: readonly LegendEntry[]
  results: ResultsStore
  /** The lens and needs-input rows (canvas/CanvasStates). */
  shown?: StatesShown
}

const Swatch = ({ color }: { color: string }) => <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: color }} />

const bandsOf = (r: SiteResults) => {
  let loading = false, soc = false, load = false
  for (const st of r.states.values()) { if (st.kind === 'branch') loading = true; else if (st.kind === 'storage') soc = true; else if (st.kind === 'load') load = true }
  return { loading, soc, load }
}
const sameBands = (a: { loading: boolean; soc: boolean; load: boolean }, b: { loading: boolean; soc: boolean; load: boolean }) => a.loading === b.loading && a.soc === b.soc && a.load === b.load

const LEGEND_KEY = 'pypsa.siteLegendOpen'

export default function SiteLegend({ entries, results, shown = {} }: Props) {
  // Each band only while results of its kind show (branches, storage).
  const bands = useResultsSelector(results, useCallback(bandsOf, []), sameBands)
  const [open, setOpen] = useLegendOpen(LEGEND_KEY)
  return (
    <CanvasLegend testId="site-legend" open={open} onOpenChange={setOpen} title="Assets · type" maxHeight="50vh">
      <AssetTypeRows rows={entries} heading={false} />
      <StateRows shown={shown} />
      {bands.loading && (
        <div data-testid="legend-loading" className="text-[10.5px] text-ink-700">
          <LegendHeading>Loading · of rating</LegendHeading>
          <span className="flex flex-wrap items-center gap-1"><Swatch color={loadingColor(0)} /> &lt; 50 % <Swatch color={loadingColor(50)} /> 50–90 % <Swatch color={loadingColor(90)} /> ≥ 90 %</span>
        </div>
      )}
      {bands.load && (
        <div data-testid="legend-load" className="text-[10.5px] text-ink-700">
          <LegendHeading>Load · MW of peak</LegendHeading>
          <span>Data hall glow brightens with the MW it draws, up to its peak.</span>
          <span className="flex flex-wrap items-center gap-1">Cooling plant gauge: <Swatch color={loadingColor(0)} /> &lt; 50 % <Swatch color={loadingColor(50)} /> 50–90 % <Swatch color={loadingColor(90)} /> ≥ 90 % of peak MW</span>
        </div>
      )}
      {bands.soc && (
        <div data-testid="legend-soc" className="text-[10.5px] text-ink-700">
          <LegendHeading>SoC / fill</LegendHeading>
          <span className="flex flex-wrap items-center gap-1"><Swatch color={socColor(0)} /> &lt; 20 % <Swatch color={socColor(20)} /> 20–80 % <Swatch color={socColor(80)} /> ≥ 80 %</span>
        </div>
      )}
    </CanvasLegend>
  )
}
