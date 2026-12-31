// The 3D site view's control strip: site picker, counts, the fit check,
// Arrange / Reset placement. DOM only (testable in jsdom); the canvas
// supplies the numbers and the callbacks, and positions the strip (it
// stacks the legend under it, so a wrapped strip never hides under the legend). Editing controls follow the
// app's read-only vocabulary: `disabled` + `title={readOnlyMessage(...)}`.
import { periodLabel } from '../site3d/periods'
import { useUIStore } from '../store/uiStore'
import { readOnlyMessage, READ_ONLY_MUTATION_MESSAGE } from '../utils/mutationGuard'
import { confirmToast } from '../utils/toasts'
import { formatHa, type FitReport } from '../site3d/fit'
import type { Site } from '../site3d/types'
import { effectiveSizing } from '../site3d/sizing'
import { exportTitle, type SceneExportControl } from '../site3d/sceneExport'

interface Props {
  sites: Site[]
  site: Site
  onPickSite: (id: string) => void
  assetCount: number
  fit: FitReport
  unplacedMembers: string[]
  /** The selected object's placement key, if it has a placement (Reset applies to it). */
  selectedPlacedKey: string | null
  /** False while a component list is still loading: Arrange would write a partial site. */
  canArrange: boolean
  onArrange: () => void
  /** Arrange all (S2): every object re-placed by the rules, moved ones included — runs only after the user confirms. */
  onArrangeAll?: () => void
  /** How many objects have a placement (what Arrange all would discard). */
  placedCount?: number
  onResetPlacement: () => void
  /** The solver's dispatch matches the network: the as built / optimised switch is offered only then (spec E6). */
  dispatchFresh?: boolean
  /** The library-gap status (S4): "'x' Generator drawn as a generic block"; null when every object has a specific type. */
  libraryGaps?: string | null
  /** The staged template's periods (build years, ascending) and the one shown; absent or fewer than two = no slider. */
  periods?: { years: number[]; value: number; hidden: number; onChange: (year: number) => void }
  /** Snapshot (S5): capture the site from the south as its thumbnail now. Absent without a saved project (nowhere to store it). */
  onSnapshot?: () => void
  /** Export for Blender (SC-04): the GLB + manifest download. A read, so offered read-only too. Absent without a project. */
  sceneExport?: SceneExportControl
  /** Walk the campus (S5): first-person mode on/off. Absent where the mode is not offered. */
  walking?: boolean
  onToggleWalk?: () => void
}

