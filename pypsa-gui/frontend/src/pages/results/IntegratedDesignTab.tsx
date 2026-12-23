// Results › Integrated design: the cheapest upgrades that reach the reliability goal, the answer first.
// Every sentence comes from the backend (`api/integratedDesign.ts`); nothing here decides whether a goal
// is reached, compares a figure with a limit or knows the type of the site. The tab is not listed among the
// result tabs until a design can be run.
import { Fragment, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { integratedDesignApi, integratedDesignKey } from '../../api/integratedDesign'
import type {
  AddedColumn, AssumedInputs, DesignAnswer, DesignLine, GoalRow, IntegratedDesign, MarkId, PlaceId, Rows,
} from '../../api/integratedDesign'
import type { FlowSectionId } from '../../api/flow'
import { AssumedChip } from '../../components/AssumedChip'
import { PageBody } from '../../components/PageKit'
import ResultState, { StatePill } from '../../components/ResultState'
import { openReliabilityGoalFrom, openSectionInExpert, openSectionInGuided, withReturnFrom } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import { runWhen } from './runWhen'

export const INTEGRATED_DESIGN_TITLE = 'Integrated design'
export const DESIGN_READ_FAILED = 'The integrated design could not be read. Open this tab again to retry.'
/** What the design does, for a project that has none yet. */
export const DESIGN_ABOUT = 'It works out how reliable the site is without upgrades, finds the cheapest upgrades that reach the goal, and checks the grid with them.'

export function useIntegratedDesign() {
  const project = useUIStore(s => s.currentProject)
  return useQuery({
    queryKey: integratedDesignKey(project), queryFn: () => integratedDesignApi.get(project as string),
    enabled: project != null, retry: false,
  })
}

const link = 'text-[11px] text-link underline underline-offset-2 whitespace-nowrap'
const head = 'text-[12px] font-semibold text-text'
const body = 'text-[12px] leading-snug text-muted'

const TONE = { good: 'text-success bg-success/12', warn: 'text-warn bg-warn/12', bad: 'text-danger bg-danger/12', plain: 'text-muted bg-muted/12' }
const MARK_TONE: Record<MarkId, keyof typeof TONE> = {
  reached: 'good', not_reached: 'bad', not_decided: 'plain', no_goal: 'plain', check_fails: 'bad',
  validated: 'good', not_validated: 'warn',
}
/** A good mark is green only for a result that is known to fit the project as it is now. */
export function markTone(id: MarkId, state: IntegratedDesign['state']): string {
  const tone = MARK_TONE[id] ?? 'plain'
  return TONE[tone === 'good' && state !== 'current' ? 'plain' : tone]
}
const ROW_TONE: Record<GoalRow['state'], string> = { reached: 'text-success', not_reached: 'text-danger', not_decided: 'text-text' }

function openSection(id: FlowSectionId): void {
  withReturnFrom(() => (useUIStore.getState().uiMode === 'guided' ? openSectionInGuided(id) : openSectionInExpert(id)), INTEGRATED_DESIGN_TITLE)
}
const OPEN: Record<PlaceId, () => void> = {
  assets: () => openSection('assets'),
  goal: () => openReliabilityGoalFrom(INTEGRATED_DESIGN_TITLE),
  solver: () => openSection('scenarios'),
}

function Line({ line }: { line: DesignLine }) {
  return <>{line.text}{line.places.map(p => (
    <Fragment key={p.id}>{' '}<button type="button" className={link} onClick={OPEN[p.id]}>{p.name} ›</button></Fragment>
  ))}</>
}

/** How many lines the backend left out; nothing is dropped without a word. */
const More = ({ n }: { n: number }) => (n > 0 ? <p className={`${body} mt-1`}>and {n.toLocaleString('en-US')} more</p> : null)

function Paragraphs({ of, strong = false, testId }: { of: Rows<DesignLine>; strong?: boolean; testId: string }) {
  if (!of.rows.length) return null
  return (
    <div data-testid={testId} className={`mt-1.5 flex flex-col gap-1 text-[12px] leading-snug ${strong ? 'text-text' : 'text-muted'}`}>
      {of.rows.map(x => <p key={x.text}><Line line={x} /></p>)}
      <More n={of.more} />
    </div>
  )
}

function List({ rows, more }: { rows: ReactNode[]; more: number }) {
  return (
    <>
      <ul className={`mt-1 flex list-disc flex-col gap-1 pl-4 ${body}`}>{rows.map((x, i) => <li key={i}>{x}</li>)}</ul>
      <More n={more} />
    </>
  )
}

function Goals({ of, state }: { of: Rows<GoalRow>; state: IntegratedDesign['state'] }) {
  const staged = of.rows.some(r => r.period != null)
  const cell = 'py-1 pl-5'
  return (
    <div className="mt-2 overflow-x-auto" data-testid="design-goals">
      <table className="text-[12.5px] text-text">
        <caption className="sr-only">The goals, before and with the upgrades</caption>
        <thead>
          <tr className="text-[11px] text-muted">
            <th scope="col" className="text-left font-medium">Goal</th>
            {staged && <th scope="col" className={`${cell} text-left font-medium`}>Period</th>}
            <th scope="col" className={`${cell} text-left font-medium`}>Limit</th>
            <th scope="col" className={`${cell} text-right font-medium`}>Before</th>
            <th scope="col" className={`${cell} text-right font-medium`}>With this design</th>
            <th scope="col" className={`${cell} text-right font-medium`}>Range</th>
            <th scope="col" className={`${cell} text-left font-medium`}>Result</th>
          </tr>
        </thead>
        <tbody>
          {of.rows.map(r => (
            <tr key={`${r.name}|${r.limit}|${r.period}`} className="border-t border-border/60">
              <th scope="row" className="py-1 text-left font-semibold">{r.name}</th>
              {staged && <td className={cell}>{r.period}</td>}
              <td className={`${cell} whitespace-nowrap`}>{r.limit}</td>
              <td className={`${cell} text-right tabular-nums`}>{r.before ?? 'not judged'}</td>
              <td className={`${cell} text-right font-semibold tabular-nums`}>{r.after ?? 'not judged'}</td>
              <td className={`${cell} whitespace-nowrap text-right tabular-nums`}>{r.range ?? ''}</td>
              <td className={cell}>
                <span className={`font-semibold ${state === 'current' ? ROW_TONE[r.state] : 'text-text'}`}>{r.word}</span>
                {r.note && <span className="block text-[11px] text-muted">{r.note}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <More n={of.more} />
    </div>
  )
}

const SHOWN = 5

function Assumed({ of }: { of: AssumedInputs }) {
  const [all, setAll] = useState(false)
  if (!of.kinds.length) {
    return <p className={body} data-testid="design-assumed">{of.note || 'No input is assumed.'}</p>
  }
  return (
    <div data-testid="design-assumed">
      <h3 className="text-[12px]"><AssumedChip bare /></h3>
      <dl className={`mt-1 flex flex-col gap-1 ${body}`}>
        {of.kinds.map(k => {
          const rows = of.rows.filter(r => r.kind === k.kind)
          const shown = all ? rows : rows.slice(0, SHOWN)
          const rest = k.count - shown.length
          return (
            <div key={k.kind}>
              <dt className="inline text-text">{k.title}: </dt>
              <dd className="m-0 inline">
                {shown.map(r => (all ? `${r.name}${r.value ? ` ${r.value}` : ''} (${r.source})` : r.name)).join(' · ')}
                {rest > 0 && `${shown.length ? ' · and ' : ''}${rest.toLocaleString('en-US')} more`}
              </dd>
            </div>
          )
        })}
      </dl>
      <button type="button" aria-expanded={all} className={`mt-1 ${link}`} onClick={() => setAll(v => !v)}>
        {all ? 'Show fewer' : 'Show values and sources'}
      </button>
      {of.note && <p className={`mt-1 ${body}`}>{of.note}</p>}
    </div>
  )
}

function Added({ column }: { column: AddedColumn }) {
  const row = 'flex justify-between gap-4', figure = 'whitespace-nowrap tabular-nums'
  return (
    <div>
      <h3 className={head}>{column.title}</h3>
      {column.goal && <p className="text-[11px] text-muted">{column.goal}</p>}
      <ul className={`mt-1 flex flex-col gap-1 ${body}`}>
        {[...(column.first ? [column.first] : []), ...column.rows].map((x, i) => (
          <li key={i} className={row}><span className="min-w-0">{x.text}</span><span className={figure}>{x.value}</span></li>
        ))}
        {column.more > 0 && <li><More n={column.more} /></li>}
        <li className={`${row} border-t border-border/60 pt-1 text-text`}>
          <span className="min-w-0">{column.last.text}</span><span className={`${figure} font-semibold`}>{column.last.value}</span>
        </li>
      </ul>
    </div>
  )
}

function Answer({ answer: a, state }: { answer: DesignAnswer; state: IntegratedDesign['state'] }) {
  return (
    <section aria-label="Result of the integrated design" data-testid="design-answer" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      <div className="flex flex-wrap items-center gap-2" data-testid="design-marks">
        {a.marks.map(m => (
          <span key={m.id} data-mark={m.id} className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${markTone(m.id, state)}`}>{m.text}</span>
        ))}
      </div>
      <h2 className="mt-2 text-[20px] font-semibold leading-tight text-text">{a.headline}</h2>
      {a.text && <p className="mt-1 text-[13px] leading-snug text-text">{a.text}</p>}
      {a.goals.rows.length > 1 && <Goals of={a.goals} state={state} />}
      <Paragraphs of={a.why} strong testId="design-why" />
      <Paragraphs of={a.switchgear} strong={a.switchgear.rows.some(x => x.decides)} testId="design-switchgear" />
      <Paragraphs of={a.beside} testId="design-beside" />
      <div className="mt-3 grid items-start gap-x-8 gap-y-3 border-t border-border pt-2.5 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-3">
          <div data-testid="design-missing">
            <h3 className={head}>{a.validated ? 'Validated' : 'Missing for “Validated”'}</h3>
            {a.validated ? <p className={`mt-1 ${body}`}>{a.validated}</p>
              : <List rows={a.missing.rows.map(x => <Line line={x} />)} more={a.missing.more} />}
          </div>
          <Assumed of={a.assumed} />
        </div>
        <div className="flex min-w-0 flex-col gap-3">
          {a.added.rows.length > 0 && (
            <div data-testid="design-added" className="flex flex-col gap-3">
              {a.added.rows.map((c, i) => <Added key={i} column={c} />)}
              <More n={a.added.more} />
            </div>
          )}
          {a.not_covered.rows.length > 0 && (
            <div data-testid="design-not-covered">
              <h3 className={head}>Not covered by this result</h3>
              <List rows={a.not_covered.rows} more={a.not_covered.more} />
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

/** Out of date, or not known to be current: what changed since the run, above the figures of that run. */
function Changed({ of }: { of: IntegratedDesign }) {
  const { rows, more } = of.changed
  return (
    <div role="status" data-testid="design-changed" className="flex flex-col gap-1 rounded-card border border-border-2 bg-bg-2 px-4 py-2.5 text-[12px] text-text">
      {of.state === 'out_of_date' && <StatePill state="stale" />}
      <p>{of.text}</p>
      {of.because.length > 0 && <p className="text-muted">Changed: {of.because.join(' · ')}</p>}
      {rows.length > 0 && <List rows={rows.map(x => `${x.name}: ${x.before}, now ${x.now}`)} more={more} />}
    </div>
  )
}

export function IntegratedDesignView({ design }: { design: IntegratedDesign }) {
  const { answer, state, text } = design
  if (!answer) {
    return state === 'none'
      ? <ResultState state="not_run" reason={`${text} ${DESIGN_ABOUT}`} />
      : <ResultState state="read_failed" reason={text} />
  }
  const when = runWhen(design.stored_at)
  return (
    <>
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-text" data-testid="design-goal">
        <span><span className="font-semibold">Goal: </span>{answer.goal}</span>
        <button type="button" className={link} onClick={OPEN.goal}>Change the goal ›</button>
      </p>
      {state !== 'current' && <Changed of={design} />}
      <Answer answer={answer} state={state} />
      {when && <p className="text-[11px] text-muted">Run of {when}</p>}
    </>
  )
}

export default function IntegratedDesignTab() {
  const { data, isLoading, isError } = useIntegratedDesign()
  return (
    <PageBody>
      {isLoading && <p className="text-[12px] text-muted">Reading the integrated design…</p>}
      {isError && !data && <ResultState state="read_failed" reason={DESIGN_READ_FAILED} />}
      {data && <IntegratedDesignView design={data} />}
    </PageBody>
  )
}

/** The one line on Summary: the marks and a link, no figures. Nothing without a result. */
export function IntegratedDesignLine({ open }: { open: () => void }) {
  const { data } = useIntegratedDesign()
  if (!data?.answer) return null
  const marks = data.answer.marks.map(m => m.text).join(' · ')
  const age = data.state === 'out_of_date' ? ' · out of date' : data.state === 'unknown' ? ' · not known to be current' : ''
  return (
    <button type="button" data-testid="design-summary-line" className="self-start text-left text-[12px] text-link underline underline-offset-2" onClick={open}>
      {INTEGRATED_DESIGN_TITLE}: {marks}{age} ›
    </button>
  )
}
