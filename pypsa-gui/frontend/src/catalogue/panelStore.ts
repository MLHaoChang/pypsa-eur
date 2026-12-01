/**
 * The Expert panel's two view choices (spec expert-catalogue §4.2, §4.4):
 * - depth: sticky per user (a localStorage convenience), never per project;
 * - lens: one per workbench, for this session only; never saved, never shared.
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

interface PanelViewState {
  depth: CatalogueDepth
  lens: Lens
  setDepth: (d: CatalogueDepth) => void
  setLens: (l: Lens) => void
}

export const usePanelView = create<PanelViewState>(set => ({
  depth: readDepth(),
  lens: 'all',
  setDepth: depth => {
    try { window.localStorage.setItem(DEPTH_STORAGE_KEY, depth) } catch { /* the choice still holds this visit */ }
    set({ depth })
  },
  setLens: lens => set({ lens }),
}))