export default function SiteOverlay({ periods, sites, site, onPickSite, assetCount, fit, unplacedMembers, selectedPlacedKey, canArrange, onArrange, onArrangeAll, placedCount = 0, onResetPlacement, dispatchFresh = false, libraryGaps = null, onSnapshot, sceneExport, walking = false, onToggleWalk }: Props) {
  const readOnly = useUIStore(s => s.readOnly)
  const siteSizing = useUIStore(s => s.siteSizing)
  const setSiteSizing = useUIStore(s => s.setSiteSizing)
  const optimised = effectiveSizing(siteSizing, dispatchFresh) === 'optimised'
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const blocked = readOnly ? (readOnlyMessage(readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE) : undefined
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-border bg-bg/95 px-2 py-1.5 text-[11px] shadow max-w-full">
      <span className="text-muted">Site</span>
      <select className="bg-transparent text-text outline-none" value={site.id} onChange={e => onPickSite(e.target.value)} aria-label="Site">
        {sites.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
      <span className="text-muted">·</span>
      <span className="text-muted">{assetCount} asset{assetCount === 1 ? '' : 's'}</span>
      <span className="text-muted">·</span>
      <span
        data-testid="fit-status"
        className={fit.over ? 'text-accent font-semibold' : 'text-muted'}
        title="Land take from each asset's parameters, against the plot area inside the boundary"
      >
        land {formatHa(fit.landM2)}{optimised ? ' (optimised)' : ''} · plot {formatHa(fit.plotM2)}{fit.over ? ' · does not fit' : ''}
      </span>
      {fit.awayM2 > 0 && <span className="text-muted" data-testid="fit-away">· away from the plot {formatHa(fit.awayM2)}</span>}
      {fit.outside.length > 0 && <span className="text-accent" title={fit.outside.join(', ')}>· {fit.outside.length} outside</span>}
      {unplacedMembers.length > 0 && (
        <span className="text-accent" title={unplacedMembers.join(', ')}>· {unplacedMembers.length} member bus{unplacedMembers.length === 1 ? '' : 'es'} not placed</span>
      )}
      {periods && periods.years.length > 1 && (
        <span className="inline-flex items-center gap-1" role="group" aria-label="Build-out period">
          <span className="text-muted">· Built by: {periodLabel(periods.value)}</span>
          <input
            type="range" aria-label="Built by" className="w-24 accent-accent" data-testid="period-slider"
            min={0} max={periods.years.length - 1} step={1} value={Math.max(0, periods.years.indexOf(periods.value))}
            aria-valuetext={periodLabel(periods.value)}
            onChange={e => periods.onChange(periods.years[Number(e.target.value)])}
          />
          {periods.hidden > 0 && (
            <span data-testid="period-hidden" className="text-muted">
              · {periods.hidden} asset{periods.hidden === 1 ? '' : 's'} built after {periods.value <= 0 ? 'the existing plant' : periods.value} {periods.hidden === 1 ? 'is' : 'are'} hidden
            </span>
          )}
        </span>
      )}
      {libraryGaps && (
        // The library, not the model, is the limit (S4): said once, in words.
        <span data-testid="library-gaps" className="text-muted" title="The asset library has no specific type for this carrier, so its class's generic shape stands in. The model is fine; add a type to the library to draw it (src/site3d/library/README.md).">
          · {libraryGaps}
        </span>
      )}
      {fit.awayM2 > 0 && (
        <span className="w-full text-muted">
          Wind and solar this large normally stand away from the plant. They are drawn here only to show their size; the calculation doesn&apos;t include a line to them.
        </span>
      )}
      {dispatchFresh && (
        // A view setting: enabled when read-only too.
        <span className="inline-flex items-center gap-1" role="group" aria-label="Sized">
          <span className="text-muted">· Sized:</span>
          {(['installed', 'optimised'] as const).map(m => (
            <button
              key={m}
              type="button"
              aria-pressed={siteSizing === m}
              onClick={() => setSiteSizing(m)}
              title={m === 'installed' ? 'Draw every asset at its installed size' : "Draw extendable assets at the last solve's optimised size"}
              className={`px-1.5 py-0.5 rounded border border-border ${siteSizing === m ? 'bg-accent/10 text-text font-semibold' : 'text-muted hover:bg-accent/5'}`}
            >
              {m === 'installed' ? 'as built' : 'optimised'}
            </button>
          ))}
        </span>
      )}
      <span className="text-muted">·</span>
      <button
        type="button"
        onClick={onArrange}
        disabled={readOnly || !canArrange}
        title={blocked ?? (canArrange ? 'Write every packed position as a placement so it stays put' : 'Waiting for the network to load')}
        className="px-1.5 py-0.5 rounded border border-border text-text hover:bg-accent/5 disabled:opacity-50"
      >
        Arrange
      </button>
      {onArrangeAll && (
        <button
          type="button"
          onClick={() => confirmToast(
            `Arrange every asset by the placement rules? ${placedCount === 1 ? 'The 1 position you moved' : `The ${placedCount} positions you moved`} will be replaced.`,
            onArrangeAll,
            { confirmLabel: 'Arrange all', danger: true },
          )}
          disabled={readOnly || !canArrange}
          title={blocked ?? (canArrange ? 'Re-place everything by the placement rules, moved assets included (asks first)' : 'Waiting for the network to load')}
          className="px-1.5 py-0.5 rounded border border-border text-text hover:bg-accent/5 disabled:opacity-50"
        >
          Arrange all
        </button>
      )}
      <button
        type="button"
        onClick={onResetPlacement}
        disabled={readOnly || !selectedPlacedKey}
        title={blocked ?? (selectedPlacedKey ? `Reset ${selectedPlacedKey} to its packed position` : 'Select a placed asset to reset it')}
        className="px-1.5 py-0.5 rounded border border-border text-text hover:bg-accent/5 disabled:opacity-50"
      >
        Reset placement
      </button>
      {onSnapshot && (
        <button
          type="button"
          data-testid="site-snapshot"
          onClick={onSnapshot}
          disabled={readOnly}
          title={blocked ?? 'Take the site picture now (from the south): the hub-design Site map card and the report figure show it'}
          className="px-1.5 py-0.5 rounded border border-border text-text hover:bg-accent/5 disabled:opacity-50"
        >
          Snapshot
        </button>
      )}
      {sceneExport && (
        // A read (it writes nothing), so read-only and viewers may export too.
        <button
          type="button"
          data-testid="site-export-blender"
          onClick={sceneExport.onExport}
          disabled={sceneExport.busy || !sceneExport.available}
          aria-busy={sceneExport.busy}
          title={sceneExport.reason ?? exportTitle(sceneExport.revision)}
          className="px-1.5 py-0.5 rounded border border-border text-text hover:bg-accent/5 disabled:opacity-50"
        >
          {sceneExport.busy ? 'Exporting…' : 'Export for Blender'}
        </button>
      )}
      {onToggleWalk && (
        // A view mode, not an edit: available read-only too. Escape leaves it.
        <button
          type="button"
          data-testid="site-walk"
          aria-pressed={walking}
          onClick={onToggleWalk}
          title={walking ? 'Leave the walk (Escape does too)' : 'Walk the campus: click the scene to look around with the mouse, W A S D or the arrows to walk, Escape to leave'}
          className={`px-1.5 py-0.5 rounded border border-border hover:bg-accent/5 ${walking ? 'bg-accent/10 text-text font-semibold' : 'text-text'}`}
        >
          {walking ? 'Walking…' : 'Walk'}
        </button>
      )}
      {sceneExport?.reason && (
        // UX: a disabled reason is visible text, on its own line under the strip, not only a title.
        <span data-testid="site-export-reason" className="basis-full text-muted">{sceneExport.reason}</span>
      )}
    </div>
  )
}
