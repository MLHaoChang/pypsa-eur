// The site coordinate field (D01): the project's one confirmed site anchor,
// written by compare-and-swap on its revision. It lives in one home per mode
// (UI contract rule 4): the `site_anchor` drawer over the Project & site card
// in Guided, the horizon panel in Expert. It never creates a Bus or a Site;
// the anchor only admits "Create 3D site".
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { siteSceneApi, sceneErrorCopy, sceneErrorWantsReload, type SiteAnchor, type SiteAnchorDoc, type SiteLocationOutcome, type ExampleMove } from '../api/siteScene'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { invalidateNetworkQueries } from '../utils/projectActions'
import { criticalBusMoved } from '../pages/hubDesign/dcCardWords'
import { evaluateMutation } from '../utils/mutationGuard'
import NumberField from './NumberField'
import { useSitesStore } from './sitesStore'
import { AssumedChip } from '../components/AssumedChip'
import { exampleSentence, useExampleStanding } from '../components/ExampleSiteNotice'
import { PRIMARY_DISABLED, SECONDARY_DISABLED } from './buttonStyles'

export const SITE_ANCHOR_ROOT = 'site-anchor'
const SAVE_FIRST = 'Unsaved project: save it to keep site coordinates'

/** Client-side checks, worded as the server's refusals are mapped (no request for a value it would refuse). */
export function anchorInputErrors(lat: number, lng: number): { lat: string | null; lng: string | null } {
  const latOk = Number.isFinite(lat) && lat >= -90 && lat <= 90
  const lngOk = Number.isFinite(lng) && lng >= -180 && lng <= 180
  const swapped = !latOk && Number.isFinite(lat) && Math.abs(lat) <= 180 && Number.isFinite(lng) && Math.abs(lng) <= 90
  return {
    lat: latOk ? null : swapped ? 'Latitude must be between −90 and 90: did you swap latitude and longitude?'
      : 'Latitude: enter a number between −90 and 90',
    lng: lngOk ? null : 'Longitude: enter a number between −180 and 180',
  }
}

const doc_tz = (d: SiteAnchorDoc | undefined) => d?.anchor?.timezone

const fmt = (v: number) => v.toFixed(6).replace(/0+$/, '').replace(/\.$/, '')

/** "47.3769, 8.5417 · confirmed", or "Not set": the one-line summary a card shows. */
export function anchorSummary(doc: SiteAnchorDoc | undefined): string {
  const a = doc?.anchor
  if (!a) return 'Not set'
  return `${fmt(a.lat)}, ${fmt(a.lng)} · ${a.source === 'example' ? 'example' : a.confirmed ? 'confirmed' : 'not confirmed'}`
}

export interface OutcomeLine { text: string; warn: boolean }

/** What happened to a template's example layout when the user set their own location. */
function exampleNote(x: ExampleMove | undefined): OutcomeLine[] {
  if (!x) return []
  if (x.state === 'failed') return [{ text: 'Moving the example layout failed. Confirm coordinates again to retry.', warn: true }]
  if (x.state === 'not_loaded') return [{ text: 'The example layout has not moved. Open this project, then confirm coordinates again.', warn: false }]
  const lines: OutcomeLine[] = []
  const n = x.moved?.length ?? 0
  const site = `the site “${x.site_name ?? 'Site 1'}”`
  const parts = [n ? `${n} ${n === 1 ? 'bus' : 'buses'}` : '', x.site === 'moved' ? site : ''].filter(Boolean)
  if (parts.length) {
    const text = `${parts.join(' and ')} moved with it.`
    lines.push({ text: text[0].toUpperCase() + text.slice(1), warn: false })
    if (n) lines.push({ text: 'Undo puts back the buses (and a data centre’s outdoor temperature), not the location or the site.', warn: false })
  }
  const stayed = x.stayed ?? []
  if (stayed.length) {
    const names = stayed.slice(0, 5).map(b => `“${b}”`).join(', ') + (stayed.length > 5 ? ` and ${stayed.length - 5} more` : '')
    lines.push({ text: `${names} ${stayed.length === 1 ? 'stays where you placed it: move it' : 'stay where you placed them: move them'} on the Satellite map.`, warn: false })
  }
  if (x.site === 'stays') lines.push({ text: `The site “${x.site_name ?? 'Site 1'}” stays: its boundary or buildings belong to the old place. Create a new 3D site for the new location.`, warn: false })
  return lines
}

