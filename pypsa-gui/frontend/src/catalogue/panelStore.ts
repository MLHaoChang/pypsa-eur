/**
 * The Expert panel's two view choices (spec expert-catalogue §4.2, §4.4):
 * - depth: sticky per user (a localStorage convenience), never per project;
 * - lens: one per workbench, for this session only; never saved, never shared;
 * - reveal: the field a jump (`openParameter`) lands on, shown whatever the depth, lens or
 *   filter until that asset's panel closes; the saved depth never changes for it.
 */
import { create } from 'zustand'
import type { CatalogueDepth } from './api'
import { DEFAULT_DEPTH, DEPTHS, type Lens } from './panelPlan'

export const DEPTH_STORAGE_KEY = 'pypsa-gui.panelDepth'

function readDepth(): CatalogueDepth {
  try {
    const v = window.localStorage.getItem(DEPTH_STORAGE_KEY)
    return (DEPTHS as readonly string[]).includes(v ?? '') ? v as CatalogueDepth : DEFAULT_DEPTH
  } catch { return DEFAULT_DEPTH }
}

/** One asset's field: its class, name and model name. */
export interface RevealTarget { scope: string; asset: string; key: string }

interface PanelViewState {
  depth: CatalogueDepth
  lens: Lens
  reveal: RevealTarget | null
  setDepth: (d: CatalogueDepth) => void
  setLens: (l: Lens) => void
  setReveal: (r: RevealTarget | null) => void
}

export const usePanelView = create<PanelViewState>(set => ({
  depth: readDepth(),
  lens: 'all',
  reveal: null,
  setDepth: depth => {
    try { window.localStorage.setItem(DEPTH_STORAGE_KEY, depth) } catch { /* the choice still holds this visit */ }
    set({ depth })
  },
  setLens: lens => set({ lens }),
  setReveal: reveal => set({ reveal }),
}))
