// DC chain 18 (Expert, Step 4): the site's reliability-block diagram as a
// read-only table. The blocks follow the network, so they are changed in Assets.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import ResultState from '../../components/ResultState'
import { SkeletonLines } from '../../components/Skeleton'
import { resultsApi } from '../../api/simulation'
import { openSectionInExpert, withReturnFrom } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { ISLAND_SOURCE_WORDS } from '../islandWords'
import { assetLabel, sentenceStart } from './investment/financeModel'
import type { FmecaPayload } from './FmecaSection'
import { periodRefusal } from './FmecaPeriods'
import { ccRefusal, ccFixAction } from './CommonCauseSection'
import { failedReadState } from '../../components/ResultState'

export interface RbdRow {
  path: string; depth: number; name: string; kind: string; rule: string
  capacity_mw: number | null; availability: number | null; unavailability: number | null
  downtime_h_per_year: number | null; mttr_hours: number | null; source: string; note: string
}
export interface RbdPayload {
  rows: RbdRow[]
  not_credited: { name: string; capacity_mw: number | null; note: string }[]
}

export const RBD_HEADERS = [
  'Element', 'Kind', 'Rule', 'Capacity (MW)', 'Availability (%)', 'Downtime (h per year)',
  'Repair time (h)', 'Source', 'Note',
] as const

const KIND_WORDS: Record<string, string> = {
  series: 'In series', parallel: 'In parallel', 'k-of-n': 'Some of several', standby: 'Standby',
  component: 'Single element', 'not credited': 'Not credited',
}
const FIGURE_HEADERS = new Set<string>(['Capacity (MW)', 'Availability (%)', 'Downtime (h per year)', 'Repair time (h)'])
const FIG = 'pr-3 text-right font-mono tabular-nums'
const NOT_ESTABLISHED = 'Not established'
// UX (50): a figure cell's "Not established" reads in the text font, not mono.
const figClass = (text: string) => (text === NOT_ESTABLISHED ? 'pr-3 text-right' : FIG)
const FOLD_AFTER = 5
const BOP_NOTE = 'balance-of-plant and protection values are assumed (library defaults, issue 14)'

/** The one chip: a source that the library or an assumption supplied reads Assumed; the rest show nothing. */
export const sourceWords = (source: string) =>
  /assumed|default/i.test(source) ? ISLAND_SOURCE_WORDS.assumed : ''

/** Fixed backend notes in plain words; anything else drops its engine symbols. */
export function noteWords(note: string): string {
  if (!note) return ''
  return note.split('; ').map(part => {
    if (part === BOP_NOTE) return 'Balance-of-plant and protection values are assumed library defaults.'
    const m = /^λ ([\d.e+-]+) \/yr, repair ([\d.e+-]+) h$/.exec(part)
    if (m) return `Failure rate ${m[1]} per year, repair ${m[2]} h.`
    return sentenceStart(assetLabel(part).replace(/λ/g, 'failure rate').replace(/\s\/yr/g, ' per year'))
  }).join(' ').replace(/\.\./g, '.')
}

/** The backend's rule text in words, one per block kind (series, parallel, k of n, threshold, standby). */
export function ruleWords(rule: string): string {
  if (!rule) return ''
  if (rule === 'all up') return 'All must be up'
  if (rule === 'any up') return 'Any one must be up'
  let m = /^≥ ([\d.e+-]+) MW of (\d+)$/.exec(rule)
  if (m) return `At least ${m[1]} MW from ${m[2]}`
  m = /^(\d+) of (\d+)$/.exec(rule)
  if (m) return `At least ${m[1]} of ${m[2]}`
  m = /^1 \+ 1 cold standby, changeover fails ([\d.e+-]+) per demand$/.exec(rule)
  if (m) return `One spare, switch-over fails ${m[1]} per demand`
  return sentenceStart(rule)
}

const num = (v: number | null, digits = 2) =>
  v == null || !Number.isFinite(v) ? NOT_ESTABLISHED : String(Number(v.toPrecision(digits + 2)))

export function summaryWords(d: RbdPayload | undefined): string {
  if (!d) return 'Reliability block diagram'
  const blocks = d.rows.filter(r => r.kind !== 'not credited').length
  return `Reliability block diagram · ${blocks} blocks · ${d.not_credited.length} not credited`
}

