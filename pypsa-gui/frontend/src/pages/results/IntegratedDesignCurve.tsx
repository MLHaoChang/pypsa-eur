// Cost against reliability: every design the search simulated, as a chart and as a table. The words, the figures
// and which designs no other beats come from the backend (`services/integrated_design/curve.py`); this file only
// draws them.
import { useState } from 'react'
import { CartesianGrid, ErrorBar, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, XAxis, YAxis } from 'recharts'
import type { CurveGoal, CurvePoint, CurveSet, DesignCurve } from '../../api/integratedDesign'
import { CHART_HEIGHT } from '../../components/charts/chartTheme'
import { PageSection } from '../../components/PageKit'
import { useUIStore } from '../../store/uiStore'
import { SYMBOL } from '../../utils/money'
import { More } from './IntegratedDesignTables'
import { CHART_AXIS, CHART_GRID, yAxisLabel } from './shared'
import { niceTicks, tickText } from './TornadoChart'

export const CURVE_TITLE = 'Cost against reliability'

const button = 'rounded-control border border-border-2 bg-bg px-2.5 py-1 text-[11.5px] text-text hover:border-accent'
const muted = { fontSize: 10.5, fill: 'var(--color-muted)' }

interface Dot { x: number; y: number; err: [number, number]; set: CurveSet; point: CurvePoint }

/** The designs with a figure for this goal, in the order of their cost. */
export function dotsOf(sets: readonly CurveSet[], goal: CurveGoal): Dot[] {
  return sets.flatMap((set, i) => {
    const point = goal.points[i]
    if (point.at == null || point.low == null || point.high == null) return []
    return [{ x: point.at, y: set.amount, err: [point.at - point.low, point.high - point.at] as [number, number], set, point }]
  })
}

/** An axis that holds `values` with a little room, on round ticks; `above` is the room at its upper end. */
export function axisOf(values: readonly number[], most = Infinity, above = 0.06): { domain: [number, number]; ticks: number[]; step: number } {
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || Math.abs(hi) || 1, top = hi + span * above
  const { ticks, step } = niceTicks(lo, Math.min(most, top), 7)
  return { domain: [lo - span * 0.06, top], ticks, step }
}

const colourOf = (chosen: boolean) => (chosen ? 'var(--color-chart-key)' : 'var(--color-chart-2)')

function Mark({ x, y, filled, chosen, breaks, partial }: { x: number; y: number; filled: boolean; chosen: boolean; breaks: boolean; partial: boolean }) {
  const colour = colourOf(chosen), style = { fill: filled ? colour : 'var(--color-bg)', stroke: colour }
  return (
    <>
      {partial && <path d={`M${x} ${y - 5} v-10 m-3 3.5 l3 -3.5 l3 3.5`} fill="none" style={{ stroke: colour }} strokeWidth={1.5} />}
      {breaks ? <path d={`M${x - 5.5} ${y - 4.5} h11 l-5.5 10 z`} style={style} strokeWidth={1.5} />
        : <circle cx={x} cy={y} r={4.5} style={style} strokeWidth={1.5} />}
    </>
  )
}

const filled = (d: Dot) => d.set.chosen || d.point.line != null

function Point({ cx, cy, payload: d }: { cx?: number; cy?: number; payload?: Dot }) {
  if (cx == null || cy == null || !d) return <g />
  return (
    <g data-point={d.set.breaks ? 'breaks' : 'keeps'} data-hollow={!filled(d) || undefined}>
      <Mark x={cx} y={cy} filled={filled(d)} chosen={d.set.chosen} breaks={!!d.set.breaks} partial={d.set.partial} />
      <circle cx={cx} cy={cy} r={11} fill="transparent" />
      <title>{`${d.set.name}: ${d.set.cost}, ${d.point.value}${d.point.range && ` (${d.point.range})`}${d.set.breaks && `, breaks ${d.set.breaks}`}`}</title>
    </g>
  )
}

