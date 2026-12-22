// A project with investment periods has one reliability diagram per period. The FMECA shows the period with the
// lowest availability and lists every one (owner decision STAGED-OUTAGE-1). Guided and Expert read the same
// words; a project without periods shows none of this but the groups lines.
import { useState } from 'react'
import { isAxiosError } from 'axios'
import ResultState from '../../components/ResultState'
import type { FmecaPayload } from './FmecaSection'
import { assetLabel, sentenceStart } from './investment/financeModel'
import { num } from './rbdWords'

export interface FmecaPeriod {
  period: number
  availability: number | null
  lole_hours_per_year: number | null
  spofs: string[] | null
  truncated: boolean | null
  capped: boolean | null
  reason?: string
  common_cause_not_applied?: string[]
}

/** Why a period has no diagram, as the route gives it (`rbd.NoDiagram`); null is a cause without a code. */
export interface RefusedPeriod {
  period: number
  cause: 'critical_bus' | 'feeder' | 'source_buses' | 'supply' | 'load' | null
  names: string[]
}

const FOLD_AFTER = 5
export const FOLD_BTN = 'text-[10.5px] text-link underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-focus)]'

export const PERIOD_HEADERS = [
  'Period', 'Availability (%)', 'Downtime (h per year)', 'Single points of failure',
] as const
export const NOT_THE_STUDY_WORDS = 'From the reliability diagram. The study’s expected shortfall is a separate figure.'
export const NO_LOAD_WORDS = 'No investment period has critical load, so there is no supply to analyse.'
export const CAPPED_WORDS = 'the search was cut short: larger combinations of failures may not all be listed.'
export const ASSUMED_WORDS = 'Some outage values are assumed.'

const label = (s: string) => sentenceStart(assetLabel(s))
/** “A”, “B” and “C”; past five names, five “and N more”. */
function namedList(list: string[], f: (s: string) => string = s => s): string {
  if (list.length === 1) return quoted(list, f)
  const head = list.slice(0, Math.min(FOLD_AFTER, list.length - 1))
  const rest = list.slice(head.length)
  return `${quoted(head, f)} and ${list.length > FOLD_AFTER ? `${rest.length} more` : quoted(rest, f)}`
}
const quoted = (list: string[], f: (s: string) => string = s => s) => list.map(s => `“${f(s)}”`).join(', ')

/** The refused periods in a refusal's detail (FMECA, groups or windows); empty for any other error. */
export function refusedPeriods(error: unknown): RefusedPeriod[] {
  const periods = isAxiosError(error) && error.response?.status === 422 ? error.response.data?.detail?.periods : null
  return Array.isArray(periods) ? periods : []
}

/** One sentence per refused period. */
export function refusedSentence({ period, cause, names }: RefusedPeriod): string {
  switch (cause) {
    case 'supply': return `In ${period}, nothing supplies the source bus ${quoted(names, label)}.`
    case 'feeder': return `In ${period}, no connection with a rating feeds the critical bus ${quoted(names, label)}.`
    case 'source_buses':
      return `In ${period}, more than one source bus feeds the critical bus: ${quoted(names, label)}.`
    default: return `In ${period}, the diagram could not be built.`
  }
}

/** The state of a 422 that says there is no diagram: `lead`, then why each period is refused. A network without one
 *  critical bus has that cause in every period, so it keeps the plain wording (`otherwise`), as does a refusal that
 *  names no period. */
export function NoDiagramState({ error, lead, otherwise }: { error: unknown; lead: string; otherwise: string }) {
  const [all, setAll] = useState(false)
  const refused = refusedPeriods(error)
  if (refused.every(r => r.cause === 'critical_bus')) return <ResultState state="not_applicable" reason={otherwise} />
  if (refused.every(r => r.cause === 'load')) return <ResultState state="not_applicable" reason={NO_LOAD_WORDS} />
  const shown = all ? refused : refused.slice(0, FOLD_AFTER)
  return (
    <ResultState state="not_applicable" reason={[lead, ...shown.map(refusedSentence)].join(' ')}>
      {!all && refused.length > FOLD_AFTER && (
        <button type="button" className={`self-start ${FOLD_BTN}`} onClick={() => setAll(true)}>
          ({refused.length - FOLD_AFTER} more) Show all</button>
      )}
    </ResultState>
  )
}

/** The first line of the section: which period the rows are of, and why that one. */
export function periodWords(data: Pick<FmecaPayload, 'period' | 'periods' | 'common_cause_counted'>): string {
  const shown = `Investment period ${data.period} is shown.`
  const figures = (data.periods ?? []).filter(r => r.availability !== null)
  if (figures.length === 1) return `${shown} It is the only one with critical load.`
  const counted = (data.common_cause_counted ?? []).length > 0 ? ', with common-cause groups counted' : ''
  // A tie is one of the values as computed, not as rounded in the table.
  const lowest = figures.find(r => r.period === data.period)?.availability
  const tied = figures.some(r => r.period !== data.period && r.availability === lowest)
  return `${shown} ${tied ? 'No other period has a lower availability' : 'It has the lowest availability'}${counted}.`
}

