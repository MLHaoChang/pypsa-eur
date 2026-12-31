// DC chain 16: the FMECA worksheet from the site's reliability-block diagram
// (GET /results/fmeca), under the FMEA worksheet. Expert reads the whole table
// in the xlsx's column order and words (backend `fmeca.COLUMNS`); Guided reads
// the single points of failure as sentences. Read-only: nothing to complete.
import { noDiagramWords } from './diagramRefusal'
import { useState } from 'react'
import type { UseQueryResult } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { useUIStore } from '../../store/uiStore'
import ResultState from '../../components/ResultState'
import { SkeletonLines } from '../../components/Skeleton'
import { Term } from '../hubDesign/shared/Term'
import { assetLabel, sentenceStart } from './investment/financeModel'
import { CRITICALITY_PER_YEAR_LABEL } from './fmea'
import { FmecaDownload, useFmeca } from '../../components/downloads/FmecaDownload'
import { RamSummary } from './RamSummary'
import LeftOutLine, { type LeftOut } from './LeftOutLine'
import RbdSection from './RbdSection'
import { atStage, DamageByStage, euros, RamStages } from './RamStages'
import MaintenanceSection from './MaintenanceSection'
import CommonCauseSection, { ccRefusal, ccFixAction } from './CommonCauseSection'
import { failedReadState } from '../../components/ResultState'

export interface FmecaRow {
  mode_id: string
  name: string
  role: string
  failure_mode: string
  effect: string
  spof: boolean
  lowest_cut_order: number | string | null
  occurrence_per_year: number | null
  severity_eur: number | null
  detection: number
  criticality_eur_per_year: number | null
  sweep_criticality_eur_per_year: number | null
  sweep_criticality_basis: string | null
  recommendation: string | null
}

/** One stage of a plan built in stages; `refused` says why it has no diagram, without figures then. */
export interface RamStage extends Partial<Pick<FmecaPayload, 'rows' | 'spofs' | 'truncated' | 'capped' | 'rbd_rows' | 'not_credited'>> {
  stage: number | string
  years: number
  critical_peak_mw?: number
  downtime_h_per_year?: number
  refused?: string
  /** Saved common-cause groups with fewer than two members in this stage's diagram. */
  common_cause_not_applied?: string[]
  /** Saved groups counted without the members that this stage's diagram does not hold. */
  common_cause_partial?: { group: string; not_in_diagram: string[] }[]
}

export interface FmecaPayload {
  /** E4-55, a plan built in stages only: the worst stage, whose figures lead, and every stage's own. */
  stage?: number | string
  stages?: RamStage[]
  damage_by_stage?: { mode_id: string; name: string; failure_mode: string; eur_per_year: (number | null)[]; total_eur: number | null }[]
  damage_text?: string
  /** Which stages do not count every saved common-cause group in full; absent when all do. */
  common_cause_text?: string
  rows: FmecaRow[]
  spofs: string[]
  voll_eur_per_mwh: number | null
  truncated: boolean
  /** A block too wide to search in full: its rows read 'not established'. */
  capped?: boolean
  max_cut_order: number
  /** The electrical model marks other loads as critical than the network does; absent otherwise. */
  critical_load_note?: string
  sweep_reference: 'current' | 'other_solve' | 'stale' | 'unknown' | 'none'
  /** What an out-of-date study sized and these rows leave out (dc-expert 02). */
  left_out?: LeftOut
  /** DC chain 18: the reliability-block diagram's table rows and the units it does not credit. */
  rbd_rows?: import('./RbdSection').RbdRow[]
  not_credited?: { name: string; capacity_mw: number | null; note: string }[]
}

/** The table's headers, in the xlsx's order (UX 40, condition 3). */
export const FMECA_HEADERS = [
  'Element', 'Role', 'Failure mode', 'Effect', 'Single point of failure', 'Lowest cut-set order',
  'Occurrence (per year)', 'Severity (€)', 'Detection (1 to 10)', CRITICALITY_PER_YEAR_LABEL,
  'Criticality from the contingency sweep (€ per year)', 'Contingency sweep basis', 'Recommendation',
] as const

