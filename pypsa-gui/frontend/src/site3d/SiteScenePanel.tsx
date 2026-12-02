// SC-01b: the native scene's controls inside Site 3D (top-left column).
// - The four parts as one row of labels (rule 5): no rail, card or section
//   completion; Model and Results say why they are not available here, from
//   the `/flow` scene actions, with one "›" link to their home.
// - Generate: mapped buildings inside the boundary plus proposed rectangles
//   go to a proposal; its preview is drawn as ghosts and reviewed, then
//   Apply commits it (a new scene revision) or Discard cancels it.
// - Correction: a selected accepted building gets numeric controls; "Preview
//   change" is an `edit_buildings` proposal reviewed the same way.
// - Model (SC-02b): attachments and placement in `AssociationPanel` once the
//   scene is enabled and `assign_native` is available; its blocker otherwise.
import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { useProjectFlow } from '../hooks/useProjectFlow'
import SiteResume from './siteResume'
import SiteCompanion, { BlockerAsk, whereWords, buildingLabel, SECTION_WORDS } from './SiteCompanion'
import { openSectionInExpert, openSectionInGuided, openSiteAnchor, withReturnFromSite3D } from '../layout/flowNavigation'
import { sceneErrorCopy, sceneErrorDetail, sceneErrorWantsReload, type GreenfieldInput, type LayoutInputs, type LayoutSummary, type SceneBuilding, type SourceInput } from '../api/siteScene'
import LayoutImport from './LayoutImport'
import type { FlowRunBlocker, SceneAction, SitePart } from '../api/flow'
import { evaluateMutation } from '../utils/mutationGuard'
import NumberField from './NumberField'
import AssociationPanel from './AssociationPanel'
import { useSitesStore } from './sitesStore'
import { applyProposal, discardProposal, propose, SitesNotSaved } from './sceneActions'
import { useModelProposal, useSceneProposal, useSiteScene } from './useSiteScene'
import { featureName, KIND_WORDS } from './associations'
import { useSceneResults } from './useSceneResults'
import { snapshotWords } from './sceneResults'
import type { TargetClass } from '../api/siteScene'
import { heightEvidenceWords, HEIGHT_MAX_M, greenfieldFromBuilding, osmSourcesInside } from './nativeSite'
import { fromLocal } from './geo'
import type { ContextBuilding, Site } from './types'
import { FIELD_DISABLED, PRIMARY_BUTTON, SECONDARY_BUTTON, SECONDARY_DISABLED } from './buttonStyles'

const PARTS: { id: SitePart; label: string }[] = [
  { id: 'map', label: 'Map' }, { id: 'generate', label: 'Generate' }, { id: 'model', label: 'Model' }, { id: 'results', label: 'Results' },
]
const ADOPT_NOTE = 'Generating makes this site a 3D scene: its boundary and equipment positions are then managed by the scene'
const NO_SOURCES = 'No mapped buildings: refresh the site context or add buildings by hand'
const FIX_FIELDS = 'Correct the field marked in red to continue'
const n = (v: number) => v.toLocaleString('en-US')

/** The "›" home of a blocker that leaves Site 3D (rule 4), through withReturn. */
function goHome(home: unknown): void {
  const h = home as { guided?: { section: string }; expert?: unknown; site_part?: SitePart }
  if (h.site_part) { useUIStore.getState().setSitePart(h.site_part); return }
  if (!h.guided) return
  const section = h.guided.section as Parameters<typeof openSectionInGuided>[0]
  if (section === 'project') { openSiteAnchor({ fromSite3D: true }); return }
  withReturnFromSite3D(() => {
    if (useUIStore.getState().uiMode === 'guided') openSectionInGuided(section)
    else openSectionInExpert(section)
  })
}

/** "› Snapshots" beside an unreadable scene (UX SC-01b plan, condition 3). */
function SnapshotsLink() {
  return (
    <button type="button" data-testid="scene-snapshots-link" className="whitespace-nowrap text-link underline underline-offset-2"
      onClick={() => withReturnFromSite3D(() => useUIStore.getState().setSlidePanel('snapshots'))}>
      › Snapshots
    </button>
  )
}

