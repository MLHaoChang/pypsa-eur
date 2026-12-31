// Results › Integrated design: the cheapest upgrades that reach the reliability goal, the answer first.
// Every sentence comes from the backend (`api/integratedDesign.ts`); nothing here decides whether a goal
// is reached, compares a figure with a limit or knows the type of the site.
import { Fragment, useState, type ReactNode } from 'react'
import type {
  AddedColumn, AssumedInputs, DesignAnswer, DesignLine, GoalRow, IntegratedDesign, MarkId, PlaceId, Rows,
} from '../../api/integratedDesign'
import type { FlowSectionId } from '../../api/flow'
import { AssumedOnlyKey, DEFAULT_VALUE_KEY } from '../../components/AssumedChip'
import { PageBody } from '../../components/PageKit'
import ResultState, { StatePill, failedReadState } from '../../components/ResultState'
import { useDesignRun, useIntegratedDesign } from '../../hooks/useIntegratedDesign'
import { openDesignGoal, openSectionInExpert, openSectionInGuided, withReturnFrom } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import { IntegratedRunSteps, RUN_READ_FAILED, RunEnded } from '../hubDesign/IntegratedRun'
import { IntegratedDesignCurve } from './IntegratedDesignCurve'
import { IntegratedDesignTables, More, figuresTitle } from './IntegratedDesignTables'
import { DESIGN_TAKEN, TakeDesign } from './IntegratedDesignTake'
import { runWhen } from './runWhen'

export const INTEGRATED_DESIGN_TITLE = 'Integrated design'
export const DESIGN_READ_FAILED = 'The integrated design could not be read. Try again in a moment.'
/** What the design does, for a project that has none yet. */
export const DESIGN_ABOUT = 'It works out how reliable the site is without upgrades, finds the cheapest upgrades that reach the goal, and checks the grid with them.'

export const DESIGN_EARLIER = 'The figures below are from the earlier run.'

const link = 'text-[11px] text-link underline underline-offset-2 whitespace-nowrap'
const head = 'text-[12px] font-semibold text-text'
const body = 'text-[12px] leading-snug text-muted'

const TONE = { good: 'text-success bg-success/12', warn: 'text-warn bg-warn/12', bad: 'text-danger bg-danger/12', plain: 'text-muted bg-muted/12' }
const MARK_TONE: Record<MarkId, keyof typeof TONE> = {
  reached: 'good', not_reached: 'bad', not_decided: 'plain', no_goal: 'plain', check_fails: 'bad',
  validated: 'good', not_validated: 'warn',
}
/** A mark judges by colour only for a result that is known to fit the project as it is now. */
export function markTone(id: MarkId, current: boolean): string {
  return TONE[(current && MARK_TONE[id]) || 'plain']
}
const ROW_TONE: Record<GoalRow['state'], string> = { reached: 'text-success', not_reached: 'text-danger', not_decided: 'text-text' }

export function openSection(id: FlowSectionId, back = INTEGRATED_DESIGN_TITLE): void {
  withReturnFrom(() => (useUIStore.getState().uiMode === 'guided' ? openSectionInGuided(id) : openSectionInExpert(id)), back)
}
const OPEN: Record<PlaceId, () => void> = {
  assets: () => openSection('assets'),
  goal: () => openDesignGoal('', INTEGRATED_DESIGN_TITLE),
  solver: () => openSection('scenarios'),
}

function Line({ line }: { line: DesignLine }) {
  return <>{line.text}{line.places.map(p => (
    <Fragment key={p.id}>{' '}<button type="button" className={link} onClick={OPEN[p.id]}>{p.name} ›</button></Fragment>
  ))}</>
}

function Paragraphs({ of, strong = false, testId }: { of: Rows<DesignLine>; strong?: boolean; testId: string }) {
  if (!of.rows.length) return null
  return (
    <div data-testid={testId} className={`mt-1.5 flex flex-col gap-1 text-[12px] leading-snug ${strong ? 'text-text' : 'text-muted'}`}>
      {of.rows.map(x => <p key={x.text}><Line line={x} /></p>)}
      <More of={of} what="lines" />
    </div>
  )
}

function List({ rows, more, what }: { rows: ReactNode[]; more: number; what: string }) {
  return (
    <>
      <ul className={`mt-1 flex list-disc flex-col gap-1 pl-4 ${body}`}>{rows.map((x, i) => <li key={i}>{x}</li>)}</ul>
      <More of={{ rows, more }} what={what} />
    </>
  )
}

