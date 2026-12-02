// The one canvas legend (expert-catalogue spec §5.1, ui-cohesion): the same
// frosted card, fold, heading style, asset-type rows and state rows in the SLD,
// the map and the 3D view. Each canvas passes its own sections as children
// (voltage tiers, link carriers, result bands); the type rows are always the
// shared `legendFor` rows, so the three views key the same colours and names.
import { useState, type ReactNode } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { glyph } from '../canvas/glyphs'
import { HATCH, assetTypeRow, useAssetTypesVersion } from '../canvas/visuals'
import { LENS_DIM_OPACITY, NEEDS_WORDS } from '../canvas/assetStates'
import { AssumedDot, NeedsTriangle } from '../canvas/StateMarks'
import { AssumedChip, DEFAULT_VALUE_KEY } from './AssumedChip'
import type { LegendEntry } from '../utils/assetTypes'

const FROSTED = { background: 'color-mix(in srgb, var(--color-bg) 92%, transparent)', backdropFilter: 'blur(8px)' } as const
const HEAD = 'text-[9px] font-bold text-muted uppercase tracking-[0.14em]'
const ROW = 'text-[10.5px] text-ink-700'

/** Words of the state rows, shared with the node tooltips. */
export const CANDIDATE_WORDS = 'Candidate: sized by the study'
export const OUT_OF_SERVICE_WORDS = 'Out of service'

/** The fold, remembered per browser under `key` (an unreadable store opens it). */
export function useLegendOpen(key: string, fallback = true): [boolean, (open: boolean) => void] {
  const [open, setOpenState] = useState<boolean>(() => {
    try { const v = localStorage.getItem(key); return v === null ? fallback : v !== 'false' } catch { return fallback }
  })
  const setOpen = (v: boolean) => {
    setOpenState(v)
    try { localStorage.setItem(key, String(v)) } catch { /* private mode: not remembered */ }
  }
  return [open, setOpen]
}

interface Props {
  /** `canvas-legend` (SLD), `map-legend`, `site-legend`; the fold button is `<testId>-toggle`. */
  testId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The first section's heading, which is also the fold button's text. */
  title: ReactNode
  children: ReactNode
  /** Cap the open card (the map and 3D scroll inside it). */
  maxHeight?: string
}

export default function CanvasLegend({ testId, open, onOpenChange, title, children, maxHeight }: Props) {
  if (!open) {
    return (
      <button type="button" onClick={() => onOpenChange(true)} aria-expanded={false} data-testid={`${testId}-toggle`}
        className={`flex items-center gap-1 border border-border rounded-card shadow-md px-2.5 py-1.5 ${HEAD} text-[10px] hover:text-text`}
        style={FROSTED}
      ><ChevronRight size={10} className="shrink-0" />Legend</button>
    )
  }
  return (
    <div className="border border-border rounded-card shadow-md w-[172px] p-3 overflow-auto" style={{ ...FROSTED, maxHeight }}
      data-testid={testId}>
      {/* The fold control sits at the card's left edge: on a narrow canvas a
          switcher can overlap the card's right side. The heading wraps rather
          than clips (#2192). */}
      <button type="button" onClick={() => onOpenChange(false)} aria-label="Hide legend" aria-expanded={true}
        data-testid={`${testId}-toggle`} title="Hide legend"
        className="flex items-start gap-1 mb-2 -ml-0.5 text-left text-muted hover:text-text">
        <ChevronDown size={10} className="shrink-0 mt-px" />
        <span className={`${HEAD} leading-snug`}>{title}</span>
      </button>
      {children}
    </div>
  )
}

/** A section heading inside the card. */
export const LegendHeading = ({ children }: { children: ReactNode }) =>
  <p className={`${HEAD} mb-2 mt-3`}>{children}</p>

/** One row per asset type present: the shared glyph, colour and plain name (`legendFor`). */
export function AssetTypeRows({ rows, heading = true }: { rows: readonly LegendEntry[]; heading?: boolean }) {
  useAssetTypesVersion()
  return (
    <>
      {heading && <LegendHeading>Assets · type</LegendHeading>}
      {rows.map(row => (
        <div key={row.id} className="flex items-center gap-2 mb-1" data-testid="legend-asset-type">
          <span aria-hidden style={{ color: row.color, display: 'inline-flex', flexShrink: 0 }}>{glyph(row.icon)}</span>
          {/* The catalogue's plain name (UX 04a, UX 37 GO 3); the carrier detail in the tooltip. */}
          <span className={`${ROW} leading-tight break-words min-w-0`} title={row.label}>{assetTypeRow(row.id)?.plain_name ?? row.label}</span>
        </div>
      ))}
      {rows.length === 0 && <p className="text-[9.5px] text-muted">No assets</p>}
    </>
  )
}

/** Which state marks a canvas draws now; each gets its row, and only those (UX 37, 04a condition 4). */
export interface StatesShown {
  candidate?: boolean
  outOfService?: boolean
  /** A blocking triangle is drawn. */
  blocks?: boolean
  /** The lens function's plain name, when a lens triangle is drawn. */
  needsFor?: string | null
  /** Some assets are dimmed by the lens (its plain name). */
  dimmedFor?: string | null
  /** An Assumed dot is drawn (an asset holds a default value). */
  assumed?: boolean
}

export function StateRows({ shown }: { shown: StatesShown }) {
  return (
    <>
      {shown.candidate && (
        <div className="flex items-center gap-2 mb-1 mt-1" data-testid="legend-state-candidate">
          <span aria-hidden style={{ width: 14, height: 10, flexShrink: 0, borderRadius: 3, border: '1.2px dashed var(--color-text)' }} />
          <span className={ROW}>{CANDIDATE_WORDS}</span>
        </div>
      )}
      {shown.outOfService && (
        <div className="flex items-center gap-2 mb-1" data-testid="legend-state-out-of-service">
          <span aria-hidden style={{ width: 14, height: 10, flexShrink: 0, borderRadius: 3, border: '1.2px solid var(--color-text)', backgroundImage: HATCH }} />
          <span className={ROW}>{OUT_OF_SERVICE_WORDS}</span>
        </div>
      )}
      {shown.blocks && (
        <div className="flex items-center gap-2 mb-1" data-testid="legend-state-blocks">
          <span className="inline-flex w-[14px] justify-center"><NeedsTriangle blocking /></span>
          <span className={ROW}>{NEEDS_WORDS.blocking}</span>
        </div>
      )}
      {shown.needsFor && (
        <div className="flex items-center gap-2 mb-1" data-testid="legend-state-needs">
          <span className="inline-flex w-[14px] justify-center"><NeedsTriangle blocking={false} /></span>
          <span className={ROW}>{NEEDS_WORDS.lens}</span>
        </div>
      )}
      {shown.assumed && (
        <div className="flex items-center gap-2 mb-1" data-testid="legend-state-assumed">
          <span className="inline-flex w-[14px] justify-center"><AssumedDot /></span>
          <span className={ROW}><AssumedChip bare /> {DEFAULT_VALUE_KEY}</span>
        </div>
      )}
      {shown.dimmedFor && (
        <div className="flex items-center gap-2 mb-1" data-testid="legend-state-dimmed">
          <span aria-hidden style={{ width: 14, height: 10, flexShrink: 0, borderRadius: 3, border: '1.2px solid var(--color-text)', opacity: LENS_DIM_OPACITY }} />
          <span className={ROW}>Not used by {shown.dimmedFor}</span>
        </div>
      )}
    </>
  )
}
