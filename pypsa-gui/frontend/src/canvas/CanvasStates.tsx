// The lens and needs-input marks of every asset on a canvas, from the catalogue
// and the panel's session-only lens (`usePanelView`), so the SLD, the map and
// the 3D view mark the same assets (expert-catalogue spec §4.4, §5.1).
import { createContext, useContext, useMemo } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useCatalogue } from '../catalogue/useCatalogue'
import { usePanelView } from '../catalogue/panelStore'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { assetNeeds, assumedMark, assumedNames, lensDims, mergeNeeds, type AssumedMark, type NeedsMark } from './assetStates'
import { assetTypeRow } from './visuals'
import type { StatesShown } from '../components/CanvasLegend'

export interface AssetMark {
  needs: NeedsMark | null
  dimmed: boolean
  /** The Assumed dot: the fields' plain names and the tooltip ("Assumed: Marginal cost, …"); null when no field holds a default value. */
  assumed?: AssumedMark | null
}

/** One asset on a canvas: its class, name, catalogue type and its component row. */
export interface MarkedAsset { cls: string; name: string; typeId: string; row: Readonly<Record<string, unknown>> }

export const assetKey = (cls: string, name: string): string => `${cls}:${name}`

export interface CanvasMarks {
  /** `assetKey(cls, name)` → mark; assets with nothing to mark are absent. */
  byAsset: ReadonlyMap<string, AssetMark>
  /** The lens function's plain name, null for "All". */
  lensName: string | null
  /** The legend's state rows these marks need. */
  shown: Pick<StatesShown, 'blocks' | 'needsFor' | 'dimmedFor' | 'assumed'>
}

const NONE: CanvasMarks = { byAsset: new Map(), lensName: null, shown: {} }

export const CanvasMarksContext = createContext<CanvasMarks>(NONE)
export const useAssetMark = (cls: string, name: string): AssetMark | undefined =>
  useContext(CanvasMarksContext).byAsset.get(assetKey(cls, name))

/**
 * Which fields of which assets hold an Assumed value (`GET /network/assumed_fields`). Keyed on the project's
 * edit counter (`network_revision`, the shared 3 s `undoInfo` read, as `useAssetSchema`'s units): every
 * accepted write moves it (a panel save, a chat edit, undo, a revert, a project restore), so the dots follow
 * any stamp change wherever it was made. The previous answer stays drawn while the next one loads.
 */
function useAssumedFields(): Record<string, Record<string, string[]>> | undefined {
  const project = useUIStore(s => s.currentProject)
  const rev = useQuery({
    queryKey: nk(project, 'undoInfo'),
    queryFn: () => networkApi.undoInfo(),
    enabled: !!project,
    staleTime: 2000,
  }).data?.network_revision
  return useQuery({
    queryKey: nk(project, 'assumed_fields', rev),
    queryFn: () => networkApi.assumedFields(),
    // Read once the counter is known, so the first answer is not re-read the moment it lands.
    enabled: !!project && rev !== undefined,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    retry: false,
  }).data?.assets
}

/** The marks of `assets` under the current lens (re-computed when the catalogue, lens, Assumed fields or assets change). */
export function useCanvasMarks(assets: readonly MarkedAsset[]): CanvasMarks {
  const catalogue = useCatalogue()
  const lens = usePanelView(s => s.lens)
  const assumedFields = useAssumedFields()
  return useMemo(() => {
    // A partial payload (no entries or functions yet) marks nothing rather than crash the canvas.
    if (!Array.isArray(catalogue?.entries) || !Array.isArray(catalogue?.functions)) return NONE
    const byAsset = new Map<string, AssetMark>()
    let blocks = false, needsLens = false, dimmed = false, anyAssumed = false
    for (const a of assets) {
      const needs = assetNeeds(catalogue, a.cls, a.row, lens)
      const dim = lensDims(assetTypeRow(a.typeId), lens, needs)
      const assumed = assumedMark(assumedNames(catalogue, a.cls, assumedFields?.[a.cls]?.[a.name]))
      if (!needs && !dim && !assumed) continue
      byAsset.set(assetKey(a.cls, a.name), { needs, dimmed: dim, assumed })
      if (needs?.blocking) blocks = true; else if (needs) needsLens = true
      if (dim) dimmed = true
      if (assumed) anyAssumed = true
    }
    const lensName = lens === 'all' ? null : catalogue.functions.find(f => f.id === lens)?.plain_name ?? lens
    return {
      byAsset, lensName,
      shown: { blocks, needsFor: needsLens ? lensName : null, dimmedFor: dimmed ? lensName : null, assumed: anyAssumed },
    }
  }, [catalogue, lens, assets, assumedFields])
}

/** A group's mark (a map bubble, a grouped node): its members' needs merged; dimmed only when every member is. */
export function groupMark(marks: CanvasMarks, members: readonly { cls: string; name: string }[]): AssetMark | null {
  if (!members.length) return null
  const own = members.map(m => marks.byAsset.get(assetKey(m.cls, m.name)))
  const needs = mergeNeeds(own.map(m => m?.needs ?? null))
  const dimmed = own.every(m => m?.dimmed)
  const assumed = assumedMark(own.flatMap(m => m?.assumed?.names ?? []))
  return needs || dimmed || assumed ? { needs, dimmed, assumed } : null
}