function Goals({ of, current, tables }: { of: Rows<GoalRow>; current: boolean; tables: string }) {
  const staged = of.rows.some(r => r.period != null)
  const cell = 'py-1 pl-5'
  return (
    <div className="mt-2 overflow-x-auto" data-testid="design-goals">
      <table className={`text-[12.5px] ${current ? 'text-text' : 'text-muted'}`}>
        <caption className="sr-only">The goals, before and with the upgrades</caption>
        <thead>
          <tr className="text-[11px] text-muted">
            <th scope="col" className="text-left font-medium">Goal</th>
            {staged && <th scope="col" className={`${cell} text-left font-medium`}>Worst period</th>}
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
              <td className={`${cell} text-right font-mono tabular-nums`}>{r.before ?? 'not judged'}</td>
              <td className={`${cell} text-right font-mono font-semibold tabular-nums`}>{r.after ?? 'not judged'}</td>
              <td className={`${cell} whitespace-nowrap text-right font-mono tabular-nums`}>{r.range ?? ''}</td>
              <td className={cell}>
                <span className={`whitespace-nowrap font-semibold ${current ? ROW_TONE[r.state] : ''}`}>{r.word}</span>
                {r.note && <span className="block text-[11px] text-muted">{r.note}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <More of={of} what="goals" />
      {staged && <p className={`${body} mt-1`}>All periods are under “{tables}”.</p>}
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
      <h3 className={head}>Assumed inputs</h3>
      <div className="text-[12px]"><AssumedOnlyKey words={DEFAULT_VALUE_KEY} /></div>
      <dl className={`mt-1 flex flex-col gap-1 ${body}`}>
        {of.kinds.map(k => {
          const rows = of.rows.filter(r => r.kind === k.kind)
          const shown = rows.slice(0, SHOWN)
          const rest = k.count - shown.length
          if (all) {
            return rows.length > 0 && (
              <div key={k.kind}>
                <dt className="pt-1 font-semibold text-text">{k.title}</dt>
                {rows.map((r, i) => (
                  <dd key={i} className="m-0 grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1.5fr)] gap-x-3 border-t border-border/60 py-0.5">
                    <span className="text-text">{r.name}</span><span className="text-right font-mono tabular-nums">{r.value}</span><span>{r.source}</span>
                  </dd>
                ))}
              </div>
            )
          }
          return (
            <div key={k.kind}>
              <dt className="inline text-text">{k.title}: </dt>
              <dd className="m-0 inline">
                {shown.map(r => r.name).join(' · ')}
                {rest > 0 && `${shown.length ? ' · and ' : ''}${rest.toLocaleString('en-US')} more`}
              </dd>
            </div>
          )
        })}
      </dl>
      {all && of.more > 0 && (
        <p className={`mt-1 ${body}`}>The first {of.rows.length} of {(of.rows.length + of.more).toLocaleString('en-US')} assumed inputs are listed.</p>
      )}
      <button type="button" aria-expanded={all} className={`mt-1 ${link}`} onClick={() => setAll(v => !v)}>
        {all ? 'Show fewer' : 'Show values and sources'}
      </button>
      {of.note && <p className={`mt-1 ${body}`}>{of.note}</p>}
    </div>
  )
}

function Added({ column }: { column: AddedColumn }) {
  const row = 'flex justify-between gap-4', figure = 'whitespace-nowrap font-mono tabular-nums'
  return (
    <div>
      <h3 className={head}>{column.title}</h3>
      {column.goal && <p className="text-[11px] text-muted">{column.goal}</p>}
      <ul className={`mt-1 flex flex-col gap-1 ${body}`}>
        {[...(column.first ? [column.first] : []), ...column.rows].map((x, i) => (
          <li key={i} className={row}><span className="min-w-0">{x.text}</span><span className={figure}>{x.value}</span></li>
        ))}
        {column.more > 0 && <li><More of={column} what="effects" /></li>}
        <li className={`${row} border-t border-border/60 pt-1 text-text`}>
          <span className="min-w-0">{column.last.text}</span><span className={`${figure} font-semibold`}>{column.last.value}</span>
        </li>
      </ul>
    </div>
  )
}

function Answer({ answer: a, current }: { answer: DesignAnswer; current: boolean }) {
  const text = current ? 'text-text' : 'text-muted'
  return (
    <section aria-label="Result of the integrated design" data-testid="design-answer" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      <div className="flex flex-wrap items-center gap-2" data-testid="design-marks">
        {a.marks.map(m => (
          <span key={m.id} data-mark={m.id} className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${markTone(m.id, current)}`}>{m.text}</span>
        ))}
      </div>
      <h2 className={`mt-2 text-[20px] font-semibold leading-tight ${text}`}>{a.headline}</h2>
      {a.upgrades && <p data-testid="design-upgrades" className={`mt-1 text-[13px] font-semibold leading-snug ${text}`}>{a.upgrades}</p>}
      {a.text && <p className={`mt-1 text-[13px] leading-snug ${text}`}>{a.text}</p>}
      {a.goals.rows.length > 1 && <Goals of={a.goals} current={current} tables={figuresTitle(a.tables)} />}
      <Paragraphs of={a.why} strong={current} testId="design-why" />
      <Paragraphs of={a.switchgear} strong={current && a.switchgear.rows.some(x => x.decides)} testId="design-switchgear" />
      <Paragraphs of={a.beside} testId="design-beside" />
      <div className="mt-3 grid items-start gap-x-8 gap-y-3 border-t border-border pt-2.5 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-3">
          <div data-testid="design-missing">
            <h3 className={head}>{a.validated ? 'Validated' : 'Missing for “Validated”'}</h3>
            {a.validated ? <p className={`mt-1 ${body}`}>{a.validated}</p>
              : <List rows={a.missing.rows.map(x => <Line line={x} />)} more={a.missing.more} what="reasons" />}
          </div>
          <Assumed of={a.assumed} />
        </div>
        <div className="flex min-w-0 flex-col gap-3">
          {a.added.rows.length > 0 && (
            <div data-testid="design-added" className="flex flex-col gap-3">
              {a.added.rows.map((c, i) => <Added key={i} column={c} />)}
              <More of={a.added} what="goals" />
            </div>
          )}
          {a.not_covered.rows.length > 0 && (
            <div data-testid="design-not-covered">
              <h3 className={head}>Not covered by this result</h3>
              <List rows={a.not_covered.rows} more={a.not_covered.more} what="lines" />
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
  if (of.taken_at) {
    const when = runWhen(of.taken_at)
    return (
      <div id={DESIGN_TAKEN} tabIndex={-1} role="status" data-testid="design-taken" className="focus:outline-none flex flex-col gap-1 rounded-card border border-border-2 bg-bg-2 px-4 py-2.5 text-[12px] text-text">
        <p>{of.text}</p>
        {when && <p className="text-muted">Put into the project: {when}</p>}
      </div>
    )
  }
  return (
    <div role="status" data-testid="design-changed" className="flex flex-col gap-1 rounded-card border border-border-2 bg-bg-2 px-4 py-2.5 text-[12px] text-text">
      {of.state === 'out_of_date' && <StatePill state="stale" />}
      <p>{of.text}</p>
      {of.because.length > 0 && <p className="text-muted">Changed: {of.because.join(' · ')}</p>}
      {rows.length > 0 && <List rows={rows.map(x => `${x.name}: ${x.before}, now ${x.now}`)} more={more} what="changes" />}
    </div>
  )
}

/** `take`: the button that puts the design into the project. */
export function IntegratedDesignView({ design, take }: { design: IntegratedDesign; take?: ReactNode }) {
  const { answer, state, text } = design
  if (!answer) {
    return state === 'none'
      ? <ResultState state="not_run" reason={`${text} ${DESIGN_ABOUT}`} action={{ label: 'Go to Readiness and run', onClick: () => openSection('readiness') }} />
      : <ResultState state="read_failed" reason={text} />
  }
  const when = runWhen(design.stored_at)
  const noGoal = answer.marks.some(m => m.id === 'no_goal')
  return (
    <>
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-text" data-testid="design-goal">
        <span><span className="font-semibold">{state === 'current' ? 'Goal' : 'Goal of this run'}: </span>{answer.goal}</span>
        <button type="button" className={link} onClick={OPEN.goal}>{noGoal ? 'Set a goal' : 'Change the goal'} ›</button>
      </p>
      {state !== 'current' && <Changed of={design} />}
      <Answer answer={answer} current={state === 'current'} />
      {take}
      <IntegratedDesignTables tables={answer.tables} current={state === 'current'}>
        {answer.curve && <IntegratedDesignCurve curve={answer.curve} current={state === 'current'} />}
      </IntegratedDesignTables>
      {when && <p className="text-[11px] text-muted">Run of {when}</p>}
    </>
  )
}

export default function IntegratedDesignTab() {
  const { data, isLoading, isError, error } = useIntegratedDesign()
  const project = useUIStore(s => s.currentProject)
  const { data: run, on, isError: runUnknown, refetch: readRun } = useDesignRun(project)
  return (
    <PageBody>
      {runUnknown && <p role="alert" className="text-[12px] text-warn">{RUN_READ_FAILED} <button type="button" className={link} onClick={() => void readRun()}>Read it again</button></p>}
      {run && on && project && <IntegratedRunSteps key={run.job_id} project={project} run={run} />}
      {run && !on && <RunEnded run={run} />}
      {on && data?.answer && !isError && <p className="text-[12px] text-text">{DESIGN_EARLIER}</p>}
      {isLoading && <p className="text-[12px] text-muted">Reading the integrated design…</p>}
      {/* After a failed read an answer read earlier may no longer fit the project, so it is not shown either. */}
      {isError && <ResultState state={failedReadState(error)} reason={DESIGN_READ_FAILED} />}
      {/* The steps say already that a first run goes on. */}
      {data && !isError && !(on && data.state === 'none') && (
        <IntegratedDesignView design={data} take={project && !on && <TakeDesign key={project} project={project} design={data} />} />
      )}
    </PageBody>
  )
}

/** The one line on Summary: the marks and a link, no figures. Nothing without a result. */
export function IntegratedDesignLine({ open }: { open: () => void }) {
  const { data, isError } = useIntegratedDesign()
  if (isError || !data?.answer) return null
  const marks = data.answer.marks.map(m => m.text).join(' · ')
  const age = data.taken_at ? 'Out of date, its units are in the project' : data.state === 'out_of_date' ? 'Out of date' : data.state === 'unknown' ? 'Not known to be current' : null
  return (
    <button type="button" data-testid="design-summary-line" className="self-start text-left text-[12px] text-link underline underline-offset-2" onClick={open}>
      {INTEGRATED_DESIGN_TITLE}: {age && `${age} · `}{marks} ›
    </button>
  )
}