export default function RbdSection() {
  const currentProject = useUIStore(s => s.currentProject)
  const [open, setOpen] = useState(false)
  const [all, setAll] = useState(false)
  // The FMECA payload carries the table (one source, one refusal); the same query the FMECA section reads.
  const q = useQuery<FmecaPayload>({
    queryKey: nk(currentProject, 'results', 'fmeca'),
    queryFn: () => resultsApi.getFmeca(),
    retry: false,
  })
  const { error, isLoading } = q
  const data: RbdPayload | undefined = q.data
    ? { rows: q.data.rbd_rows ?? [], not_credited: q.data.not_credited ?? [] } : undefined
  const groupRefusal = ccRefusal(error)
  const refused = !groupRefusal && isAxiosError(error) && error.response?.status === 422
  const rows = data?.rows ?? []
  const tree = rows.filter(r => r.kind !== 'not credited')
  const nc = data?.not_credited ?? []
  const refusedPeriod = periodRefusal(error)
  const shownNc = all ? nc : nc.slice(0, FOLD_AFTER)

  let body
  if (isLoading) body = <SkeletonLines what="the diagram" testId="rbd-loading" />
  else if (groupRefusal) {
    body = <ResultState state="not_applicable" reason={groupRefusal.message} action={ccFixAction(groupRefusal)} />
  } else if (refused) {
    body = <ResultState state="not_applicable"
      reason={refusedPeriod
        ? `Every investment period with critical load needs a diagram: ${refusedPeriod}.`
        : 'The diagram needs exactly one bus marked as the critical load, and this network has none or several.'} />
  } else if (error) {
    body = <ResultState state={failedReadState(error)} reason="The diagram could not be read. Try again in a moment." />
  } else {
    body = (
      <>
        <p className="mb-1 text-[10.5px] text-muted" data-testid="rbd-follows">
          {q.data?.period != null && `The diagram is that of investment period ${q.data.period}. `}
          Blocks follow the network. Change them in{' '}
          <button type="button" data-testid="rbd-assets-link"
            onClick={() => withReturnFrom(() => openSectionInExpert('assets'), 'FMEA')}
            className="text-link underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
            Assets ›
          </button>
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-[10.5px]" data-testid="rbd-table">
            <thead><tr>{RBD_HEADERS.map(h => (
              <th key={h} className={`${FIGURE_HEADERS.has(h) ? 'text-right' : 'text-left'} font-medium text-muted py-1 pr-3 whitespace-nowrap`}>{h}</th>))}</tr></thead>
            <tbody>
              {tree.map(r => (
                <tr key={r.path} className="border-t border-border">
                  <td className="py-1 pr-3" style={{ paddingLeft: `${r.depth * 12}px` }}>{sentenceStart(assetLabel(r.name))}</td>
                  <td className="pr-3">{KIND_WORDS[r.kind] ?? 'Other'}</td>
                  <td className="pr-3">{ruleWords(r.rule)}</td>
                  {[num(r.capacity_mw), r.availability == null ? NOT_ESTABLISHED : num(r.availability * 100, 3),
                    num(r.downtime_h_per_year), num(r.mttr_hours)].map((t, i) => (
                    <td key={i} className={figClass(t)}>{t}</td>))}
                  <td className="pr-3">{sourceWords(r.source) && (
                    <span className="rounded border border-border-2 px-1">{sourceWords(r.source)}</span>)}</td>
                  <td className="pr-3">{noteWords(r.note)}</td>
                </tr>))}
            </tbody>
          </table>
        </div>
        {nc.length > 0 && (
          <div className="mt-2" data-testid="rbd-not-credited">
            <h4 className="text-[10px] font-semibold text-muted uppercase tracking-wide">Not credited</h4>
            <ul className="text-[10.5px]">
              {shownNc.map(u => (
                <li key={u.name}>{sentenceStart(assetLabel(u.name))}{u.note ? `: ${noteWords(u.note)}` : ''}</li>))}
            </ul>
            {!all && nc.length > FOLD_AFTER && (
              <button type="button" onClick={() => setAll(true)}
                className="mt-1 text-[10.5px] text-link underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
                ({nc.length - FOLD_AFTER} more) Show all
              </button>)}
          </div>
        )}
      </>
    )
  }
  return (
    <section className="border border-border rounded p-2 mt-1 bg-bg-2" data-testid="rbd-section">
      <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)}
        className="flex w-full items-center gap-1 text-left text-[10px] font-semibold text-muted uppercase tracking-wide focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
        <span aria-hidden="true">{open ? '▾' : '▸'}</span>
        {summaryWords(data)}
      </button>
      {open && <div className="mt-1.5">{body}</div>}
    </section>
  )
}
