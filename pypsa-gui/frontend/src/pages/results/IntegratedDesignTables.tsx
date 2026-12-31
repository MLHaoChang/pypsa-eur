// The tables under the answer of an integrated design: before and after, what the design adds, the grid checks.
// All words and figures come from the backend (`services/integrated_design/tables.py`); a colour comes from the
// state of a row, and only for a result that is known to fit the project as it is now.
import type { ReactNode } from 'react'
import type { CheckRow, CheckStatus, DesignTables, FigureCell, GoalState, Rows } from '../../api/integratedDesign'
import { PageSection } from '../../components/PageKit'
import { useUIStore } from '../../store/uiStore'

const GOAL_TONE: Record<GoalState, string> = { reached: 'text-success', not_reached: 'text-danger', not_decided: '' }
const CHECK_TONE: Record<CheckStatus, string> = { pass: 'text-success', fail: 'text-danger', unknown: 'text-warn', not_run: 'text-warn' }

const small = 'block text-[11px] font-normal leading-snug text-muted'
const headRow = 'border-b border-border text-[11px] text-muted'
const cell = 'py-1.5 pl-4'
const line = 'border-b border-border/60 align-baseline last:border-0'

/** What the backend left out of a list; nothing is dropped without a word. */
export function More({ of: { rows, more }, what }: { of: Rows<unknown>; what: string }) {
  if (more <= 0) return null
  return <p className="mt-1 text-[12px] leading-snug text-muted">Showing the first {rows.length} of {(rows.length + more).toLocaleString('en-US')} {what}.</p>
}

/** Counted first: a check can rest on many. */
const assumedCount = ({ rows, more }: Rows<string>) => `${rows.length + more} assumed value${rows.length + more === 1 ? '' : 's'}`

/** The same for a short list inside a row. */
function Left({ of: { more } }: { of: Rows<unknown> }) {
  return more > 0 ? <span className={`${small} text-left`}>and {more.toLocaleString('en-US')} more</span> : null
}

function Figure({ of, unit, strong = false }: { of: FigureCell; unit: string; strong?: boolean }) {
  return (
    <td className={`${cell} text-right`}>
      {of.value != null && <span className={`whitespace-nowrap font-mono tabular-nums ${strong ? 'font-semibold' : ''}`}>{of.value} {unit}</span>}
      {of.range && <span className={`${small} whitespace-nowrap font-mono tabular-nums`}>{of.range}</span>}
      {of.note && <span className={`${small} text-left`}>{of.note}</span>}
      {of.beside.rows.map(x => <span key={x} className={`${small} text-left`}>{x}</span>)}
      <Left of={of.beside} />
    </td>
  )
}

/** An amount in the font of figures, "not known" in that of the text. */
export const amount = (x: string) => /\d/.test(x) ? 'font-mono tabular-nums' : ''

export const figuresTitle = (t: DesignTables) => (t.before ? 'Before and after' : 'Figures and cost')