/** The key under the table (UX 40, condition 4). */
export const FMECA_KEY = [
  'Detection: 1 means the failure is always noticed before it matters. 10 means only the demand finds it.',
  `${CRITICALITY_PER_YEAR_LABEL}: the yearly cost of the critical load this element leaves unserved in the `
    + 'reliability diagram, an upper bound that loses the full critical peak for the expected outage hours.',
  'Criticality from the contingency sweep: what the last contingency sweep measured by switching this '
    + 'connection off and re-running the plan, on its own basis. It is shown only while the sweep is up to date.',
  'Lowest cut-set order: how many failures, this one included, take the supply to the critical load down. '
    + '1 means a single point of failure.',
] as const

const ROLE_WORDS: Record<string, string> = {
  generation: 'Generation',
  storage: 'Storage',
  conversion: 'Conversion',
  branch: 'Connection',
  'balance of plant': 'Balance of plant',
  protection: 'Protection',
  'standby spare': 'Standby spare',
  changeover: 'Changeover',
  'common cause': 'Common cause',
}

export const roleWords = (role: string) => ROLE_WORDS[role] ?? 'Other equipment'

const SWEEP_MISSING: Record<FmecaPayload['sweep_reference'], string> = {
  current: 'Not switched off in the sweep',
  other_solve: 'Sweep of an earlier state',
  stale: 'Sweep out of date',
  unknown: 'Sweep date unknown',
  none: 'No contingency sweep run',
}

/** Guided (UX 40, condition 2): two sentences per single point of failure. */
export function spofSentences(rows: FmecaRow[]): string[] {
  const spofs = rows.filter(r => r.spof)
  if (spofs.length === 0) return ['No single element can cut supply to the critical load.']
  return spofs.map(r => {
    const rec = (r.recommendation ?? '').replace(/\.$/, '')
    const fix = rec ? ` ${sentenceStart(rec)}.` : ''
    return `${sentenceStart(assetLabel(r.name))} alone can cut supply to the critical load.${fix}`
  })
}

const FOLD_AFTER = 5

function cutOrderText(v: FmecaRow['lowest_cut_order']): string {
  if (v === null) return 'Not in any cut set'
  if (v === 'not established') return 'Not established'
  if (typeof v === 'string') return `More than ${v.replace(/^>/, '')}`
  return String(v)
}

const textCell = 'py-1 pr-2 text-left align-top'
const figCell = 'py-1 pr-2 text-right font-mono align-top whitespace-nowrap'
const missCell = 'py-1 pr-2 text-right text-muted align-top'
const stickyCell = 'sticky left-0 z-[1] bg-bg-2'

function Euro({ v, missing }: { v: number | null; missing: string }) {
  return v === null
    ? <td className={missCell}>{missing}</td>
    : <td className={figCell}>{euros(v)}</td>
}

