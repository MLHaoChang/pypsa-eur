// DC chain 72 (Expert, Step 4): the project's common-cause groups, which the
// FMECA and the adequacy Monte Carlo read (GET/PUT /results/fmeca/common_cause).
// A save states the version it was made against; a 409 asks for a reload.
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { create } from 'zustand'
import ResultState, { type ResultAction } from '../../components/ResultState'
import { SkeletonLines } from '../../components/Skeleton'
import { resultsApi, type CommonCauseGroup, type CommonCausePayload } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { COMMON_CAUSE_SECTION } from '../../layout/flowNavigation'
import { nk } from '../../utils/queryKeys'
import { assetLabel, sentenceStart } from './investment/financeModel'
import { failedReadState } from '../../components/ResultState'

export const CC_KIND_WORDS: Record<string, string> = {
  gas_supply: 'Gas supply', shared_switchgear: 'Shared switchgear', shared_cooling: 'Shared cooling',
}
export const BETA_LABEL = 'Beta (0 to below 1)'
export const MAX_GROUPS_WORDS = (n: number) => `Up to ${n} groups.`

/** A typed refusal of the groups (`cc_*` kind) with the backend's message, or null. */
export function ccRefusal(err: unknown): { kind: string; message: string } | null {
  if (!isAxiosError(err)) return null
  const d = err.response?.data?.detail
  if (d && typeof d === 'object' && typeof d.error_kind === 'string' && d.error_kind.startsWith('cc_')) {
    return { kind: d.error_kind, message: String(d.message ?? '') }
  }
  return null
}

// A refused groups file that only "Replace with no groups" can clear.
export const CC_REPLACEABLE = new Set(['cc_sidecar_unreadable', 'cc_sidecar_schema_unknown'])
// Refusals about the project folder, not the groups: the editor cannot fix them.
export const CC_NOT_FIXABLE_HERE = new Set(['cc_lock_unsafe', 'cc_no_project_folder'])
export const CC_DIAGRAM = new Set(['cc_no_diagram', 'cc_diagram_invalid'])
// UX (51) 8: no control here marks the bus, so the words say where it is done.
export const NO_DIAGRAM_WORDS =
  'Groups need the diagram, and the diagram needs exactly one critical bus. Select the bus on the map and tick “Critical bus” in its properties.'
// review-ux: a link is marked “›”.
export const CC_LINK_LABEL = 'Common-cause groups ›'
export const STALE_WORDS = 'The groups changed since you opened them. Reload shows them and drops your unsaved changes.'
/** Members shown before "(N more) Show all" folds the rest (UX (51) 2). */
export const MEMBERS_SHOWN = 5

// A request from the FMECA or RBD pointer: unfold the box and scroll to it (request-then-scroll).
const useOpenRequest = create<{ seq: number }>(() => ({ seq: 0 }))
export const openCommonCause = () => useOpenRequest.setState(s => ({ seq: s.seq + 1 }))

/** The FMECA or RBD pointer to the editor for a group refusal: only when the editor can fix it (UX (51) 7). */
export function ccFixAction(r: { kind: string }): ResultAction | undefined {
  return CC_NOT_FIXABLE_HERE.has(r.kind) ? undefined : { label: CC_LINK_LABEL, onClick: openCommonCause }
}

/** One visible line per distinct reason an element cannot join (UX (51) 1). */
export function cannotJoinLines(candidates: { name: string; why: string | null }[]): string[] {
  const byWhy = new Map<string, string[]>()
  for (const c of candidates) if (c.why) byWhy.set(c.why, [...(byWhy.get(c.why) ?? []), sentenceStart(assetLabel(c.name))])
  return [...byWhy].map(([why, names]) =>
    `Cannot join: ${names.join(', ')}. ${names.length === 1 ? 'It' : 'Each'} ${why.replace(/\.$/, '')}.`)
}

export function summaryWords(d: CommonCausePayload | undefined): string {
  if (!d) return 'Common-cause groups'
  const n = d.groups.length
  const bad = Object.keys(d.unknown_members ?? {}).length
  return `Common-cause groups · ${n} ${n === 1 ? 'group' : 'groups'}${bad ? ` · ${bad} ${bad === 1 ? 'needs' : 'need'} fixing` : ''}`
}

interface Draft { name: string; kind: string; members: string[]; beta: string }

