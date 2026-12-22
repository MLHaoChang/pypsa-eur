// DC chain 72 PR 2c (Expert, Step 4): the project's maintenance windows
// (GET/PUT /results/fmeca/maintenance). Chat does not edit them (DC72-POINTER-1).
// Hours are whole hours of a 365-day year; the editor speaks in ISO dates, whole days.
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import ResultState from '../../components/ResultState'
import { SkeletonLines } from '../../components/Skeleton'
import { resultsApi, type MaintenancePayload, type MaintenanceWindow } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { assetLabel, sentenceStart } from './investment/financeModel'
import { crossOverlap, sameElementOverlaps, type Span } from './maintenanceOverlap'
import { NoDiagramState } from './FmecaPeriods'
import { failedReadState } from '../../components/ResultState'

export const MW_NO_DIAGRAM_WORDS =
  'Maintenance windows need the diagram, and the diagram needs exactly one critical bus. Select the bus on the map and tick “Critical bus” in its properties.'
export const MW_STALE_WORDS = 'The windows changed since you opened them. Reload shows them and drops your unsaved changes.'
export const MW_MAX_WORDS = (n: number) => `Up to ${n} windows.`
export const MW_NOT_FIXABLE_HERE = new Set(['mw_lock_unsafe', 'mw_no_project_folder'])
export const MW_REPLACEABLE = new Set(['mw_sidecar_unreadable', 'mw_sidecar_schema_unknown'])

/** A typed refusal of the windows (`mw_*` kind) with the backend's message, or null. */
export function mwRefusal(err: unknown): { kind: string; message: string } | null {
  if (!isAxiosError(err)) return null
  const d = err.response?.data?.detail
  if (d && typeof d === 'object' && typeof d.error_kind === 'string' && d.error_kind.startsWith('mw_')) {
    return { kind: d.error_kind, message: String(d.message ?? '') }
  }
  return null
}

export function mwSummaryWords(d: MaintenancePayload | undefined): string {
  if (!d) return 'Maintenance windows'
  const n = d.windows.length
  const bad = d.unknown_components.length
  return `Maintenance windows · ${n} ${n === 1 ? 'window' : 'windows'}${bad ? ` · ${bad} ${bad === 1 ? 'needs' : 'need'} fixing` : ''}`
}

// A 365-day year (29 February reads as 28 February): 2001 has no leap day.
const DAY_MS = 86_400_000
const YEAR0 = Date.UTC(2001, 0, 1)
export const hourToIso = (h: number) => new Date(YEAR0 + Math.floor(h / 24) * DAY_MS).toISOString().slice(0, 10)
/** Day index of an ISO date within the 365-day year, or null when it is not a date of that year. */
export function isoToDay(iso: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null
  const t = Date.parse(`${iso}T00:00:00Z`)
  if (Number.isNaN(t) || new Date(t).toISOString().slice(0, 10) !== iso) return null
  const day = Math.round((t - Date.UTC(Number(iso.slice(0, 4)), 0, 1)) / DAY_MS)
  return day >= 0 && day < 365 ? day : null
}
const monthDay = (iso: string) => iso.slice(5)

interface Draft { component: string; start: string; end: string; aligned: boolean; raw: MaintenanceWindow }
// Dates carry a month and a day only: the year is the 365-day year every modelled year uses.
const toDraft = (w: MaintenanceWindow): Draft => {
  const aligned = w.start_h % 24 === 0 && w.end_h % 24 === 0
  return { component: w.component, start: monthDay(hourToIso(w.start_h)),
    end: monthDay(hourToIso(Math.max(w.end_h - 1, 0))), aligned, raw: w }
}
const dayOf = (md: string) => isoToDay(`2001-${md}`)
/** The hours the draft stands for; an unaligned stored window keeps its own hours until removed. */
export function toWindow(d: Draft): MaintenanceWindow {
  if (!d.aligned) return d.raw
  const s = dayOf(d.start), e = dayOf(d.end)
  // An unreadable date goes to the server as-is-invalid hours so it judges it (422 mw_window_invalid).
  return { component: d.component, start_h: s === null ? -1 : s * 24, end_h: e === null ? -1 : (e + 1) * 24 }
}
export const durationWords = (w: MaintenanceWindow) => {
  const h = w.end_h - w.start_h
  if (!(h > 0)) return ''
  return h % 24 === 0 ? `${h / 24} ${h === 24 ? 'day' : 'days'} (${h} h)` : `${h} h`
}

