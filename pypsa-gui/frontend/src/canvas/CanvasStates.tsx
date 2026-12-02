// The lens and needs-input marks of every asset on a canvas, from the catalogue
// and the panel's session-only lens (`usePanelView`), so the SLD, the map and
// the 3D view mark the same assets (expert-catalogue spec §4.4, §5.1).
import { createContext, useContext, useMemo } from 'react'
import { useCatalogue } from '../catalogue/useCatalogue'
import { usePanelView } from '../catalogue/panelStore'
import { assetNeeds, lensDims, mergeNeeds, type NeedsMark } from './assetStates'
import { assetTypeRow } from './visuals'
import type { StatesShown } from '../components/CanvasLegend'

export interface AssetMark { needs: NeedsMark | null; dimmed: boolean }

/** One asset on a canvas: its class, name, catalogue type and its component row. */
export interface MarkedAsset { cls: string; name: string; typeId: string; row: Readonly<Record<string, unknown>> }

export const assetKey = (cls: string, name: string): string => `${cls}:${name}`

export interface CanvasMarks {
  /** `assetKey(cls, name)` → mark; assets with nothing to mark are absent. */
  byAsset: ReadonlyMap<string, AssetMark>
  /** The lens function's plain name, null for "All". */
  lensName: string | null
  /** The legend's state rows these marks need. */
  shown: Pick<StatesShown, 'blocks' | 'needsFor' | 'dimmedFor'>
}

const NONE: CanvasMarks = { byAsset: new Map(), lensName: null, shown: {} }

export const CanvasMarksContext = createContext<CanvasMarks>(NONE)
export const useAssetMark = (cls: string, name: string): AssetMark | undefined =>
  useContext(CanvasMarksContext).byAsset.get(assetKey(cls, name))

/** The marks of `assets` under the current lens (re-computed when the catalogue, lens or assets change). */
export function useCanvasMarks(assets: readonly MarkedAsset[]): CanvasMarks {
  const catalogue = useCatalogue()
  const lens = usePanelView(s => s.lens)
  return useMemo(() => {
    if (!catalogue) return NONE
    const byAsset = new Map<string, AssetMark>()
    let blocks = false, needsLens = false, dimmed = false
    for (const a of assets) {
      const needs = assetNeeds(catalogue, a.cls, a.row, lens)
      const dim = lensDims(assetTypeRow(a.typeId), lens, needs)
      if (!needs && !dim) continue
      byAsset.set(assetKey(a.cls, a.name), { needs, dimmed: dim })
      if (needs?.blocking) blocks = true; else if (needs) needsLens = true
      if (dim) dimmed = true
    }
    const lensName = lens === 'all' ? null : catalogue.functions.find(f => f.id === lens)?.plain_name ?? lens
    return { byAsset, lensName, shown: { blocks, needsFor: needsLens ? lensName : null, dimmedFor: dimmed ? lensName : null } }
  }, [catalogue, lens, assets])
}

/** A group's mark (a map bubble, a grouped node): its members' needs merged; dimmed only when every member is. */
export function groupMark(marks: CanvasMarks, members: readonly { cls: string; name: string }[]): AssetMark | null {
  if (!members.length) return null
  const own = members.map(m => marks.byAsset.get(assetKey(m.cls, m.name)))
  const needs = mergeNeeds(own.map(m => m?.needs ?? null))
  const dimmed = own.every(m => m?.dimmed)
  return needs || dimmed ? { needs, dimmed } : null
}