const toDraft = (g: CommonCauseGroup): Draft => ({ ...g, members: [...g.members], beta: String(g.beta) })
// The beta box sends what was typed: the server judges the number (422 cc_beta_out_of_range).
const toGroup = (d: Draft): CommonCauseGroup => ({
  name: d.name, kind: d.kind, members: d.members, beta: d.beta.trim() === '' ? NaN : Number(d.beta),
})

const INPUT = 'bg-bg border border-border rounded px-1.5 py-0.5 text-[10.5px] focus:outline-none focus:border-accent'
const BTN = 'inline-flex items-center gap-1 px-2 py-1 border border-border-2 rounded text-[10px] font-semibold text-text hover:border-border-3 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]'

export default function CommonCauseSection() {
  const currentProject = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const key = nk(currentProject, 'results', 'fmeca', 'common_cause')
  const [open, setOpen] = useState(false)
  const q = useQuery<CommonCausePayload>({ queryKey: key, queryFn: () => resultsApi.getCommonCause(), retry: false })
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const [stale, setStale] = useState(false)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [confirmReplace, setConfirmReplace] = useState(false)
  const [showAll, setShowAll] = useState<Set<number>>(new Set())
  const box = useRef<HTMLElement>(null)
  const seq = useOpenRequest(s => s.seq)
  const seen = useRef(seq)
  const [scrollPending, setScrollPending] = useState(false)
  useEffect(() => {
    if (seq !== seen.current) { seen.current = seq; setOpen(true); setScrollPending(true) }
  }, [seq])
  // The same from another page: the request waits until this box is on screen.
  const sectionRequest = useUIStore(s => s.resultsSectionRequest)
  const clearSectionRequest = useUIStore(s => s.clearResultsSectionRequest)
  useEffect(() => {
    if (sectionRequest === COMMON_CAUSE_SECTION) { clearSectionRequest(); setOpen(true); setScrollPending(true) }
  }, [sectionRequest, clearSectionRequest])
  useEffect(() => {
    if (scrollPending && open) { box.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }); setScrollPending(false) }
  }, [scrollPending, open])
  // The version the drafts were read at, and whether the user changed them since: a refetch
  // (focus, another save) never overwrites unsaved drafts; a newer version marks them stale.
  const base = useRef(0)
  const dirty = useRef(false)
  const load = (data: CommonCausePayload) => {
    dirty.current = false; base.current = data.version
    setDrafts(data.groups.map(toDraft)); setStale(false); setShowAll(new Set())
  }
  useEffect(() => { dirty.current = false; setSaved(false); setProblem(null); setConfirmReplace(false) }, [currentProject])
  useEffect(() => {
    if (!q.data) return
    if (!dirty.current) load(q.data)
    else if (q.data.version !== base.current) setStale(true)
  }, [q.data]) // eslint-disable-line react-hooks/exhaustive-deps
  const change = (f: (ds: Draft[]) => Draft[]) => { dirty.current = true; setSaved(false); setDrafts(f) }

  const save = async (expected: number, groups: CommonCauseGroup[], replace = false) => {
    setBusy(true); setProblem(null); setSaved(false)
    try {
      await resultsApi.putCommonCause(expected, groups, replace)
      dirty.current = false
      setSaved(true); setConfirmReplace(false)
      await qc.invalidateQueries({ queryKey: nk(currentProject, 'results', 'fmeca') })
    } catch (e) {
      const r = ccRefusal(e)
      if (r?.kind === 'cc_version_changed') setStale(true)
      else setProblem(r?.message || 'The groups could not be saved. Try again in a moment.')
    } finally { setBusy(false) }
  }
  // Set the drafts from the refetch itself: an unchanged payload keeps its reference.
  const reload = async () => {
    const r = await q.refetch()
    if (r.data) load(r.data)
  }
  const edit = (i: number, patch: (d: Draft) => Partial<Draft>) =>
    change(ds => ds.map((d, j) => (j === i ? { ...d, ...patch(d) } : d)))
  const toggle = (i: number, m: string) => {
    edit(i, d => ({ members: d.members.includes(m) ? d.members.filter(x => x !== m) : [...d.members, m] }))
  }

  const refusal = ccRefusal(q.error)
  let body
  if (q.isLoading) body = <SkeletonLines what="the groups" testId="cc-loading" />
  else if (refusal && CC_DIAGRAM.has(refusal.kind)) {
    body = <ResultState state="not_applicable"
      reason={refusal.kind === 'cc_no_diagram' ? NO_DIAGRAM_WORDS : refusal.message} />
  } else if (refusal && !CC_REPLACEABLE.has(refusal.kind)) {
    // A folder refusal (lock link, no folder): the message names it; nothing here clears it.
    body = <p role="alert" className="text-[10.5px]" data-testid="cc-refused">{refusal.message}</p>
  } else if (refusal) {
    body = (
      <div className="text-[10.5px]" data-testid="cc-unreadable">
        <p role="alert">{refusal.message}</p>
        {!confirmReplace ? (
          <button type="button" className={`${BTN} mt-1`} onClick={() => setConfirmReplace(true)}>
            Replace with no groups
          </button>
        ) : (
          // UX (51) 3: the replace discards the stored file, so it is confirmed by name.
          // An unreadable file has no version to state: the replace flag stands for it (expected 0).
          <div className="mt-1" data-testid="cc-replace-confirm">
            <p>This deletes the saved groups file from the project folder. The groups in it cannot be recovered.</p>
            <div className="flex gap-2 mt-1">
              <button type="button" className={BTN} disabled={busy} onClick={() => save(0, [], true)}>Delete and start empty</button>
              <button type="button" className={BTN} onClick={() => setConfirmReplace(false)}>Cancel</button>
            </div>
          </div>)}
        {problem && <p role="alert" className="mt-1 text-danger">{problem}</p>}
      </div>)
  } else if (isAxiosError(q.error) && q.error.response?.status === 422) {
    body = <ResultState state="not_applicable" reason={NO_DIAGRAM_WORDS} />
  } else if (q.error || !q.data) {
    body = <ResultState state={failedReadState(q.error)} reason="The groups could not be read. Try again in a moment." />
  } else {
    const d = q.data
    const full = drafts.length >= d.max_groups
    const known = new Set(d.candidates.map(c => c.name))
    body = (
      <>
        <p className="mb-1 text-[10.5px] text-muted">
          Elements that fail together from one shared cause. The FMECA and the Monte Carlo read them.
        </p>
        {!d.saved && <p className="mb-1 text-[10.5px]" data-testid="cc-not-saved">Save the project to keep common-cause groups.</p>}
        <table className="text-[10.5px]" data-testid="cc-groups">
          <thead><tr className="text-left text-muted">
            <th className="font-medium pr-2 py-1">Name</th><th className="font-medium pr-2">Kind</th>
            <th className="font-medium pr-2">{BETA_LABEL}</th><th className="font-medium pr-2">Members</th><th />
          </tr></thead>
          <tbody>
            {drafts.map((g, i) => (
              <tr key={i} className="border-t border-border">
                <td className="pr-2 py-1"><input aria-label={`Group ${i + 1} name`} className={`${INPUT} w-36`}
                  value={g.name} onChange={e => edit(i, () => ({ name: e.target.value }))} /></td>
                <td className="pr-2"><select aria-label={`Group ${i + 1} kind`} className={INPUT} value={g.kind}
                  onChange={e => edit(i, () => ({ kind: e.target.value }))}>
                  {d.kinds.map(k => <option key={k} value={k}>{CC_KIND_WORDS[k] ?? sentenceStart(k.replace(/_/g, ' '))}</option>)}
                </select></td>
                <td className="pr-2"><input aria-label={`Group ${i + 1} ${BETA_LABEL}`} inputMode="decimal"
                  className={`${INPUT} w-20 text-right font-mono`} value={g.beta}
                  onChange={e => edit(i, () => ({ beta: e.target.value }))} /></td>
                <td className="pr-2">{g.members.length}</td>
                <td><button type="button" className="text-link underline text-[10px]"
                  onClick={() => { setShowAll(new Set()); change(ds => ds.filter((_, j) => j !== i)) }}>Remove</button></td>
              </tr>))}
          </tbody>
        </table>
        {drafts.map((g, i) => {
          // Members the network no longer has (renamed or deleted since the save): the grid cannot show them.
          // Same rule as the backend's unknown_members: a member that is not a diagram candidate.
          const gone = g.members.filter(m => !known.has(m))
          if (gone.length === 0) return null
          const folded = gone.length > MEMBERS_SHOWN && !showAll.has(i)
          const shown = folded ? gone.slice(0, MEMBERS_SHOWN) : gone
          return (
            <div key={i} className="mt-1 text-[10.5px]" data-testid="cc-unknown">
              <p role="alert">
                “{g.name || `Group ${i + 1}`}” names elements no longer in the diagram: {shown.map(m => sentenceStart(assetLabel(m))).join(', ')}
                {folded ? ` (${gone.length - MEMBERS_SHOWN} more)` : ''}.
                The FMECA and the Monte Carlo refuse until they are removed.
              </p>
              <div className="flex gap-2">
                {folded && (
                  <button type="button" className="text-link underline"
                    onClick={() => setShowAll(s => new Set(s).add(i))}>Show all</button>)}
                <button type="button" className="text-link underline"
                  onClick={() => edit(i, d => ({ members: d.members.filter(m => !gone.includes(m)) }))}>Remove them</button>
              </div>
            </div>)
        })}
        <div className="flex items-center gap-2 mt-1">
          <button type="button" className={BTN} disabled={full} data-testid="cc-add"
            onClick={() => { change(ds => [...ds, { name: `Group ${ds.length + 1}`, kind: d.kinds[0], members: [], beta: '0.1' }]) }}>
            Add group
          </button>
          <span className="text-[10px] text-muted">{MAX_GROUPS_WORDS(d.max_groups)}</span>
        </div>
        {drafts.length > 0 && (
          // Members: elements down, groups across; the box scrolls, the element column stays.
          <div className="mt-2 max-h-64 overflow-auto border border-border rounded" data-testid="cc-grid">
            <table className="text-[10.5px] border-separate border-spacing-0">
              <thead><tr>
                <th className="sticky left-0 top-0 z-20 bg-bg-2 text-left font-medium text-muted px-2 py-1">Element</th>
                {drafts.map((g, i) => (
                  <th key={i} className="sticky top-0 z-10 bg-bg-2 font-medium text-muted px-2 whitespace-nowrap">
                    {g.name || `Group ${i + 1}`}</th>))}
              </tr></thead>
              <tbody>
                {d.candidates.map(c => (
                  <tr key={c.name}>
                    <th scope="row" className="sticky left-0 z-10 bg-bg-2 text-left font-normal px-2 py-0.5 whitespace-nowrap border-t border-border"
                    >
                      {sentenceStart(assetLabel(c.name))}{c.why && <span className="text-muted"> (cannot join)</span>}
                    </th>
                    {drafts.map((g, i) => (
                      <td key={i} className="text-center border-t border-border">
                        <input type="checkbox" aria-label={`${assetLabel(c.name)} in ${g.name || `group ${i + 1}`}`}
                          disabled={!!c.why} checked={g.members.includes(c.name)} onChange={() => toggle(i, c.name)} />
                      </td>))}
                  </tr>))}
              </tbody>
            </table>
          </div>)}
        {drafts.length > 0 && cannotJoinLines(d.candidates).map(line => (
          <p key={line} className="mt-1 text-[10px] text-muted" data-testid="cc-cannot-join">{line}</p>))}
        <div className="flex items-center gap-2 mt-2">
          <button type="button" className={BTN} disabled={busy || !d.saved || stale} data-testid="cc-save"
            onClick={() => save(base.current, drafts.map(toGroup))}>Save groups</button>
          {stale && (
            <span role="alert" className="text-[10.5px]" data-testid="cc-stale">
              {STALE_WORDS}{' '}
              <button type="button" className="text-link underline" onClick={reload}>Reload</button>
            </span>)}
          {saved && !stale && <span role="status" className="text-[10.5px] text-muted" data-testid="cc-saved">Saved.</span>}
        </div>
        {problem && <p role="alert" className="mt-1 text-[10.5px] text-danger" data-testid="cc-problem">{problem}</p>}
      </>
    )
  }

  return (
    <section ref={box} className="border border-border rounded p-2 mt-1 bg-bg-2 scroll-mt-2" data-testid="cc-section">
      <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)}
        className="flex w-full items-center gap-1 text-left text-[10px] font-semibold text-muted uppercase tracking-wide focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
        <span aria-hidden="true">{open ? '▾' : '▸'}</span>
        {summaryWords(q.data)}
      </button>
      {open && <div className="mt-1.5">{body}</div>}
    </section>
  )
}