function Tag({ cx, cy, payload: d, middle }: { cx?: number; cy?: number; payload?: Dot; middle: number }) {
  if (cx == null || cy == null || !d?.set.tag) return <g />
  const right = d.x > middle
  return (
    <text x={cx + (right ? 6 : -4)} y={cy - (d.set.partial ? 19 : 10)} textAnchor={right ? 'end' : 'start'} fontSize={11} fontWeight={600}
      fill="var(--color-text)" stroke="var(--color-bg)" strokeWidth={4} paintOrder="stroke" style={{ pointerEvents: 'none' }}>{d.set.tag}</text>
  )
}

function Chart({ of, goal }: { of: DesignCurve; goal: CurveGoal }) {
  const dots = dotsOf(of.sets, goal)
  if (dots.length < 2) return <p className="text-[12px] text-muted">Too few designs have a figure for a chart. The table lists them all.</p>
  const x = axisOf([...dots.flatMap(d => [d.x - d.err[0], d.x + d.err[1]]), goal.at, ...(goal.lower ? [0] : [])], goal.unit === '%' ? 100 : undefined)
  // Room for the name above the uppermost point.
  const y = axisOf([0, ...dots.map(d => d.y)], undefined, 0.2)
  // The chosen design last, so that one on the same place does not cover it.
  const drawn = [...dots.filter(d => !d.set.chosen), ...dots.filter(d => d.set.chosen)]
  const lines = [...new Set(dots.flatMap(d => d.point.line ?? []))]
  const cost = `${of.cost} (${SYMBOL[of.currency] ?? of.currency})`
  return (
    <div style={{ height: CHART_HEIGHT.lg }} role="img" data-testid="design-curve-chart"
      aria-label={`${of.cost} against ${goal.axis} for ${dots.length} designs. The table lists every one.`}>
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 26, right: 24, bottom: 24, left: 8 }}>
          <CartesianGrid {...CHART_GRID} />
          {/* allowDataOverflow: the library otherwise widens the cost axis by the whiskers of the other one. */}
          <XAxis {...CHART_AXIS} type="number" dataKey="x" allowDataOverflow domain={x.domain} ticks={x.ticks} tickFormatter={(v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 6 })}
            label={{ value: `${goal.axis}, ${goal.lower ? 'lower' : 'higher'} is more reliable`, position: 'insideBottom', offset: -14, style: muted }} />
          <YAxis {...CHART_AXIS} type="number" dataKey="y" allowDataOverflow domain={y.domain} ticks={y.ticks} width={56}
            tickFormatter={(v: number) => tickText(v, y.step, y.domain[1] - y.domain[0])} label={yAxisLabel(cost)} />
          <ReferenceLine x={goal.at} stroke="var(--color-text)" strokeDasharray="4 3"
            label={{ value: `Goal: ${goal.limit}`, position: goal.at > (x.domain[0] + x.domain[1]) / 2 ? 'insideTopRight' : 'insideTopLeft', style: { fontSize: 10.5, fill: 'var(--color-text)' } }} />
          {lines.map(l => (
            <Scatter key={l} data={dots.filter(d => d.point.line === l)} shape={() => <g />} isAnimationActive={false}
              line={{ stroke: 'var(--color-chart-4)', strokeWidth: 1.25 }} />
          ))}
          <Scatter data={drawn} shape={<Point />} isAnimationActive={false}>
            <ErrorBar dataKey="err" direction="x" width={4} stroke="var(--color-muted)" strokeWidth={1} />
          </Scatter>
          {/* The names last, so that no point covers them. */}
          <Scatter data={dots} shape={<Tag middle={(x.domain[0] + x.domain[1]) / 2} />} isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  )
}

function Key({ dots }: { dots: Dot[] }) {
  const item = (words: string, look: Partial<Parameters<typeof Mark>[0]>) => (
    <span key={words} className="inline-flex items-center gap-1">
      <svg width="13" height={look.partial ? 21 : 13} aria-hidden>
        <Mark x={6.5} y={look.partial ? 15.5 : 6.5} filled chosen={false} breaks={false} partial={false} {...look} />
      </svg>{words}
    </span>
  )
  const chosen = dots.find(d => d.set.chosen)
  return (
    <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted" data-testid="design-curve-key">
      {chosen && item(chosen.set.tag, { chosen: true })}
      {dots.some(d => !d.set.chosen) && item('other designs', {})}
      {dots.some(d => !filled(d)) && item('hollow: another design costs no more and is at least as reliable', { filled: false })}
      {dots.some(d => d.set.breaks) && item('breaks a rule of the project', { breaks: true })}
      {dots.some(d => d.set.partial) && item('costs more than drawn: a price is missing', { partial: true })}
      {dots.some(d => d.err[0] || d.err[1]) && <span>whiskers: the range of the figure</span>}
    </p>
  )
}