const unreadable = (err: unknown) => sceneErrorDetail(err)?.error_kind === 'integrity_error'

function Blocker({ action, where, ask = true }: { action: SceneAction | undefined; where: string; ask?: boolean }) {
  if (!action || action.available || !action.blocker) return null
  const leaves = !('site_part' in (action.blocker.home as object))
  const section = (action.blocker.home as { guided?: { section: string } }).guided?.section
  return (
    <span className="text-[11px] text-muted" data-testid={`scene-blocker-${action.action}`}>
      {action.blocker.reason}
      {leaves && section && (
        <> <button type="button" onClick={() => goHome(action.blocker!.home)} className="text-link underline underline-offset-2">
          {action.blocker.link} {SECTION_WORDS[section] ?? section}
        </button></>
      )}
      {/* Its own line under the reason (UX issue 1226): the button never fits beside it at the panel's width. */}
      {ask && <span className="block mt-1"><BlockerAsk where={where} reason={action.blocker.reason} /></span>}
    </span>
  )
}

/** SC-07 S6c (UX U2, U3): the Run's own `/flow` refusal on the results line, its "›" to the section
 *  through withReturn, and "Ask for help" on its own line. Out-of-date results alone show nothing here. */
function RunBlockerLine({ blocker, label, where }: { blocker: FlowRunBlocker; label: string; where: string }) {
  return (
    <span className="text-[11px] text-muted" data-testid="scene-results-run-blocker">
      {blocker.message}
      {' '}<button type="button" onClick={() => goHome({ guided: { section: blocker.section } })}
        className="whitespace-nowrap underline text-text hover:text-accent">› {label}</button>
      <span className="block mt-1"><BlockerAsk where={where} reason={blocker.message} /></span>
    </span>
  )
}

const newGreenfield = (i: number): GreenfieldInput => ({ id: `b${i}`, center: [0, 0], width: 20, depth: 20, height: 10, heading: 0, unit: 'm' })

function GreenfieldRow({ g, onChange, onRemove, disabled }: {
  g: GreenfieldInput; onChange: (g: GreenfieldInput) => void; onRemove?: () => void; disabled?: boolean
}) {
  const f = (k: 'width' | 'depth' | 'height' | 'heading') => (v: number) => onChange({ ...g, [k]: v })
  const heightErr = !(g.height > 0 && g.height <= HEIGHT_MAX_M) ? `Enter above 0 and at most ${n(HEIGHT_MAX_M)} m` : null
  const sideErr = (v: number) => (v > 0 ? null : 'Enter above 0 m')
  const numErr = (v: number) => (Number.isFinite(v) ? null : 'Enter a number')
  return (
    <div className="flex flex-wrap items-end gap-2" data-testid={`greenfield-${g.id}`}>
      <NumberField label="East" unit="m" value={g.center[0]} onChange={v => onChange({ ...g, center: [v, g.center[1]] })} error={numErr(g.center[0])} width="w-16" disabled={disabled} />
      <NumberField label="North" unit="m" value={g.center[1]} onChange={v => onChange({ ...g, center: [g.center[0], v] })} error={numErr(g.center[1])} width="w-16" disabled={disabled} />
      <NumberField label="Width" unit="m" value={g.width} onChange={f('width')} error={sideErr(g.width)} width="w-16" disabled={disabled} />
      <NumberField label="Depth" unit="m" value={g.depth} onChange={f('depth')} error={sideErr(g.depth)} width="w-16" disabled={disabled} />
      <NumberField label="Height" unit="m" value={g.height} onChange={f('height')} error={heightErr} width="w-16" disabled={disabled} testId={`greenfield-${g.id}-height`} />
      <NumberField label="Heading" unit="°" value={g.heading} onChange={f('heading')} error={numErr(g.heading)} width="w-16" disabled={disabled} />
      {onRemove && <button type="button" onClick={onRemove} disabled={disabled} data-testid={`greenfield-${g.id}-remove`}
        className={`mb-1 text-[11px] text-muted hover:text-accent disabled:hover:text-muted ${FIELD_DISABLED}`}>Remove</button>}
    </div>
  )
}