type Groups = Pick<FmecaPayload, 'period' | 'common_cause_not_applied' | 'common_cause_partial'>

/** What the shown figures leave out of the saved groups: whole groups, or members out of service. */
export function groupLines({ period, common_cause_not_applied: idle = [], common_cause_partial: partial = [] }: Groups): string[] {
  const out = []
  if (idle.length > 0) {
    out.push(`${period == null ? 'Common-cause groups not counted' : `Not counted in ${period}`}, because fewer than `
      + `two members are in service: ${namedList(idle)}.`)
  }
  for (const g of partial) {
    out.push(`${period == null ? 'Common-cause group' : `In ${period}, common-cause group`} ${quoted([g.group])} `
      + `is counted without ${namedList(g.out_of_service, label)}, which ${g.out_of_service.length === 1 ? 'is' : 'are'} not in service.`)
  }
  return out
}

export function PeriodLine({ data }: { data: FmecaPayload }) {
  const [all, setAll] = useState(false)
  const groups = groupLines(data)
  const shown = all ? groups : groups.slice(0, FOLD_AFTER)
  return (
    <>
      {data.period != null && (
        <p className="mb-1.5 text-[11px] text-text" data-testid="fmeca-period">{periodWords(data)}</p>
      )}
      {groups.length > 0 && (
        <div className="mb-1.5 text-[11px] text-text" data-testid="fmeca-groups-idle">
          {shown.map(line => <p key={line}>{line}</p>)}
          {!all && groups.length > FOLD_AFTER && (
            <button type="button" className={FOLD_BTN} onClick={() => setAll(true)}>
              ({groups.length - FOLD_AFTER} more) Show all</button>
          )}
        </div>
      )}
    </>
  )
}

/** The periods whose search was cut short. It still finds every single point of failure, so "none" stands. */
export function CappedLine({ periods }: { periods: FmecaPeriod[] }) {
  const capped = periods.filter(r => r.capped).map(r => String(r.period))
  if (capped.length === 0) return null
  const years = capped.length === 1 ? capped[0] : `${capped.slice(0, -1).join(', ')} and ${capped[capped.length - 1]}`
  return <p className="mt-1 text-[11px] text-text" data-testid="fmeca-capped">In {years}, {CAPPED_WORDS}</p>
}

function Spofs({ row }: { row: FmecaPeriod }) {
  const [all, setAll] = useState(false)
  const spofs = row.spofs ?? []
  if (spofs.length === 0) return <>None</>
  return (
    <>
      {(all ? spofs : spofs.slice(0, FOLD_AFTER)).map(label).join(', ')}
      {!all && spofs.length > FOLD_AFTER && (
        <>{' '}<button type="button" className={FOLD_BTN} aria-label={`Show all single points of failure in ${row.period}`}
          onClick={() => setAll(true)}>({spofs.length - FOLD_AFTER} more) Show all</button></>
      )}
    </>
  )
}

export function PeriodTable({ data }: { data: FmecaPayload }) {
  const periods = data.periods ?? []
  if (periods.filter(r => r.availability !== null).length < 2) return null
  const cell = 'py-1 pr-3 text-left align-top'
  const fig = 'py-1 pr-3 text-right font-mono tabular-nums align-top'
  return (
    <div className="mt-2" data-testid="fmeca-periods">
      <h4 className="text-[10px] font-semibold text-muted uppercase tracking-wide">All investment periods</h4>
      <div className="overflow-x-auto max-w-full">
        <table className="text-[10.5px]">
          <thead>
            <tr className="text-muted border-b border-border">
              {PERIOD_HEADERS.map((h, i) => (
                <th key={h} scope="col"
                  className={`py-1 pr-3 font-semibold whitespace-nowrap ${i === 1 || i === 2 ? 'text-right' : 'text-left'}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {periods.map(r => (
              <tr key={r.period} className="border-b border-border/40">
                <th scope="row" className={`${cell} font-normal whitespace-nowrap`}>
                  {r.period}{r.period === data.period && <span className="ml-1.5 font-semibold">Shown</span>}
                </th>
                {r.availability === null ? <td colSpan={3} className={cell}>No critical load</td> : (
                  <>
                    <td className={fig}>{num(r.availability * 100, 3)}</td>
                    <td className={fig}>{num(r.lole_hours_per_year)}</td>
                    <td className={cell}><Spofs row={r} /></td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-[10px] text-muted">
        {NOT_THE_STUDY_WORDS}{data.assumed_values && ` ${ASSUMED_WORDS}`}
      </p>
    </div>
  )
}
