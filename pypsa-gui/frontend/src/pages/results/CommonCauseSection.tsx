// DC chain 72 (Expert, Step 4): the project's common-cause groups, which the
// FMECA and the adequacy Monte Carlo read (GET/PUT /results/fmeca/common_cause).
// A save states the version it was made against; a 409 asks for a reload.
import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import ResultState from '../../components/ResultState'
import { SkeletonLines } from '../../components/Skeleton'
import { resultsApi, type CommonCauseGroup, type CommonCausePayload } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { assetLabel, sentenceStart } from './investment/financeModel'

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
export const NO_DIAGRAM_WORDS =
  'Groups need the diagram, and the diagram needs exactly one bus marked as the critical load.'

/** The reason a FMECA or RBD refusal by the groups shows, pointing to the editor when it can fix it. */
export function ccRefusalReason(r: { kind: string; message: string }): string {
  return CC_NOT_FIXABLE_HERE.has(r.kind) ? r.message : `${r.message} Fix it under Common-cause groups.`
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
  useEffect(() => { if (q.data) { setDrafts(q.data.groups.map(toDraft)); setStale(false) } }, [q.data])

  const save = async (expected: number, groups: CommonCauseGroup[], replace = false) => {
    setBusy(true); setProblem(null)
    try {
      await resultsApi.putCommonCause(expected, groups, replace)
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
    if (r.data) { setDrafts(r.data.groups.map(toDraft)); setStale(false) }
  }
  const edit = (i: number, patch: Partial<Draft>) =>
    setDrafts(ds => ds.map((d, j) => (j === i ? { ...d, ...patch } : d)))
  const toggle = (i: number, m: string) => {
    const has = drafts[i].members.includes(m)
    edit(i, { members: has ? drafts[i].members.filter(x => x !== m) : [...drafts[i].members, m] })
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
      <div role="alert" className="text-[10.5px]" data-testid="cc-unreadable">
        <p>{refusal.message}</p>
        <button type="button" className={`${BTN} mt-1`} disabled={busy} onClick={() => save(0, [], true)}>
          Replace with no groups
        </button>
        {problem && <p className="mt-1 text-danger">{problem}</p>}
      </div>)
  } else if (isAxiosError(q.error) && q.error.response?.status === 422) {
    body = <ResultState state="not_applicable" reason={NO_DIAGRAM_WORDS} />
  } else if (q.error || !q.data) {
    body = <ResultState state="unavailable" reason="The groups could not be read. Try again in a moment." />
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
                  value={g.name} onChange={e => edit(i, { name: e.target.value })} /></td>
                <td className="pr-2"><select aria-label={`Group ${i + 1} kind`} className={INPUT} value={g.kind}
                  onChange={e => edit(i, { kind: e.target.value })}>
                  {d.kinds.map(k => <option key={k} value={k}>{CC_KIND_WORDS[k] ?? sentenceStart(k.replace(/_/g, ' '))}</option>)}
                </select></td>
                <td className="pr-2"><input aria-label={`Group ${i + 1} ${BETA_LABEL}`} inputMode="decimal"
                  className={`${INPUT} w-20 text-right font-mono`} value={g.beta}
                  onChange={e => edit(i, { beta: e.target.value })} /></td>
                <td className="pr-2">{g.members.length}</td>
                <td><button type="button" className="text-link underline text-[10px]"
                  onClick={() => setDrafts(ds => ds.filter((_, j) => j !== i))}>Remove</button></td>
              </tr>))}
          </tbody>
        </table>
        {drafts.map((g, i) => {
          // Members the network no longer has (renamed or deleted since the save): the grid cannot show them.
          // Same rule as the backend's unknown_members: a member that is not a diagram candidate.
          const gone = g.members.filter(m => !known.has(m))
          return gone.length > 0 && (
            <p key={i} role="alert" className="mt-1 text-[10.5px]" data-testid="cc-unknown">
              {g.name || `Group ${i + 1}`} names elements no longer in the diagram: {gone.join(', ')}.
              The FMECA and the Monte Carlo refuse until they are removed.{' '}
              <button type="button" className="text-link underline"
                onClick={() => edit(i, { members: g.members.filter(m => !gone.includes(m)) })}>Remove them</button>
            </p>)
        })}
        <div className="flex items-center gap-2 mt-1">
          <button type="button" className={BTN} disabled={full} data-testid="cc-add"
            onClick={() => setDrafts(ds => [...ds, { name: `Group ${ds.length + 1}`, kind: d.kinds[0], members: [], beta: '0.1' }])}>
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
                      title={c.why ? sentenceStart(c.why) : undefined}>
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
        <div className="flex items-center gap-2 mt-2">
          <button type="button" className={BTN} disabled={busy || !d.saved || stale} data-testid="cc-save"
            onClick={() => save(d.version, drafts.map(toGroup))}>Save groups</button>
          {stale && (
            <span role="alert" className="text-[10.5px]" data-testid="cc-stale">
              The groups changed since you opened them.{' '}
              <button type="button" className="text-link underline" onClick={reload}>Reload</button>
            </span>)}
        </div>
        {problem && <p role="alert" className="mt-1 text-[10.5px] text-danger" data-testid="cc-problem">{problem}</p>}
      </>
    )
  }

  return (
    <section className="border border-border rounded p-2 mt-1 bg-bg-2" data-testid="cc-section">
      <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)}
        className="flex w-full items-center gap-1 text-left text-[10px] font-semibold text-muted uppercase tracking-wide focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
        <span aria-hidden="true">{open ? '▾' : '▸'}</span>
        {summaryWords(q.data)}
      </button>
      {open && <div className="mt-1.5">{body}</div>}
    </section>
  )
}