function ExpertTable({ data }: { data: FmecaPayload }) {
  const notPriced = data.voll_eur_per_mwh === null ? 'Not priced: no value of lost load set' : 'Not known'
  return (
    <>
      <div className="overflow-x-auto max-w-full" data-testid="fmeca-scroll">
        <table className="text-[10.5px] min-w-max" data-testid="fmeca-table">
          <thead>
            <tr className="text-muted border-b border-border">
              {FMECA_HEADERS.map((h, i) => (
                <th key={h} scope="col"
                  className={`py-1 pr-2 font-semibold ${i === 0 ? `${stickyCell} text-left` : i >= 6 && i <= 10 ? 'text-right' : 'text-left'}`}>
                  {h === 'Lowest cut-set order' ? <Term k="fmeca_cut_order">{h}</Term> : h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.rows ?? []).map(r => (
              <tr key={r.mode_id} className="border-b border-border/40">
                <th scope="row" className={`${textCell} ${stickyCell} font-normal`}>{assetLabel(r.name)}</th>
                <td className={textCell}>{roleWords(r.role)}</td>
                <td className={textCell}>{r.failure_mode}</td>
                <td className={`${textCell} min-w-[16rem]`}>{r.effect}</td>
                <td className={textCell}>{r.spof ? 'Yes' : 'No'}</td>
                <td className={textCell}>{cutOrderText(r.lowest_cut_order)}</td>
                {r.occurrence_per_year === null
                  ? <td className={missCell}>Not known: no outage data</td>
                  : <td className={figCell}>{r.occurrence_per_year.toPrecision(3)}</td>}
                <Euro v={r.severity_eur} missing={r.occurrence_per_year === null ? 'Not known: no outage data' : notPriced} />
                <td className={figCell}>{r.detection}</td>
                <Euro v={r.criticality_eur_per_year} missing={notPriced} />
                <Euro v={r.sweep_criticality_eur_per_year}
                  missing={r.sweep_criticality_basis ? 'On another basis' : SWEEP_MISSING[data.sweep_reference]} />
                <td className={textCell}>{r.sweep_criticality_basis ?? 'None'}</td>
                <td className={`${textCell} min-w-[16rem]`}>{r.recommendation ? sentenceStart(r.recommendation) : 'None needed: not a single point of failure'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="mt-1.5 flex flex-col gap-0.5 text-[9.5px] text-muted" data-testid="fmeca-key">
        {FMECA_KEY.map(k => <li key={k}>{k}</li>)}
        {data.truncated && (
          <li>Cut sets of more than {data.max_cut_order} failures were not all listed. An element
            whose smallest cut set is larger reads “More than {data.max_cut_order}”.</li>
        )}
        {data.capped && (
          <li>One block has too many combinations to search in full. Its elements read “Not established”
            unless they are a single point of failure.</li>
        )}
      </ul>
    </>
  )
}

function GuidedSentences({ rows }: { rows: FmecaRow[] }) {
  const [all, setAll] = useState(false)
  const lines = spofSentences(rows)
  const shown = all ? lines : lines.slice(0, FOLD_AFTER)
  return (
    <div data-testid="fmeca-guided">
      <ul className="flex flex-col gap-1 text-[11px] text-text">
        {shown.map(s => <li key={s}>{s}</li>)}
      </ul>
      {!all && lines.length > FOLD_AFTER && (
        <button type="button" onClick={() => setAll(true)}
          className="mt-1 text-[10.5px] text-link underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]">
          ({lines.length - FOLD_AFTER} more) Show all
        </button>
      )}
    </div>
  )
}

/** `leftOutAbove`: the page already shows the "Left out" line higher up (UX 58: once per screen). */
export default function FmecaSection({ leftOutAbove = false }: { leftOutAbove?: boolean }) {
  const guided = useUIStore(s => s.uiMode) === 'guided'
  const { data: plan, error, isLoading } = useFmeca() as UseQueryResult<FmecaPayload>
  const [picked, setPicked] = useState<number | string | null>(null)
  const data = plan && atStage(plan, picked)
  const groupRefusal = ccRefusal(error)

  const rows = data?.rows ?? []
  let body
  if (isLoading) {
    body = <SkeletonLines what="the FMECA" testId="fmeca-loading" />
  } else if (groupRefusal) {
    // DC chain 72: a saved group the network no longer admits, or a groups file that cannot be read.
    body = <ResultState state="not_applicable" reason={groupRefusal.message} action={ccFixAction(groupRefusal)} />
  } else if (error) {
    body = isAxiosError(error) && error.response?.status === 422
      ? <ResultState state="not_applicable"
          reason={`The FMECA needs the diagram. ${noDiagramWords(error)}`} />
      : <ResultState state={failedReadState(error)} reason="The FMECA could not be read. Try again in a moment." />
  } else if (guided) {
    body = <GuidedSentences rows={rows} />
  } else {
    // Expert shows everything Guided does (the sentences, each with its recommendation), then the table.
    body = <><GuidedSentences rows={rows} /><div className="mt-2"><ExpertTable data={data as FmecaPayload} /></div><DamageByStage data={data as FmecaPayload} /></>
  }

  return (
    <section className="border border-border rounded p-2 mt-1 bg-bg-2" data-testid="fmeca-section">
      <div className="flex items-center justify-between gap-2 mb-1.5">
        <h3 className="text-[10px] font-semibold text-muted uppercase tracking-wide">
          {guided ? 'What can cut supply on its own' : 'FMECA'}
        </h3>
        {!guided && (
          <FmecaDownload rowCount={rows.length} loading={isLoading} />
        )}
      </div>
      {!error && !leftOutAbove && data?.left_out && (
        <div className="mb-1.5"><LeftOutLine leftOut={data.left_out} testId="fmeca-left-out" /></div>
      )}
      {!isLoading && !error && <RamSummary spofCount={rows.filter(r => r.spof).length} spofStage={data?.stage} />}
      {data?.critical_load_note && (
        <p className="mb-1.5 text-[11px] text-warn" data-testid="fmeca-critical-load-note">{data.critical_load_note}</p>
      )}
      {plan?.stage != null && data?.stage != null && <RamStages data={plan} shown={data.stage} onShow={setPicked} />}
      {body}
      {!guided && <RbdSection stage={data?.stage} />}
      {!guided && <CommonCauseSection />}
      {!guided && <MaintenanceSection />}
    </section>
  )
}