/** What a confirm could not do (DC COH 06), one short sentence per part. A part that failed is a
 *  warning; the buses waiting for the project to be opened is a deferral, not a failure. */
export function outcomeNote(o: SiteLocationOutcome | undefined, current?: SiteAnchor | null): OutcomeLine[] {
  if (!o) return []
  const lines: OutcomeLine[] = []
  lines.push(...exampleNote(o.example))
  if (o.buses === 'failed') lines.push({ text: 'Placing the buses failed.', warn: true })
  if (o.buses === 'not_loaded') lines.push({ text: 'The buses are placed when you open this project.', warn: false })
  if (o.ambient === 'failed') lines.push({ text: 'The ambient temperature was not re-derived.', warn: true })
  if (o.ambient === 'skipped') {
    lines.push({ text: o.ambient_reason ? `The ambient temperature was not re-derived: ${o.ambient_reason}` : 'The ambient temperature was not re-derived.', warn: true })
  }
  if (o.critical_bus) lines.push({ text: criticalBusMoved(o.critical_bus), warn: false })
  if (o.timezone === 'failed') lines.push({ text: 'The time zone could not be derived.', warn: true })
  if (o.timezone === 'stale') {
    // The anchor moved during this save. If the newer anchor is confirmed it derived its own zone (nothing to do);
    // if not, the zone was not updated and Confirm coordinates is the way to update it.
    lines.push(current?.confirmed
      ? { text: 'The location changed during this save. The time zone follows the newer location.', warn: false }
      : { text: 'The location changed during this save, so the time zone was not updated. Confirm coordinates to update it.', warn: true })
  }
  return lines.length ? [{ text: 'Coordinates saved.', warn: false }, ...lines] : []
}

export function useSiteAnchor() {
  const project = useUIStore(s => s.currentProject)
  return useQuery<SiteAnchorDoc>({
    queryKey: nk(project, SITE_ANCHOR_ROOT),
    queryFn: () => siteSceneApi.getAnchor(project as string),
    enabled: !!project,
    retry: false,
  })
}