function Table({ of, goal, current }: { of: DesignCurve; goal: CurveGoal; current: boolean }) {
  const staged = goal.points.some(p => p.period != null), rules = of.sets.some(s => s.breaks)
  const cell = 'py-1.5 pl-4', left = `${cell} text-left font-medium`, right = `${cell} text-right font-medium`
  const figure = 'whitespace-nowrap text-right font-mono tabular-nums'
  return (
    <div className="mt-2 overflow-x-auto">
      <table data-testid="design-curve-table" className={`w-full text-[12px] ${current ? 'text-text' : 'text-muted'}`}>
        <caption className="sr-only">Every design with its cost and its figure for the goal</caption>
        <thead>
          <tr className="border-b border-border text-[11px] text-muted">
            <th scope="col" className="py-1 text-left font-medium">Upgrades</th>
            <th scope="col" className={right}>{of.cost}</th>
            <th scope="col" className={right}>{goal.axis}</th>
            <th scope="col" className={right}>Range</th>
            {staged && <th scope="col" className={left}>Worst period</th>}
            <th scope="col" className={left}>This goal</th>
            {rules && <th scope="col" className={left}>Breaks</th>}
          </tr>
        </thead>
        <tbody>
          {of.sets.map((s, i) => {
            const p = goal.points[i]
            return (
              <tr key={i} className={`border-b border-border/60 align-baseline last:border-0 ${s.chosen ? 'bg-panel-2 font-semibold' : ''}`}>
                <th scope="row" className={`py-1.5 text-left ${s.chosen ? '' : 'font-normal'}`}>
                  {s.name}{s.tag && s.tag !== s.name && <span className="ml-2 font-normal text-muted">{s.tag}</span>}
                </th>
                <td className={`${cell} ${figure}`}>{s.cost}</td>
                <td className={p.at == null ? `${cell} text-right` : `${cell} ${figure}`}>{p.value}</td>
                <td className={`${cell} ${figure} text-muted`}>{p.range}</td>
                {staged && <td className={cell}>{p.period}</td>}
                <td className={cell}>{p.word}</td>
                {rules && <td className={`${cell} font-normal`}>{s.breaks}</td>}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function IntegratedDesignCurve({ curve, current }: { curve: DesignCurve; current: boolean }) {
  const expert = useUIStore(s => s.uiMode) === 'expert'
  const [open, setOpen] = useState<boolean | null>(null)
  const [picked, setPicked] = useState(0)
  const { rows } = curve.goals
  const goal = rows[picked] ?? rows[0], table = open ?? expert
  return (
    <PageSection title={CURVE_TITLE} hint={curve.count}
      right={<button type="button" aria-expanded={table} className={button} onClick={() => setOpen(!table)}>{table ? 'Hide table' : 'Show as table'}</button>}>
      <div data-testid="design-curve">
        {rows.length > 1 && (
          <div role="group" aria-label="Goal on the chart" className="mb-2 flex flex-wrap items-center gap-2 text-[12px] text-text">
            Goal on the chart
            {rows.map((g, i) => (
              <button key={i} type="button" aria-pressed={g === goal} onClick={() => setPicked(i)}
                className={`${button} text-left ${g === goal ? 'bg-panel-2 font-semibold underline underline-offset-4' : ''}`}>{g.name}</button>
            ))}
          </div>
        )}
        <More of={curve.goals} what="goals" />
        <Chart of={curve} goal={goal} />
        <Key dots={dotsOf(curve.sets, goal)} />
        {goal.more && <p className={`mt-2 text-[12px] ${current ? 'text-text' : 'text-muted'}`}>{goal.more}</p>}
        {curve.notes.map(x => <p key={x} className="mt-1 text-[12px] leading-snug text-muted">{x}</p>)}
        {table && <Table of={curve} goal={goal} current={current} />}
      </div>
    </PageSection>
  )
}