function BeforeAfter({ of: t, current }: { of: DesignTables; current: boolean }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  const staged = t.figures.rows.some(r => r.period != null)
  const right = `${cell} text-right font-medium`, left = `${cell} text-left font-medium`
  const span = 1 + Number(staged)
  return (
    <PageSection title={figuresTitle(t)}>
      <p className="mb-2 text-[12px] leading-snug text-muted">{t.before ?? t.after}: {t.baseline}</p>
      <div className="overflow-x-auto">
        <table className={`w-full text-[12px] ${current ? 'text-text' : 'text-muted'}`} data-testid="design-before-after">
          <caption className="sr-only">{t.before ? 'Every figure and the cost, before and with the upgrades' : 'Every figure and the cost of the site'}</caption>
          <thead>
            <tr className={headRow}>
              <th scope="col" className="py-1 text-left font-medium">Figure</th>
              {staged && <th scope="col" className={left}>Period</th>}
              {t.before && <th scope="col" className={right}>{t.before}</th>}
              <th scope="col" className={right}>{t.after}</th>
              <th scope="col" className={left}>Goal</th>
              {expert && <th scope="col" className={left}>Source</th>}
            </tr>
          </thead>
          <tbody>
            {t.figures.rows.map((r, i) => (
              <tr key={i} className={line}>
                <th scope="row" className="py-1.5 text-left font-normal">{r.name}{r.of && <span className={small}>{r.of}</span>}</th>
                {staged && <td className={cell}>{r.period}</td>}
                {t.before && <Figure of={r.before} unit={r.unit} />}
                <Figure of={r.after} unit={r.unit} strong />
                <td className={`${cell} whitespace-nowrap`}>
                  {r.goal ?? <span className="text-muted">no goal</span>}
                  {r.state && <span className={`block font-semibold ${current ? GOAL_TONE[r.state] : ''}`}>{r.word}</span>}
                </td>
                {expert && <td className={`${cell} text-muted`}>{r.source}</td>}
              </tr>
            ))}
          </tbody>
          <tbody>
            {t.costs.map(r => (
              <tr key={r.name} className={line}>
                <th scope="row" colSpan={span} className="py-1.5 text-left font-normal">{r.name}{r.note && <span className={small}>{r.note}</span>}</th>
                {t.before && <td className={`${cell} text-right ${amount(r.before)}`}>{r.before}</td>}
                <td className={`${cell} text-right font-semibold ${amount(r.after)}`}>{r.after}</td>
                <td className={cell} />
                {expert && <td className={cell} />}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <More of={t.figures} what="figures" />
    </PageSection>
  )
}

function Adds({ of: { adds, after }, current }: { of: DesignTables; current: boolean }) {
  const text = current ? 'text-text' : 'text-muted'
  return (
    <PageSection title="What the design adds" bodyClassName="px-4 py-2">
      {adds.rows.length === 0 ? <p className={`py-1 text-[12px] ${text}`}>Nothing: this is the site without upgrades.</p> : (
        <ul className={`flex flex-col text-[12px] ${text}`} data-testid="design-adds" aria-label={after}>
          {adds.rows.map((r, i) => (
            <li key={i} className="border-b border-border/60 py-1.5">
              <span className="flex justify-between gap-4">
                <span><span className="font-semibold">{r.name}</span><span className="text-muted"> · {r.size}{r.stage && ` · bought for ${r.stage}`}</span></span>
                <span className={`whitespace-nowrap ${amount(r.cost)}`}>{r.cost}</span>
              </span>
              {r.without.rows.map(x => <span key={x} className={small}>{x}</span>)}
              <Left of={r.without} />
            </li>
          ))}
          {adds.rows.length + adds.more > 1 && (
            <li className="flex justify-between gap-4 py-1.5 font-semibold"><span>Together</span><span className={amount(adds.total)}>{adds.total}</span></li>
          )}
        </ul>
      )}
      <More of={adds} what="kinds of units" />
      {adds.note && <p className="pb-1 text-[11px] text-muted">{adds.note}</p>}
    </PageSection>
  )
}

function Check({ of: r, current, expert }: { of: CheckRow; current: boolean; expert: boolean }) {
  return (
    <tr className={line}>
      <td className={`py-1.5 font-semibold ${current ? CHECK_TONE[r.status] : 'text-muted'}`}>{r.word}</td>
      <th scope="row" className={`${cell} text-left font-normal`}>
        <span className="font-semibold">{r.name}</span>{r.period && <span className="text-muted"> · {r.period}</span>}
        {r.detail && <span className={small}>{r.detail}</span>}
        {r.remedy && <span className={small}>What would make it pass: {r.remedy}</span>}
        {r.assumed.rows.length > 0 && (
          <details className="mt-0.5 text-[11px] text-muted">
            <summary className={`cursor-pointer ${current ? 'text-link' : ''}`}>{assumedCount(r.assumed)}</summary>
            <ul className="mt-0.5 list-disc pl-4">{r.assumed.rows.map((x, i) => <li key={i}>{x}</li>)}</ul>
            <More of={r.assumed} what="assumed values" />
          </details>
        )}
      </th>
      <td className={`${cell} text-right`}>
        {r.value && <span className="whitespace-nowrap font-mono font-semibold tabular-nums">{r.value}</span>}
        {r.limit && <span className={`${small} whitespace-nowrap`}>{r.limit}</span>}
      </td>
      {expert && <td className={`${cell} text-muted`}>{r.engine}</td>}
    </tr>
  )
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return children ? <span><span className="text-text">{name}: </span>{children}</span> : null
}

function Checks({ of: c, current }: { of: DesignTables['checks']; current: boolean }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  const text = current ? 'text-text' : 'text-muted'
  return (
    <PageSection title="Grid checks" bodyClassName="px-4 py-2">
      <div data-testid="design-checks">
        {c.summary && <p className={`py-1 text-[12px] font-semibold ${text}`}>{c.summary}</p>}
        {c.reason && <p className={`py-1 text-[12px] ${text}`}>{c.reason}</p>}
        {c.rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className={`w-full text-[12px] ${text}`}>
              <caption className="sr-only">Every grid check, a failure first</caption>
              <thead>
                <tr className={headRow}>
                  <th scope="col" className="w-1/4 py-1 text-left font-medium">Result</th>
                  <th scope="col" className={`${cell} text-left font-medium`}>Check</th>
                  <th scope="col" className={`${cell} text-right font-medium`}>Value and limit</th>
                  {expert && <th scope="col" className={`${cell} text-left font-medium`}>Source</th>}
                </tr>
              </thead>
              <tbody>{c.rows.map((r, i) => <Check key={i} of={r} current={current} expert={expert} />)}</tbody>
            </table>
          </div>
        )}
        <More of={c} what="checks" />
        {c.skipped.rows.map(x => <p key={x} className="pt-1.5 text-[11px] text-muted">{x}</p>)}
        <More of={c.skipped} what="reasons" />
        <p className="flex flex-wrap gap-x-4 pt-1.5 text-[11px] text-muted">
          <Fact name="Grid code">{c.grid_code}</Fact>
          <Fact name="Control strategy">{c.strategy}</Fact>
          {c.note}
        </p>
      </div>
    </PageSection>
  )
}

/** `children` stand between what the design adds and the grid checks. */
export function IntegratedDesignTables({ tables, current, children }: { tables: DesignTables; current: boolean; children?: ReactNode }) {
  return (
    <>
      <BeforeAfter of={tables} current={current} />
      <Adds of={tables} current={current} />
      {children}
      <Checks of={tables.checks} current={current} />
    </>
  )
}