export default function SiteAnchorField() {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const request = useUIStore(s => s.siteAnchorRequest)
  const qc = useQueryClient()
  const q = useSiteAnchor()
  const [lat, setLat] = useState(NaN)
  const [lng, setLng] = useState(NaN)
  const [note, setNote] = useState<OutcomeLine[]>([])
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<{ copy: string; reload: boolean } | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  const server = q.data?.anchor ?? null
  useEffect(() => {
    // The server's value shows until the user types; a reload replaces it.
    if (touched) return
    setLat(server ? server.lat : NaN)
    setLng(server ? server.lng : NaN)
  }, [server, touched])

  // Request-then-scroll (as requestGridReadiness): clear once the field is on screen.
  useEffect(() => {
    if (!request || !ref.current) return
    ref.current.scrollIntoView({ block: 'start' })
    useUIStore.getState().clearSiteAnchorRequest()
  }, [request])

  const guard = evaluateMutation(readOnly, readOnlyReason)
  const blocked = !project ? SAVE_FIRST : guard.allowed ? null : guard.blockedMessage
  const standing = useExampleStanding()
  const example = server?.source === 'example'
  // While the layout still stands at the example's place, confirming can always move it.
  const confirmedSame = !standing && !!server?.confirmed && server.lat === lat && server.lng === lng
  // Confirm stays off with a visible reason while a field is empty or invalid (UX #821).
  const inputErrs = anchorInputErrors(lat, lng)
  const errs = touched ? inputErrs : { lat: null, lng: null }
  const confirmReason = !Number.isFinite(lat) || !Number.isFinite(lng)
    ? 'Enter latitude and longitude to confirm'
    : inputErrs.lat || inputErrs.lng ? 'Correct the field marked in red to confirm' : null

  const write = async (anchor: SiteAnchorDoc['anchor']) => {
    if (!project || !q.data || blocked) return
    setBusy(true); setError(null); setNote([])
    try {
      const doc = await siteSceneApi.putAnchor(project, anchor, q.data.revision)
      qc.setQueryData(nk(project, SITE_ANCHOR_ROOT), doc)
      void qc.invalidateQueries({ queryKey: nk(project, 'flow') })
      // Placing the buses edits the network: the bus table and the Issues lists re-read it.
      if (doc.site_location?.buses === 'placed' || doc.site_location?.example?.moved?.length) invalidateNetworkQueries(qc, project)
      if (doc.site_location?.example?.site === 'moved') void useSitesStore.getState().ensureLoaded(project, true)
      let current: SiteAnchor | null = doc.anchor
      if (doc.site_location?.timezone === 'stale') {
        // Read what is stored now: it is the anchor that moved ours, and the field must show it.
        // This save's own anchor says nothing about it, so a failed read leaves it unknown (null).
        current = null
        const now = await siteSceneApi.getAnchor(project).catch(() => null)
        if (now) { qc.setQueryData(nk(project, SITE_ANCHOR_ROOT), now); current = now.anchor }
      }
      setNote(outcomeNote(doc.site_location, current))
      setTouched(false)
    } catch (e) {
      setError({ copy: sceneErrorCopy(e), reload: sceneErrorWantsReload(e) })
    } finally {
      setBusy(false)
    }
  }
  const confirm = () => {
    setTouched(true)
    const e = anchorInputErrors(lat, lng)
    if (e.lat || e.lng) return
    void write({ lat, lng, source: 'manual', confirmed: true })
  }
  const reload = () => { setTouched(false); setError(null); void q.refetch() }

  return (
    <div ref={ref} data-testid="site-anchor-field" className="flex flex-col gap-2">
      <div className="text-[11px] text-muted">
        {standing
          ? 'Confirm your location: it places the site on the map and in 3D, and the example layout moves with it.'
          : 'One point for the whole project, used to place a new 3D site. A site you created yourself stays where it is.'}
      </div>
      {standing && (
        <div data-testid="site-anchor-example" className="flex flex-wrap items-baseline gap-x-2 text-[11px]">
          <AssumedChip bare />
          <span className="text-text">{exampleSentence(standing)}</span>
        </div>
      )}
      <div className="flex flex-wrap items-start gap-3">
        <NumberField label="Latitude" unit="°" value={lat} testId="site-anchor-lat" min={-90} max={90}
          disabled={!!blocked || busy} error={errs.lat}
          onChange={v => { setTouched(true); setNote([]); setLat(v) }} />
        <NumberField label="Longitude" unit="°" value={lng} testId="site-anchor-lng" min={-180} max={180}
          disabled={!!blocked || busy} error={errs.lng}
          onChange={v => { setTouched(true); setNote([]); setLng(v) }} />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <button type="button" data-testid="site-anchor-confirm" onClick={confirm}
          disabled={!!blocked || busy || !q.data || confirmedSame || !!confirmReason}
          className={`px-2.5 py-1 rounded bg-accent text-white font-semibold hover:bg-accent/90 ${PRIMARY_DISABLED}`}>
          Confirm coordinates
        </button>
        {server && (
          <button type="button" data-testid="site-anchor-clear" onClick={() => void write(null)}
            disabled={!!blocked || busy}
            className={`px-2 py-1 rounded border border-border text-text hover:border-accent hover:text-accent disabled:hover:text-text ${SECONDARY_DISABLED}`}>
            Clear
          </button>
        )}
        <span data-testid="site-anchor-state" className="text-muted">
          {q.isError ? 'Site coordinates could not be read: reload to try again' : anchorSummary(q.data)}
        </span>
      </div>
      {server?.confirmed && doc_tz(q.data) && (
        <div data-testid="site-anchor-timezone" className="text-[11px] text-muted">
          Site time zone from the location: <span className="text-text">{doc_tz(q.data)}</span>. A zone you set in Site connection takes precedence.
        </div>
      )}
      {note.length > 0 && (
        <div data-testid="site-anchor-note" className="text-[11px]">
          {note.map(l => <div key={l.text} className={l.warn ? 'text-warn' : 'text-muted'}>{l.text}</div>)}
        </div>
      )}
      {blocked && <div data-testid="site-anchor-blocked" className="text-[11px] text-muted">{blocked}</div>}
      {!blocked && confirmReason && <div data-testid="site-anchor-confirm-reason" className="text-[11px] text-muted">{confirmReason}</div>}
      {error && (
        <div role="alert" data-testid="site-anchor-error" className="flex items-center gap-2 text-[11px] text-danger">
          <span>{error.copy}</span>
          {error.reload && (
            <button type="button" onClick={reload} className="underline text-text hover:text-accent">Reload</button>
          )}
        </div>
      )}
    </div>
  )
}