/** SC-06-layout: what the server read from the layout, so its size is checked before Apply. */
function LayoutReadBack({ summary }: { summary: LayoutSummary }) {
  const skipped = Object.values(summary.skipped).reduce((a, b) => a + b, 0)
  return (
    <span className="text-[11px] text-muted" data-testid="scene-layout-readback">
      {summary.kind === 'raster' ? `Drawing at ${n(summary.metres_per_pixel ?? 0)} m per pixel` : 'GeoJSON in WGS84'}
      {` · spans ${n(summary.extent_m[0])} × ${n(summary.extent_m[1])} m (east × north)`}
      {skipped > 0 && ` · ${skipped} non-building ${skipped === 1 ? 'feature' : 'features'} skipped`}
      {summary.kept_layout_ids.length > 0 && ` · ${summary.kept_layout_ids.length} earlier layout ${summary.kept_layout_ids.length === 1 ? 'building stays' : 'buildings stay'}`}
    </span>
  )
}

/** SC-06-layout: a layout building's corners, east/north metres from the site origin. */
function CornerTable({ ring, disabled, onChange }: { ring: [number, number][]; disabled: boolean; onChange: (ring: [number, number][]) => void }) {
  const set = (i: number, k: 0 | 1, v: number) => onChange(ring.map((p, j) => (j === i ? (k === 0 ? [v, p[1]] : [p[0], v]) : p)))
  return (
    <table className="text-[11px]" data-testid="scene-corner-table">
      <caption className="text-left text-muted">Corners, metres from the site origin</caption>
      <thead><tr><th className="text-left font-normal text-muted">#</th><th className="text-left font-normal text-muted">East (m)</th><th className="text-left font-normal text-muted">North (m)</th></tr></thead>
      <tbody>
        {ring.map((p, i) => (
          <tr key={i}>
            <td className="pr-2 text-muted">{i + 1}</td>
            {([0, 1] as const).map(k => (
              <td key={k} className="pr-1">
                <input type="number" step="any" disabled={disabled} aria-label={`Corner ${i + 1} ${k === 0 ? 'east' : 'north'} in metres`}
                  data-testid={`scene-corner-${i}-${k === 0 ? 'e' : 'n'}`}
                  className={`w-20 rounded border border-border bg-bg px-1 py-0.5 text-text ${FIELD_DISABLED}`}
                  value={Number.isFinite(p[k]) ? Math.round(p[k] * 100) / 100 : ''}
                  onChange={e => set(i, k, e.target.value === '' ? NaN : Number(e.target.value))} />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export const greenfieldValid = (g: GreenfieldInput) =>
  g.width > 0 && g.depth > 0 && g.height > 0 && g.height <= HEIGHT_MAX_M && [g.heading, ...g.center].every(Number.isFinite)

export default function SiteScenePanel({ site, contextBuildings, current = false, freshSince = 0 }: {
  site: Site; contextBuildings: ContextBuilding[] | null
  /** SC-07 S6c: the solve's settled state, as SceneResultsPanel gets it, so both read the same results. */
  current?: boolean; freshSince?: number
}) {
  const project = useUIStore(s => s.currentProject)
  const part = useUIStore(s => s.sitePart)
  const setPart = useUIStore(s => s.setSitePart)
  const selection = useUIStore(s => s.sitePartSelection)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const refusal = useSitesStore(s => s.sceneRefusal[project ?? '__local__'])
  const clearRefusal = useSitesStore(s => s.clearSceneRefusal)
  const { flow } = useProjectFlow()
  const scene = useSiteScene(site.id)
  const proposal = useSceneProposal(s => s.proposal)
  const setProposal = useSceneProposal(s => s.setProposal)
  const qc = useQueryClient()
  const setPlacementRebind = useModelProposal(s => s.setPlacementRebind)
  const mode = useUIStore(s => s.uiMode)
  /** A placed key in words: "pv · generator" in Guided, "pv · Generator" in Expert; never Class:name. */
  const placedName = (key: string) => {
    const i = key.indexOf(':'), cls = key.slice(0, i), name = key.slice(i + 1)
    return `${name} · ${mode === 'guided' && cls in KIND_WORDS ? KIND_WORDS[cls as TargetClass] : cls}`
  }
  const [drafts, setDrafts] = useState<GreenfieldInput[]>([])
  // `ring` (Site-local metres) only for a layout building: its corners are corrected by hand (SC-06-layout).
  const [edit, setEdit] = useState<{ id: string; g: GreenfieldInput | null; height: number; ring?: [number, number][] } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<{ copy: string; reload: boolean; snapshots: boolean } | null>(null)

  const actions = flow?.scene?.actions ?? []
  const action = (name: string) => actions.find(a => a.action === name)
  const guard = evaluateMutation(readOnly, readOnlyReason)
  const blocked = guard.allowed ? null : guard.blockedMessage
  const enabled = scene.data?.state === 'enabled' ? scene.data : null
  const resultsIdx = useUIStore(s => s.resultsSnapshotIdx)
  const results = useSceneResults({
    project, siteId: site.id, enabled: part === 'results' && !!enabled, current, freshSince,
    sceneRevision: enabled?.revision ?? null, idx: resultsIdx,
  })
  const runBlocker = flow?.run_blocker ?? null
  const accepted: SceneBuilding[] = enabled?.buildings ?? []
  const sources: SourceInput[] = contextBuildings ? osmSourcesInside(site, contextBuildings) : []
  const mine = proposal && proposal.site_id === site.id ? proposal : null
  const selected = selection?.kind === 'building' ? accepted.find(b => b.id === selection.id) ?? null : null
  const moved = flow?.scene?.anchor_moved.includes(site.id) ?? false

  // An error belongs to the part it was raised in.
  useEffect(() => { setError(null) }, [part])

  const run = async (fn: () => Promise<void>) => {
    if (!project) return
    setBusy(true); setError(null)
    try { await fn() } catch (e) {
      // A preview the server no longer holds cannot be applied: drop it with the error.
      if (['proposal_expired', 'proposal_cancelled'].includes(sceneErrorDetail(e)?.error_kind ?? '')) setProposal(null)
      setError(e instanceof SitesNotSaved
        ? { copy: e.message, reload: false, snapshots: false }
        : { copy: sceneErrorCopy(e), reload: sceneErrorWantsReload(e), snapshots: unreadable(e) })
    } finally { setBusy(false) }
  }
  const generate = () => run(async () => {
    setProposal(await propose(qc, project!, site.id, 'generate_native', { sources, greenfield: drafts }))
  })
  const apply = () => run(async () => {
    await applyProposal(qc, project!, mine!)
    setProposal(null); setDrafts([]); setEdit(null)
  })
  const discard = () => run(async () => {
    try { await discardProposal(project!, mine!) } catch (e) {
      // Discarding a preview the server already dropped is done, not an error.
      if (sceneErrorDetail(e)?.error_kind !== 'proposal_expired') throw e
    } finally { setProposal(null) }
  })
  /** SC-06-layout: an `import_layout` preview; the refusal copy is thrown so the trace dialog keeps it in view. */
  const importLayout = async (inputs: LayoutInputs) => {
    if (!project) return
    setBusy(true); setError(null)
    try {
      setProposal(await propose(qc, project, site.id, 'import_layout', inputs))
    } catch (e) {
      const copy = e instanceof SitesNotSaved ? e.message : sceneErrorCopy(e)
      // The import shows the refusal on its own line; the panel adds it only when Reload is the fix.
      if (sceneErrorWantsReload(e)) setError({ copy, reload: true, snapshots: false })
      throw new Error(copy)
    } finally { setBusy(false) }
  }
  const previewEdit = () => run(async () => {
    if (!selected || !edit) return
    const inputs = edit.g
      ? { greenfield: [edit.g] }
      : { sources: [{
          namespace: selected.source.namespace as SourceInput['namespace'], source_id: selected.source.source_id,
          ring: (edit.ring ?? selected.footprint).map(([x, y]) => { const p = fromLocal(site.origin, { x, y }); return [p.lng, p.lat] as [number, number] }),
          height_m: edit.height,
        }] }
    setProposal(await propose(qc, project!, site.id, 'edit_buildings', inputs))
  })
  const reload = () => { setError(null); setProposal(null); void scene.refetch(); void qc.invalidateQueries({ queryKey: ['flow', project] }) }
  const startEdit = (b: SceneBuilding) => setEdit({ id: b.id, g: greenfieldFromBuilding(b), height: b.height_m,
    ring: b.source.namespace === 'layout' ? b.footprint.map(([x, y]) => [x, y] as [number, number]) : undefined })

  const genAction = action('generate_native')
  const canWrite = !blocked && !busy && !!project
  const draftsOk = drafts.every(greenfieldValid)
  const editing = edit && selected && edit.id === selected.id ? edit : null
  const editOk = editing ? (editing.g ? greenfieldValid(editing.g) : editing.height > 0 && editing.height <= HEIGHT_MAX_M
    && (editing.ring ?? []).every(p => p.every(Number.isFinite))) : false

  return (
    <div data-testid="site-scene-panel" className="w-[min(26rem,100%)] rounded-lg border border-border bg-bg/95 p-3 text-[12px] flex flex-col gap-2 shadow">
      <div role="tablist" aria-label="Site 3D parts" className="flex gap-1 border-b border-border">
        {PARTS.map(p => (
          <button key={p.id} type="button" role="tab" aria-selected={part === p.id} data-testid={`site-part-${p.id}`} onClick={() => setPart(p.id)}
            className={`text-xs px-2 py-1 border-b-2 ${part === p.id ? 'border-accent text-text' : 'border-transparent text-muted hover:text-text'}`}>
            {p.label}
          </button>
        ))}
      </div>
      <SiteCompanion siteName={site.name} part={part} selected={selected}
        snapshot={part === 'results' && results.data ? snapshotWords(results.data) : null}
        resultsName={selected ? featureName(selected.id, accepted, enabled?.groups ?? []) : null}
        resume={enabled ? <SiteResume siteName={site.name} rows={enabled.my_previews} readAt={scene.dataUpdatedAt}
          recheck={async () => {
            const read = await scene.refetch()
            return read.isError || read.data?.state !== 'enabled' ? null
              : { rows: read.data.my_previews ?? [], readAt: read.dataUpdatedAt }
          }} /> : null} />

      {/* The part's body scrolls inside itself, so the tabs (and the Site toolbar above the panel) stay in view
          when the Model part grows (a preview, the Place form, the bottom table open); focusable so the
          keyboard scrolls it. */}
      <div role="tabpanel" tabIndex={0} aria-label={PARTS.find(p => p.id === part)?.label} data-testid="site-part-body"
        className="flex flex-col gap-2 max-h-[40vh] overflow-y-auto overscroll-contain pr-1 focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent">
      {moved && (
        <div data-testid="site-anchor-moved" className="text-[11px] text-warn">
          Site coordinates moved over 1 km from this site: the site stays where it was created{' '}
          <button type="button" onClick={() => openSiteAnchor({ fromSite3D: true })} className="text-link underline underline-offset-2">› Site coordinates</button>
        </div>
      )}
      {refusal && (
        <div role="alert" className="text-[11px] text-danger">
          {refusal}{' '}
          <button type="button" data-testid="scene-refusal-generate" className="whitespace-nowrap text-link underline underline-offset-2"
            onClick={() => { clearRefusal(project); setPart('generate') }}>› Generate</button>{' '}
          <button type="button" onClick={() => clearRefusal(project)} className="whitespace-nowrap text-muted hover:text-text">Dismiss</button>
        </div>
      )}
      {enabled?.unbound_keys && enabled.unbound_keys.length > 0 && (
        <div data-testid="site-unbound" className="text-[11px] text-warn">
          {enabled.unbound_keys.length === 1
            ? '1 placed item is no longer in the model: the scene keeps its place until you attach it again'
            : `${enabled.unbound_keys.length} placed items are no longer in the model: the scene keeps their places until you attach them again`}
          {action('assign_native')?.available && canWrite && (
            // One link per placed key: the user picks what it stands for now (rebind {placement}).
            <ul className="mt-0.5">
              {enabled.unbound_keys.map(key => (
                <li key={key}>
                  {placedName(key)}{' '}
                  <button type="button" data-testid={`site-unbound-attach-${key}`} className="whitespace-nowrap text-link underline underline-offset-2"
                    onClick={() => { setPlacementRebind({ siteId: site.id, key }); setPart('model') }}>› Attach again</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {blocked && <div className="text-[11px] text-muted">{blocked}</div>}

      {part === 'map' && (
        <div className="flex flex-col gap-1 text-[11px] text-muted" data-testid="site-part-map-body">
          <span>{site.name} · boundary of {site.boundary.length} corners{enabled ? '' : ' · not yet a 3D scene'}</span>
          {enabled && <span>The boundary is fixed: buildings can still be corrected in Generate.</span>}
        </div>
      )}

      {part === 'generate' && (
        <div className="flex flex-col gap-2" data-testid="site-part-generate-body">
          {scene.isError && (
            <span className="text-[11px] text-danger" data-testid="scene-read-error">
              {sceneErrorCopy(scene.error)}{unreadable(scene.error) && <> <SnapshotsLink /></>}
            </span>
          )}
          {mine ? (
            <div className="flex flex-col gap-1.5" data-testid="scene-proposal">
              <span className="text-text">
                Preview: {n(mine.preview.stats.buildings)} {mine.preview.stats.buildings === 1 ? 'building' : 'buildings'}
              </span>
              {mine.preview.layout && <LayoutReadBack summary={mine.preview.layout} />}
              <span className="text-[11px] text-muted">Shown in red in the scene. Nothing is saved until Apply.</span>
              <div className="flex gap-2">
                <button type="button" data-testid="scene-apply" onClick={() => void apply()} disabled={!canWrite}
                  className={PRIMARY_BUTTON}>Apply</button>
                <button type="button" data-testid="scene-discard" onClick={() => void discard()} disabled={busy}
                  className={SECONDARY_BUTTON}>Discard</button>
              </div>
            </div>
          ) : selected && enabled ? (
            <div className="flex flex-col gap-1.5" data-testid="scene-correction">
              <span className="text-text font-medium">
                {buildingLabel(selected)}
                {selected.source.namespace === 'osm' && <span className="text-muted font-normal"> · {heightEvidenceWords(selected)}</span>}
              </span>
              {!editing ? (
                <div className="flex gap-2 items-center">
                  <span className="text-muted">Height {n(selected.height_m)} m</span>
                  <button type="button" data-testid="scene-correct" onClick={() => startEdit(selected)} disabled={!canWrite}
                    className={`px-2 py-0.5 rounded border border-border text-text hover:border-accent ${SECONDARY_DISABLED}`}>Correct</button>
                  <button type="button" onClick={() => useUIStore.getState().setSitePartSelection(null)} className="text-[11px] text-muted hover:text-text">Deselect</button>
                </div>
              ) : (
                <>
                  {editing.g ? (
                    <GreenfieldRow g={editing.g} onChange={g => setEdit({ ...editing, g })} disabled={!canWrite} />
                  ) : (
                    <NumberField label="Height" unit="m" value={editing.height} testId="scene-correct-height"
                      onChange={h => setEdit({ ...editing, height: h })} disabled={!canWrite}
                      error={editing.height > 0 && editing.height <= HEIGHT_MAX_M ? null : `Enter above 0 and at most ${n(HEIGHT_MAX_M)} m`} />
                  )}
                  {editing.ring && (
                    <CornerTable ring={editing.ring} disabled={!canWrite} onChange={ring => setEdit({ ...editing, ring })} />
                  )}
                  <div className="flex gap-2">
                    <button type="button" data-testid="scene-preview-change" onClick={() => void previewEdit()} disabled={!canWrite || !editOk}
                      className={PRIMARY_BUTTON}>Preview change</button>
                    <button type="button" onClick={() => setEdit(null)} className="px-3 py-1 rounded border border-border text-text hover:border-accent">Cancel</button>
                  </div>
                  {!editOk && <span className="text-[11px] text-muted" data-testid="scene-preview-reason">{FIX_FIELDS}</span>}
                </>
              )}
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {enabled && accepted.length > 0 && (
                <span className="text-text" data-testid="scene-accepted">
                  {n(accepted.length)} {accepted.length === 1 ? 'building' : 'buildings'} accepted · click one to correct it
                </span>
              )}
              {!enabled && scene.data?.state === 'unadopted' && <span className="text-[11px] text-muted">{ADOPT_NOTE}</span>}
              <span className="text-[11px] text-muted" data-testid="scene-sources">
                {sources.length ? `Mapped buildings inside the boundary: ${n(sources.length)}` : NO_SOURCES}
              </span>
              {drafts.map((g, i) => (
                <GreenfieldRow key={g.id} g={g} disabled={!canWrite}
                  onChange={next => setDrafts(ds => ds.map((d, j) => (j === i ? next : d)))}
                  onRemove={() => setDrafts(ds => ds.filter((_, j) => j !== i))} />
              ))}
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" data-testid="scene-add-building" disabled={!canWrite}
                  onClick={() => setDrafts(ds => [...ds, newGreenfield(Date.now() % 1_000_000 + ds.length)])}
                  className={`px-2 py-1 rounded border border-border text-text hover:border-accent ${SECONDARY_DISABLED}`}>Add building</button>
                <button type="button" data-testid="scene-generate" onClick={() => void generate()}
                  disabled={!canWrite || !genAction?.available || !draftsOk || (sources.length + drafts.length === 0)}
                  className={PRIMARY_BUTTON}>
                  {accepted.length ? 'Generate again' : 'Generate buildings'}
                </button>
              </div>
              {!draftsOk && <span className="text-[11px] text-muted" data-testid="scene-generate-reason">{FIX_FIELDS}</span>}
              {accepted.length > 0 && <span className="text-[11px] text-muted">Generating again replaces the accepted buildings after you review it.</span>}
              <Blocker action={genAction} where={whereWords(site.name, part)} />
              {enabled && action('process_layout')?.available && (
                <LayoutImport disabled={!canWrite} onPropose={importLayout} />
              )}
            </div>
          )}
        </div>
      )}

      {part === 'model' && (
        <div className="flex flex-col gap-1" data-testid="site-part-model-body">
          {enabled && action('assign_native')?.available
            ? <AssociationPanel key={site.id} site={site} scene={enabled} canWrite={canWrite} reasonAbove={!!blocked} blockedReason={blocked ?? (busy ? 'Working: wait for the current step to finish' : null)} />
            : <Blocker action={action('assign_native')} where={whereWords(site.name, part)} />}
        </div>
      )}
      {part === 'results' && (
        <div className="flex flex-col gap-1" data-testid="site-part-results-body">
          {runBlocker && <RunBlockerLine blocker={runBlocker} where={whereWords(site.name, part)}
            label={flow?.sections.find(sec => sec.section === runBlocker.section)?.label ?? runBlocker.section} />}
          {/* Playback is not built yet: its line keeps the "›", and asking for help with it helps nobody (S6c). */}
          <Blocker action={action('play_results')} where={whereWords(site.name, part)} ask={false} />
        </div>
      )}

      {error && (
        <div role="alert" data-testid="scene-error" className="text-[11px] text-danger">
          {error.copy}
          {error.reload && <> <button type="button" onClick={reload} className="whitespace-nowrap underline text-text hover:text-accent">Reload</button></>}
          {error.snapshots && <> <SnapshotsLink /></>}
        </div>
      )}
      </div>
    </div>
  )
}
