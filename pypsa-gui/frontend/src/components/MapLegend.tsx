import { useThemeTick } from '../utils/useThemeTick'
import { VOLTAGE_TIERS } from '../utils/voltageTiers'
import { getCarrierBadge } from '../utils/carrierBadges'
import { getLinkColor } from '../pages/topologyEdges'
import type { LegendEntry } from '../utils/assetTypes'
import LoadingKey, { VoltageKeyTitle } from './LoadingKey'
import CanvasLegend, { AssetTypeRows, LegendHeading, StateRows, useLegendOpen, type StatesShown } from './CanvasLegend'

// The map's legend (plan M5): the voltage tiers the lines and bus rings
// use, the link carriers present, and one row per asset type present —
// the SAME rows the schematic (topologyAssets.assetLegend) and the 3D
// legend draw, from utils/assetTypes' shared table, so the three layers
// agree. On the shared canvas legend (components/CanvasLegend): collapsible,
// remembered per browser like the schematic's.
// Presentational: the map passes what is on it.

const LEGEND_KEY = 'pypsa.mapLegendOpen'

interface Props {
  /** Link carriers present on the map, in first-seen order. */
  linkCarriers: readonly string[]
  /** `assetLegend(buildAssetNodes(...))`: the asset types present. */
  assetRows: readonly LegendEntry[]
  /** The lens and needs-input rows (canvas/CanvasStates). */
  shown?: StatesShown
}

export default function MapLegend({ linkCarriers, assetRows, shown = {} }: Props) {
  useThemeTick()
  const [open, setOpen] = useLegendOpen(LEGEND_KEY)
  return (
    <CanvasLegend testId="map-legend" open={open} onOpenChange={setOpen} title={<VoltageKeyTitle />} maxHeight="100%">
      {VOLTAGE_TIERS.map(t => (
        <div key={t.label} className="flex items-center gap-2 mb-1" data-testid="legend-voltage">
          <svg width="20" height="3" style={{ flexShrink: 0 }}><line x1="0" y1="1.5" x2="20" y2="1.5" stroke={t.color} strokeWidth="2.5" strokeLinecap="round" /></svg>
          <span className="text-[10.5px] text-ink-700">{t.label}</span>
        </div>
      ))}
      {linkCarriers.length > 0 && (
        <>
          <LegendHeading>Links · carrier</LegendHeading>
          {linkCarriers.map((carrier, i) => {
            const { Icon, label } = getCarrierBadge(carrier)
            return (
              <div key={carrier} className="flex items-center gap-1.5 mb-1.5" data-testid="legend-carrier">
                <div style={{ display: 'flex', alignItems: 'center', gap: 2, backgroundColor: getLinkColor(carrier, i), color: 'var(--color-on-accent)', padding: '1px 5px', borderRadius: 6, fontSize: 8, fontWeight: 700, fontFamily: 'var(--font-mono)', border: '1px solid var(--color-bg)', flexShrink: 0 }}>
                  <Icon size={8} strokeWidth={2.5} />
                  <span style={{ marginLeft: 1 }}>{label}</span>
                </div>
                <span className="text-[9.5px] text-muted truncate max-w-[72px]">{carrier}</span>
              </div>
            )
          })}
        </>
      )}
      <AssetTypeRows rows={assetRows} />
      <StateRows shown={shown} />
      <LoadingKey />
    </CanvasLegend>
  )
}