/** A span as the date inputs show it (month-day, last day included); hours when it does not start and end on a day. */
export const spanWords = ([s, e]: Span) => {
  const where = s % 24 === 0 && e % 24 === 0 ? `${monthDay(hourToIso(s))} to ${monthDay(hourToIso(e - 1))}` : `hours ${s} to ${e}`
  return `${where} (${e - s} h)`
}
const OVERLAP_FOLD = 5

const INPUT = 'bg-bg border border-border rounded px-1.5 py-0.5 text-[10.5px] focus:outline-none focus:border-accent'
const BTN = 'inline-flex items-center gap-1 px-2 py-1 border border-border-2 rounded text-[10px] font-semibold text-text hover:border-border-3 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]'

export default function MaintenanceSection() {
  const currentProject = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const key = nk(currentProject, 'results', 'fmeca', 'maintenance')
  const [open, setOpen] = useState(false)
  const q = useQuery<MaintenancePayload>({ queryKey: key, queryFn: () => resultsApi.getMaintenance(), retry: false })
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const [stale, setStale] = useState(false)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [confirmReplace, setConfirmReplace] = useState(false)
  const [allPairs, setAllPairs] = useState(false)
  const base = useRef(0)
  const dirty = useRef(false)
  const load = (data: MaintenancePayload) => {
    dirty.current = false; base.current = data.version
    setDrafts(data.windows.map(toDraft)); setStale(false)
  }
  useEffect(() => { dirty.current = false; setSaved(false); setProblem(null); setConfirmReplace(false) }, [currentProject])
  useEffect(() => {
    if (!q.data) return
    if (!dirty.current) load(q.data)
    else if (q.data.version !== base.current) setStale(true)
  }, [q.data]) // eslint-disable-line react-hooks/exhaustive-deps
  const change = (f: (ds: Draft[]) => Draft[]) => { dirty.current = true; setSaved(false); setDrafts(f) }
  const edit = (i: number, patch: Partial<Draft>) => change(ds => ds.map((d, j) => (j === i ? { ...d, ...patch } : d)))

  const save = async (expected: number, windows: MaintenanceWindow[], replace = false) => {
    setBusy(true); setProblem(null); setSaved(false)
    try {
      await resultsApi.putMaintenance(expected, windows, replace)
      dirty.current = false
      setSaved(true); setConfirmReplace(false)
      await qc.invalidateQueries({ queryKey: nk(currentProject, 'results', 'fmeca') })
    } catch (e) {
      const r = mwRefusal(e)
      if (r?.kind === 'mw_version_changed') setStale(true)
      else setProblem(r?.message || 'The windows could not be saved. Try again in a moment.')
    } finally { setBusy(false) }
  }
  const reload = async () => {
    const r = await q.refetch()
    if (r.data) load(r.data)
  }

  const refusal = mwRefusal(q.error)
  let body
  if (q.isLoading) body = <SkeletonLines what="the windows" testId="mw-loading" />
  else if (refusal?.kind === 'mw_no_diagram') {
    body = <NoDiagramState error={q.error} otherwise={MW_NO_DIAGRAM_WORDS}
      lead="Maintenance windows need the reliability diagram of at least one investment period." />
  } else if (refusal && !MW_REPLACEABLE.has(refusal.kind)) {
    body = <p role="alert" className="text-[10.5px]" data-testid="mw-refused">{refusal.message}</p>
  } else if (refusal) {
    body = (
      <div className="text-[10.5px]" data-testid="mw-unreadable">
        <p role="alert">{refusal.message}</p>
        {!confirmReplace ? (
          <button type="button" className={`${BTN} mt-1`} onClick={() => setConfirmReplace(true)}>Replace with no windows</button>
        ) : (
          <div className="mt-1" data-testid="mw-replace-confirm">
            <p>This deletes the saved windows file from the project folder. The windows in it cannot be recovered.</p>
            <div className="flex gap-2 mt-1">
              <button type="button" className={BTN} disabled={busy} onClick={() => save(0, [], true)}>Delete and start empty</button>
              <button type="button" className={BTN} onClick={() => setConfirmReplace(false)}>Cancel</button>
            </div>
          </div>)}
        {problem && <p role="alert" className="mt-1 text-danger">{problem}</p>}
      </div>)
  } else if (q.error || !q.data) {
    body = <ResultState state={failedReadState(q.error)} reason="The windows could not be read. Try again in a moment." />
  } else {
    const d = q.data
    const full = drafts.length >= d.max_windows
    const wins = drafts.map(toWindow)
    const overlap = crossOverlap(wins)
    const same = sameElementOverlaps(wins)
    const pairsShown = allPairs ? overlap.pairs : overlap.pairs.slice(0, OVERLAP_FOLD)
    const eligible = d.candidates.filter(c => !c.why)
    const known = new Set(d.candidates.map(c => c.name))
    const gone = [...new Set(drafts.map(x => x.component).filter(c => !known.has(c)))]
    const whyOf = new Map(d.candidates.map(c => [c.name, c.why] as const))
    const whys = new Map<string, string[]>()
    for (const c of d.candidates) if (c.why) whys.set(c.why, [...(whys.get(c.why) ?? []), sentenceStart(assetLabel(c.name))])
    body = (
      <>
        <p className="mb-1 text-[10.5px] text-muted">
          Planned outages of one element for whole days, stored with the project. The FMECA and the Monte Carlo read them, so saving a window changes their results (such as LOLE and EUE), and earlier runs become out of date. Other study records only name the windows.
        </p>
        {!d.saved && <p className="mb-1 text-[10.5px]" data-testid="mw-not-saved">Save the project to keep maintenance windows.</p>}
        {drafts.length > 0 && (
          <table className="text-[10.5px]" data-testid="mw-windows">
            <thead><tr className="text-left text-muted">
              <th className="font-medium pr-2 py-1">Element</th><th className="font-medium pr-2">From (month-day)</th>
              <th className="font-medium pr-2">To, included</th><th className="font-medium pr-2">Length</th><th />
            </tr></thead>
            <tbody>
              {drafts.map((w, i) => (
                <tr key={i} className="border-t border-border">
                  <td className="pr-2 py-1">
                    <select aria-label={`Window ${i + 1} element`} className={INPUT} value={w.component}
                      onChange={e => edit(i, { component: e.target.value })}>
                      {/* A stored element that cannot take a window now stays selected, with its reason; saving keeps it. */}
                      {!eligible.some(c => c.name === w.component) && (
                        <option value={w.component} disabled={known.has(w.component)}>
                          {sentenceStart(assetLabel(w.component))} {known.has(w.component) ? `(cannot have a window: it ${whyOf.get(w.component)?.replace(/\.$/, '')})` : '(not in the diagram)'}
                        </option>)}
                      {eligible.map(c => <option key={c.name} value={c.name}>{sentenceStart(assetLabel(c.name))}</option>)}
                    </select></td>
                  {w.aligned ? (<>
                    <td className="pr-2"><input aria-label={`Window ${i + 1} from`} className={`${INPUT} w-20 font-mono`}
                      placeholder="MM-DD" value={w.start} onChange={e => edit(i, { start: e.target.value })} /></td>
                    <td className="pr-2"><input aria-label={`Window ${i + 1} to`} className={`${INPUT} w-20 font-mono`}
                      placeholder="MM-DD" value={w.end} onChange={e => edit(i, { end: e.target.value })} /></td>
                  </>) : (
                    <td colSpan={2} className="pr-2 font-mono text-muted">hours {w.raw.start_h} to {w.raw.end_h}</td>)}
                  <td className="pr-2 text-muted" data-testid="mw-length">{durationWords(toWindow(w))}</td>
                  <td><button type="button" className="text-link underline text-[10px]"
                    onClick={() => change(ds => ds.filter((_, j) => j !== i))}>Remove</button></td>
                </tr>))}
            </tbody>
          </table>)}
        {drafts.length > 1 && !(same.length > 0 && overlap.pairs.length === 0) && (
          <div className="mt-1 text-[10.5px]" data-testid="mw-overlap">
            <p>{overlap.pairs.length === 0 ? 'Overlap: none.' : `Overlap: ${overlap.totalHours} h with 2 or more elements out.`}</p>
            {pairsShown.map(p => (
              <p key={`${p.a}|${p.b}`} className="text-muted" data-testid="mw-overlap-pair">
                {sentenceStart(assetLabel(p.a))} and {sentenceStart(assetLabel(p.b))}: {p.spans.map(spanWords).join(' · ')}
              </p>))}
            {overlap.pairs.length > OVERLAP_FOLD && (
              <button type="button" className="text-link underline text-[10px]" onClick={() => setAllPairs(v => !v)}>
                {allPairs ? 'Show fewer' : `(${overlap.pairs.length - OVERLAP_FOLD} more) Show all`}
              </button>)}
          </div>)}
        {same.map(x => (
          <p key={`${x.first}|${x.second}`} className="mt-1 text-[10.5px] text-danger" data-testid="mw-same-element">
            {sentenceStart(assetLabel(x.component))}: windows {x.first} and {x.second} overlap. Move one of them so they don’t, then save.
          </p>))}
        {gone.length > 0 && (
          <p role="alert" className="mt-1 text-[10.5px]" data-testid="mw-unknown">
            {gone.map(c => sentenceStart(assetLabel(c))).join(', ')} {gone.length === 1 ? 'is' : 'are'} no longer in the diagram.
            The FMECA and the Monte Carlo refuse until the windows naming {gone.length === 1 ? 'it are' : 'them are'} removed.{' '}
            <button type="button" className="text-link underline"
              onClick={() => change(ds => ds.filter(x => known.has(x.component)))}>Remove them</button>
          </p>)}
        <div className="flex items-center gap-2 mt-1">
          <button type="button" className={BTN} disabled={full || eligible.length === 0} data-testid="mw-add"
            onClick={() => change(ds => [...ds, { component: eligible[0].name, start: '01-01', end: '01-01', aligned: true,
              raw: { component: eligible[0].name, start_h: 0, end_h: 24 } }])}>
            Add window
          </button>
          <span className="text-[10px] text-muted">{MW_MAX_WORDS(d.max_windows)} Up to {d.max_per_component} per element. Dates are of a 365-day year. 29 February reads as 28 February.</span>
        </div>
        {[...whys].map(([why, names]) => (
          <p key={why} className="mt-1 text-[10px] text-muted" data-testid="mw-cannot">
            Cannot have a window: {names.join(', ')}. {names.length === 1 ? 'It' : 'Each'} {why.replace(/\.$/, '')}.
          </p>))}
        <div className="flex items-center gap-2 mt-2">
          <button type="button" className={BTN} disabled={busy || !d.saved || stale || same.length > 0} data-testid="mw-save"
            onClick={() => save(base.current, drafts.map(toWindow))}>Save windows</button>
          {stale && (
            <span role="alert" className="text-[10.5px]" data-testid="mw-stale">
              {MW_STALE_WORDS}{' '}
              <button type="button" className="text-link underline" onClick={reload}>Reload</button>
            </span>)}
          {saved && !stale && <span role="status" className="text-[10.5px] text-muted" data-testid="mw-saved">Saved.</span>}
        </div>
        {problem && <p role="alert" className="mt-1 text-[10.5px] text-danger" data-testid="mw-problem">{problem}</p>}
      </>
    )
  }

  return (
    <section className="border border-border rounded p-2 mt-1 bg-bg-2 scroll-mt-2" data-testid="mw-section">
      <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)}
        className="flex w-full items-center gap-1 text-left text-[10px] font-semibold text-muted uppercase tracking-wide focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
        <span aria-hidden="true">{open ? '▾' : '▸'}</span>
        {mwSummaryWords(q.data)}
      </button>
      {open && <div className="mt-1.5">{body}</div>}
    </section>
  )
}
