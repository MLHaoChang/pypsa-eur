// "Showing for: Load flow · Clear" on a canvas, while the function lens is set
// (expert-catalogue spec §4.4): the same words and store as the Expert panel's
// chip (layout/properties/AssetFields.tsx), session-only (`usePanelView`).
// Clearing it here clears it in the panel too: one lens per workbench.
import { usePanelView } from '../catalogue/panelStore'
import { useCatalogue } from '../catalogue/useCatalogue'

export default function CanvasLensChip() {
  const lens = usePanelView(s => s.lens)
  const setLens = usePanelView(s => s.setLens)
  const name = useCatalogue()?.functions?.find(f => f.id === lens)?.plain_name ?? lens
  if (lens === 'all') return null
  return (
    <span data-testid="canvas-lens-chip"
      className="flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[10px] text-muted shadow-sm"
      style={{ background: 'color-mix(in srgb, var(--color-bg) 92%, transparent)', backdropFilter: 'blur(8px)' }}>
      <span role="status">Showing for: <span className="font-semibold text-text">{name}</span></span>
      · <button type="button" onClick={() => setLens('all')} className="text-link underline underline-offset-2"
        data-testid="canvas-lens-clear">Clear</button>
    </span>
  )
}
