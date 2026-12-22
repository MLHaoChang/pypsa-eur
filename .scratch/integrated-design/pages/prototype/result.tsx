// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. Screen B, the result page. Two arrangements of the same blocks, `layout=`:
//   A "In order": verdict, before and after, upgrades, curve, causes, grid checks.
//   B "Curve first": the curve is the way in; picking a point shows that design beside it.
import { useState, type ReactNode } from 'react'
import { CartesianGrid, ErrorBar, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, XAxis, YAxis } from 'recharts'
import { Check as Tick, Minus, X } from 'lucide-react'
import ResultState, { StatePill } from '@app/components/ResultState'
import { ChartFrame, ChartSourceProvider, CHART_TICK } from '@app/components/charts/chartTheme'
import {
  BASE, BEST, CHOSEN, CONTROL, POINTS, SHARES, STEPS, byId, checks, goalSentence, unitsText,
  type Check, type Goal, type Point, type RunState, type Version,
} from './data'

export type Mode = 'guided' | 'expert'
export const eur = (m: number) => `€ ${m.toFixed(1)} m`
const one = (v: number) => v.toFixed(1)
const card = 'rounded-card border border-border bg-bg-2'
export const btn = 'rounded-control border border-border-2 bg-bg px-2.5 py-1 text-[11px] font-semibold text-text hover:border-border-3 disabled:opacity-50'
export const primary = 'rounded-control bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-50'
export const link = 'text-[11px] text-link underline underline-offset-2'

const TONE = { good: 'text-success bg-success/12', warn: 'text-warn bg-warn/12', bad: 'text-danger bg-danger/12', info: 'text-info bg-info/12', plain: 'text-muted bg-muted/12' }
export function Pill({ tone, children }: { tone: keyof typeof TONE; children: ReactNode }) {
  return <span className={`inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${TONE[tone]}`}>{children}</span>
}
function Block({ title, note, source, children, id }: { title: string; note?: ReactNode; source?: string; children: ReactNode; id: string }) {
  return (
    <section aria-labelledby={id} data-block={id} className={`${card} flex min-w-0 flex-col gap-2 px-4 py-3`}>
      <header>
        <h3 id={id} className="text-h3 font-semibold text-text">{title}</h3>
        {note && <p className="mt-0.5 text-[11.5px] leading-snug text-muted">{note}</p>}
      </header>
      {children}
      {source && <p className="mt-auto pt-1 text-[10.5px] text-muted">From: {source}</p>}
    </section>
  )
}

const simSource = (v: Version, quick: boolean) => quick
  ? 'outage simulation · 500 draws · one week of hours · no load flow of the outage states'
  : v === 'first' ? 'outage simulation · 2,000 draws · one week of hours, scaled to a year'
    : 'outage simulation with AC load flow · 20,000 draws · every hour of the year'

export interface ResultProps {
  mode: Mode; version: Version; state: RunState; layout: 'A' | 'B'; goal: Goal
  go: (to: 'goal' | 'run') => void; setState: (s: RunState) => void; say: (s: string) => void
}

export function ResultPage(props: ResultProps) {
  const { state, version, mode, layout, goal, go, say } = props
  const target = Number(goal.reliability[0].value) || 3
  const shown = state === 'not_reached' ? BEST : CHOSEN
  const [picked, setPicked] = useState<string | null>(null)
  const quick = state === 'quick'
  const view = picked ? byId(picked) : shown
  const goalAt = state === 'not_reached' ? 0.5 : target
  const sentence = state === 'not_reached' ? goalSentence({ ...goal, reliability: goal.reliability.map((r, i) => (i ? r : { ...r, value: '0.5' })) }, version) : goalSentence(goal, version)

  const goalLine = (
    <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-text" data-block="goal">
      <span><span className="font-semibold">Goal: </span>{sentence}</span>
      <button type="button" className={link} onClick={() => go('goal')}>Change the goal ›</button>
    </p>
  )

  if (state === 'empty') return (
    <Page>{goalLine}
      <ResultState state="not_run" reason="The integrated design has not run for this project. It works out how reliable the site is as first dimensioned, finds the cheapest upgrades that reach the goal, and checks the grid with them."
        action={{ label: 'Go to Readiness and run ›', onClick: () => go('run') }} />
    </Page>
  )

  if (state === 'running' || state === 'stopped' || state === 'failed') return (
    <Page>{goalLine}
      <Progress {...props} />
      <h3 className="text-h3 font-semibold text-text">What is known so far</h3>
      <Compare mode={mode} version={version} view={null} target={goalAt} quick={false} goal={goal} pendingWord={state === 'running' ? 'not finished yet' : 'not calculated'} />
    </Page>
  )

  const compare = <Compare mode={mode} version={version} view={view} target={goalAt} quick={quick} goal={goal} picked={picked !== null} />
  const curve = <Curve {...{ mode, version, target: goalAt, chosen: shown, picked, setPicked, say, quick }} />
  const upgrades = <Upgrades title={state === 'not_reached' && !picked ? 'The closest design adds' : 'What to add'} mode={mode} version={version} view={view} quick={quick} />
  const causes = version === 'full' && !quick ? <Causes view={view} chosen={shown} /> : null
  const grid = <GridChecks mode={mode} state={state} version={version} picked={picked !== null} say={say} quick={quick} />
  return (
    <ChartSourceProvider value={{ line: null as unknown as string, stale: state === 'stale' }}>
      <Page>
        {goalLine}
        <Verdict {...props} shown={shown} target={goalAt} />
        <div className={`flex flex-col gap-3 ${state === 'stale' ? 'is-stale' : ''}`}>
          {picked && picked !== shown.id && (
            <p role="status" className="flex flex-wrap items-center gap-3 rounded-card border border-border-2 bg-panel px-4 py-2 text-[12px] text-text">
              <span>You are looking at {unitsText(view)} for {eur(view.capex)}, not at the {state === 'not_reached' ? 'closest' : 'proposed'} design.</span>
              <button type="button" className={btn} onClick={() => setPicked(null)}>Back to the {state === 'not_reached' ? 'closest' : 'proposed'} design</button>
            </p>
          )}
          {layout === 'A' && mode === 'expert' ? <>
            {compare}
            <div className="grid items-start gap-3 lg:grid-cols-[3fr_2fr]">{curve}<div className="flex flex-col gap-3">{upgrades}{causes}</div></div>
            {grid}
          </> : layout === 'A' ? <>
            <div className="grid gap-3 lg:grid-cols-[3fr_2fr]">{compare}{upgrades}</div>
            <div className={causes ? 'grid gap-3 lg:grid-cols-[3fr_2fr]' : ''}>{curve}{causes}</div>
            {grid}
          </> : <>
            <div className="grid gap-3 lg:grid-cols-[3fr_2fr]">{curve}<div className="flex flex-col gap-3">{upgrades}{causes}</div></div>
            {compare}{grid}
          </>}
        </div>
      </Page>
    </ChartSourceProvider>
  )
}

const Page = ({ children }: { children: ReactNode }) => <div className="mx-auto flex max-w-[1180px] flex-col gap-3 px-4 pb-24 pt-3">{children}</div>

// ── The answer first ──
function Verdict({ state, version, go, say, shown, target }: ResultProps & { shown: Point; target: number }) {
  const ok = state !== 'not_reached'
  const quick = state === 'quick'
  const head = quick ? `About ${eur(shown.capex)} of upgrades would reach the goal` : ok
    ? `${eur(shown.capex)} of upgrades reach the reliability goal${state === 'check_fails' ? ', but one grid check fails' : ''}`
    : `No combination of the offered units reaches ${target} h a year`
  const sub = ok
    ? `Expected shortfall falls from ${one(BASE.lole)} to ${one(shown.lole)} h a year. The goal is at most ${target}.`
    : `The closest is ${one(shown.lole)} h a year for ${eur(shown.capex)}: ${unitsText(shown)}. Without upgrades it is ${one(BASE.lole)}.`
  const missing: { text: string; fix?: string; to?: 'run' }[] =
    state === 'validated' ? [] : quick
      ? [{ text: 'This is a quick estimate. Only a full run can validate a design.', fix: 'Go to Readiness and run', to: 'run' }]
      : version === 'first'
        ? [
          ...(state === 'check_fails' ? [{ text: 'One grid check fails: the fault level at the main switchgear.' }] : []),
          { text: 'The load flow of the outage states is not part of the study yet, so nothing shows that the site’s own network can carry the load during an outage.' },
          { text: 'The shortfall comes from one week of hours, scaled to a year.' },
          { text: 'One grid check was not made: voltage unbalance at the grid connection.', fix: 'Load data' },
        ]
        : [
          ...(state === 'check_fails' ? [{ text: 'One grid check fails: the fault level at the main switchgear.' }] : []),
          ...(ok ? [] : [{ text: 'The reliability goal is not reached.' }]),
          { text: 'One grid check was not made: voltage unbalance at the grid connection. The load has no figure for its unbalance.', fix: 'Load data' },
        ]
  return (
    <section aria-label="Result" data-block="verdict" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      {state === 'stale' && (
        <div role="status" className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border pb-3 text-[12px] text-text">
          <StatePill state="stale" />
          <span>The critical load changed from 38 to 42 MW after this run. These figures are for 38 MW.</span>
          <button type="button" className={btn} onClick={() => go('run')}>Go to Readiness and run ›</button>
        </div>
      )}
      <div className={state === 'stale' ? 'is-stale' : ''}>
        <div className="flex flex-wrap items-center gap-2">
          {quick && <Pill tone="info">Quick estimate</Pill>}
          <Pill tone={ok ? 'good' : 'bad'}>{quick ? 'Reliability goal reached in the estimate' : ok ? 'Reliability goal reached' : 'Reliability goal not reached'}</Pill>
          {state === 'check_fails' && <Pill tone="bad">1 grid check fails</Pill>}
          <Pill tone={state === 'validated' ? 'good' : 'warn'}>{state === 'validated' ? 'Validated' : 'Not validated'}</Pill>
        </div>
        <h2 className="mt-2 text-[20px] font-semibold leading-tight text-text">{head}</h2>
        <p className="mt-1 text-[13px] text-text">{sub}</p>
        {!ok && version === 'full' && (
          <p className="mt-1 text-[12px] text-muted">What is left comes mostly from transformers and cables (0.6 of 1.0 h a year). More generators or batteries do not help there.</p>
        )}
        {!ok && (
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" className={btn} onClick={() => go('goal')}>Change the goal ›</button>
            <button type="button" className={btn} onClick={() => say('Opens Assets & sizing, with a Back link to this page.')}>Offer more units ›</button>
          </div>
        )}
        {state === 'validated' ? (
          <p className="mt-2 text-[12px] text-muted">The outage simulation with load flow, the grid checks and the control strategy all ran on this design, and all of them pass.</p>
        ) : (
          <div className="mt-3 border-t border-border pt-2">
            <h3 className="text-[12px] font-semibold text-text">Missing for “validated”</h3>
            <ul className="mt-1 flex flex-col gap-1 text-[12px] leading-snug text-muted">
              {missing.map(m => (
                <li key={m.text} className="flex gap-2"><span aria-hidden>·</span><span>{m.text}{' '}
                  {m.fix && <button type="button" className={link} onClick={() => (m.to ? go(m.to) : say(`Opens ${m.fix}, with a Back link to this page.`))}>{m.fix} ›</button>}
                </span></li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  )
}

// ── Before and after ──
function Compare({ mode, version, view, target, quick, goal, picked, pendingWord }: {
  mode: Mode; version: Version; view: Point | null; target: number; quick: boolean; goal: Goal; picked?: boolean; pendingWord?: string
}) {
  const expert = mode === 'expert'
  const isOn = (id: string) => [...goal.reliability, ...goal.sustain, ...goal.limits].find(r => r.id === id && r.on && r.value)
  const lim = (id: string, words: (v: string) => string) => { const r = isOn(id); return r ? words(r.value) : 'no goal' }
  type R = { name: string; base: string; range?: string; now?: string; nowRange?: string; goal: string; ok?: boolean; engine: string; big?: boolean }
  const rows: R[] = [
    { name: 'Expected shortfall', base: `${one(BASE.lole)} h/yr`, range: `${one(BASE.lo)} to ${one(BASE.hi)}`, now: view ? `${one(view.lole)} h/yr` : undefined,
      nowRange: view ? `${one(view.lo)} to ${one(view.hi)}` : undefined, goal: `at most ${target}`, ok: view ? view.hi <= target : undefined, engine: 'Outage simulation', big: true },
    { name: 'Energy not supplied', base: `${BASE.ens} MWh/yr`, now: view ? `${view.ens} MWh/yr` : undefined, goal: lim('ens', v => `at most ${v} ‱`), engine: 'Outage simulation' },
    ...(version === 'full' && !quick ? [
      { name: 'Outages', base: '3.1 per year', now: view ? `${one(0.3 + view.lole * 0.17)} per year` : undefined, goal: lim('freq', v => `at most ${v}`), engine: 'Outage simulation' },
      { name: 'Outage hours of the critical load', base: '5.2 h/yr', now: view ? `${one(view.lole * 0.33)} h/yr` : undefined, goal: lim('crit', v => `at most ${v}`), engine: 'Outage simulation' },
    ] : []),
    { name: 'CO₂', base: `${BASE.co2.toLocaleString('en')} t/yr`, now: view ? `${view.co2.toLocaleString('en')} t/yr` : undefined, goal: lim('co2', v => `at most ${Number(v).toLocaleString('en')}`), engine: 'Cost optimisation' },
    { name: 'Investment in upgrades', base: 'none', now: view ? eur(view.capex) : undefined, goal: lim('budget', v => `budget € ${v} m`), engine: 'Cost optimisation' },
    { name: 'Upgrades, cost per year', base: 'none', now: view ? eur(view.yearly) : undefined, goal: 'no goal', engine: 'Cost optimisation' },
  ]
  const num = 'py-1.5 pl-4 text-right font-mono tabular-nums whitespace-nowrap'
  return (
    <Block id="compare" title="Before and after" source={`${simSource(version, quick)}. CO₂ and cost: cost optimisation`}
      note="“As first dimensioned” is what the site has, plus what it needs to serve the load when nothing fails.">
      <div className="overflow-x-auto">
        <table className="w-full text-[12px] text-text">
          <thead><tr className="border-b border-border text-[11px] text-muted">
            <th scope="col" className="py-1 text-left font-medium"><span className="sr-only">Figure</span></th>
            <th scope="col" className="py-1 pl-4 text-right font-medium">As first dimensioned</th>
            <th scope="col" className="py-1 pl-4 text-right font-semibold text-text">{picked ? 'Design you picked' : 'With upgrades'}</th>
            <th scope="col" className="py-1 pl-4 text-left font-medium">Goal</th>
            {expert && <th scope="col" className="py-1 pl-4 text-left font-medium">Source</th>}
          </tr></thead>
          <tbody>{rows.map(r => (
            <tr key={r.name} className="border-b border-border/60 align-baseline last:border-0">
              <th scope="row" className="py-1.5 text-left font-normal">{r.name}</th>
              <td className={num}><span className={r.big ? 'text-[15px]' : ''}>{r.base}</span>{expert && r.range && <span className="block text-[10.5px] text-muted">{r.range}</span>}</td>
              <td className={num}>{r.now === undefined ? <span className="font-sans text-[11.5px] text-muted">{pendingWord}</span>
                : <span className={r.big ? 'text-[20px] font-semibold' : 'font-semibold'}>{r.now}</span>}
                {expert && r.nowRange && <span className="block text-[10.5px] text-muted">{r.nowRange}</span>}</td>
              <td className={`py-1.5 pl-4 text-[11.5px] ${r.goal === 'no goal' ? 'text-muted' : ''}`}>{r.goal}
                {r.ok !== undefined && <span className={`ml-2 font-semibold ${r.ok ? 'text-success' : 'text-danger'}`}>{r.ok ? 'reached' : 'not reached'}</span>}</td>
              {expert && <td className="py-1.5 pl-4 text-[11px] text-muted">{r.engine}</td>}
            </tr>))}
          </tbody>
        </table>
      </div>
      {expert && view && <p className="text-[11px] text-muted">Small figures: 95 % range of the simulation. A goal counts as reached when the whole range is within it.</p>}
    </Block>
  )
}

// ── The upgrades ──
function Upgrades({ title, mode, version, view, quick }: { title: string; mode: Mode; version: Version; view: Point; quick: boolean }) {
  const without = (g: number, b: number) => POINTS.find(q => q.gens === view.gens - g && q.bats === view.bats - b)
  const rows = [
    ...(view.gens ? [{ name: view.gens > 1 ? `${view.gens} generators` : '1 generator', size: '5 MW each', cost: view.gens * 4.1, less: without(1, 0), left: view.gens > 1 ? 'With one fewer' : 'Without it' }] : []),
    ...(view.bats ? [{ name: view.bats > 1 ? `${view.bats} batteries` : '1 battery', size: '5 MW / 10 MWh', cost: view.bats * 3.6, less: without(0, 1), left: view.bats > 1 ? 'With one fewer' : 'Without it' }] : []),
  ]
  const [open, setOpen] = useState(false)
  return (
    <Block id="upgrades" title={title} source={mode === 'expert' ? `cost optimisation (cost) · ${simSource(version, quick).split(' · ')[0]} (effect)` : 'cost optimisation (cost) and outage simulation (effect)'}
      note={rows.length ? 'The effect is what happens to the shortfall when that unit is left out.' : undefined}>
      {rows.length === 0 ? <p className="text-[12px] text-muted">Nothing: this is the site as first dimensioned.</p> : (
        <ul className="flex flex-col">
          {rows.map(r => (
            <li key={r.name} className="grid grid-cols-[1fr_auto] gap-x-4 border-b border-border/60 py-2 text-[12px]">
              <span><span className="font-semibold text-text">{r.name}</span> <span className="text-muted">· {r.size}</span></span>
              <span className="text-right font-mono tabular-nums">{eur(r.cost)}</span>
              {r.less && <span className="col-span-2 mt-0.5 text-[11.5px] text-muted">{r.left}: <span className="font-mono text-text">{one(r.less.lole)} h/yr</span> instead of {one(view.lole)}</span>}
            </li>
          ))}
          <li className="grid grid-cols-[1fr_auto] gap-x-4 py-2 text-[12px] font-semibold"><span>Together</span><span className="font-mono tabular-nums">{eur(view.capex)}</span></li>
        </ul>
      )}
      <div>
        <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)} className="text-[11px] text-muted hover:text-text">{open ? '▾' : '▸'} Already in the design, no added cost</button>
        {open && <p className="mt-1 text-[11.5px] text-muted">Grid connection 60 MW · 2 transformers of 40 MVA · 4 generators of 5 MW · UPS 40 MW for 10 min</p>}
      </div>
    </Block>
  )
}

// ── Cost against reliability: same axes as the app's front chart (reliability across, cost up) ──
function Curve({ mode, version, target, chosen, picked, setPicked, say, quick }: {
  mode: Mode; version: Version; target: number; chosen: Point; picked: string | null; setPicked: (id: string | null) => void; say: (s: string) => void; quick: boolean
}) {
  const [table, setTable] = useState(mode === 'expert')
  // A design that misses the goal is never called "proposed".
  const name = chosen.hi <= target ? 'Proposed' : 'Closest'
  const data = POINTS.map(q => ({ ...q, x: q.lole, y: q.capex, err: [q.lole - q.lo, q.hi - q.lole],
    tag: q.id === chosen.id ? `${name}: ${unitsText(q)}` : q.id === 'g0b0' ? 'No upgrade' : '' }))
  const current = picked ?? chosen.id
  const next = POINTS[POINTS.findIndex(q => q.id === chosen.id) + 1]
  const dot = (props: { cx?: number; cy?: number; payload?: typeof data[number] }) => {
    const { cx = 0, cy = 0, payload: q } = props
    if (!q) return <g />
    const key = q.id === chosen.id
    const colour = key ? 'var(--color-chart-key)' : 'var(--color-chart-2)'
    return (
      <g style={{ cursor: 'pointer' }} onClick={() => setPicked(q.id === chosen.id ? null : q.id)}>
        <circle cx={cx} cy={cy} r={13} fill="transparent" />
        {q.id === current && <circle cx={cx} cy={cy} r={9} fill="none" style={{ stroke: 'var(--color-text)' }} strokeWidth={1.5} />}
        <circle cx={cx} cy={cy} r={5} style={{ fill: q.front ? colour : 'var(--color-bg)', stroke: colour }} strokeWidth={1.5} />
        {q.tag && <text x={cx + (key ? 6 : 0)} y={cy - 14} textAnchor={key ? 'start' : 'middle'} style={{ fontSize: 11, fontWeight: 600, fill: 'var(--color-text)', stroke: 'var(--color-bg)', strokeWidth: 3, paintOrder: 'stroke' }}>{q.tag}</text>}
      </g>
    )
  }
  const front = data.filter(q => q.front).sort((a, b) => a.x - b.x)
  return (
    <ChartFrame title="Cost against reliability" hint={`${POINTS.length} sets of units simulated`} className="min-w-0"
      right={<button type="button" aria-expanded={table} className={btn} onClick={() => setTable(t => !t)}>{table ? 'Hide table' : 'Show as table'}</button>}>
      <div className="h-[260px]" role="img" aria-label={`Investment against expected shortfall for ${POINTS.length} sets of units. The ${name.toLowerCase()} set costs ${eur(chosen.capex)} and leaves ${one(chosen.lole)} hours a year. The table lists every set.`}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 16, right: 20, bottom: 24, left: 4 }}>
            <CartesianGrid stroke="var(--color-grid)" strokeDasharray="2 4" vertical={false} />
            <XAxis type="number" dataKey="x" domain={[0, 18]} ticks={[0, 3, 6, 9, 12, 15, 18]} tick={CHART_TICK} tickLine={false} stroke="var(--color-grid)"
              label={{ value: 'Expected shortfall (h/yr), lower is more reliable', position: 'insideBottom', offset: -14, style: { fontSize: 10.5, fill: 'var(--color-muted)' } }} />
            <YAxis type="number" dataKey="y" domain={[0, 20]} ticks={[0, 5, 10, 15, 20]} tick={CHART_TICK} tickLine={false} stroke="var(--color-grid)" width={48}
              label={{ value: 'Investment (€ m)', angle: -90, position: 'insideLeft', offset: 12, style: { fontSize: 10.5, fill: 'var(--color-muted)', textAnchor: 'middle' } }} />
            <ReferenceLine x={target} stroke="var(--color-text)" strokeDasharray="4 3" label={{ value: `Goal ${target}`, position: 'top', style: { fontSize: 10.5, fill: 'var(--color-text)' } }} />
            <Scatter data={front} line={{ stroke: 'var(--color-chart-4)', strokeWidth: 1.25 }} shape={() => <g />} isAnimationActive={false} />
            <Scatter data={data} shape={dot} isAnimationActive={false}>
              <ErrorBar dataKey="err" direction="x" width={4} stroke="var(--color-muted)" strokeWidth={1} />
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-[10.5px] text-muted">
        <span><Dot fill="var(--color-chart-key)" /> {name.toLowerCase()}</span><span><Dot fill="var(--color-chart-2)" /> other sets</span>
        <span><Dot hollow /> another set costs no more and is more reliable</span><span>ring: shown on this page</span><span>whiskers: 95 % range</span>
      </p>
      {chosen.id === 'g2b1' && next && (
        <p className="mt-2 text-[12px] text-text">For {eur(next.capex - chosen.capex)} more, {unitsText(next)} would leave {one(next.lole)} h a year instead of {one(chosen.lole)}.{' '}
          <button type="button" className={link} onClick={() => setPicked(next.id)}>Look at this design</button></p>
      )}
      {table && (
        <div className="mt-2 overflow-x-auto"><table className="w-full text-[11.5px]">
          <thead><tr className="text-[11px] text-muted"><th scope="col" className="py-1 text-left font-medium">Units added</th><th scope="col" className="py-1 text-right font-medium">Investment (€ m)</th>
            <th scope="col" className="py-1 pl-4 text-right font-medium">Shortfall (h/yr)</th><th scope="col" className="py-1 pl-4 text-right font-medium">95 % range</th><th scope="col" className="py-1 pl-4 text-left font-medium">Goal</th><th scope="col"><span className="sr-only">Show</span></th></tr></thead>
          <tbody>{POINTS.map(q => (
            <tr key={q.id} aria-current={q.id === current || undefined} className={`border-t border-border/60 ${q.id === current ? 'bg-panel-2 font-semibold' : ''}`}>
              <td className="py-1">{unitsText(q)}{q.id === chosen.id && <span className="ml-2 font-normal text-muted">{name.toLowerCase()}</span>}</td>
              <td className="py-1 text-right font-mono">{one(q.capex)}</td><td className="py-1 pl-4 text-right font-mono">{one(q.lole)}</td>
              <td className="py-1 pl-4 text-right font-mono text-muted">{one(q.lo)} to {one(q.hi)}</td>
              <td className="py-1 pl-4">{q.hi <= target ? 'reached' : 'not reached'}</td>
              <td className="py-1 pl-3 text-right">{q.id === current ? <span className="font-normal text-muted">shown</span> : <button type="button" className={link} onClick={() => setPicked(q.id === chosen.id ? null : q.id)} aria-label={`Show ${unitsText(q)}`}>Show</button>}</td>
            </tr>))}</tbody>
        </table></div>
      )}
      {version === 'full' && picked && picked !== chosen.id && (
        <button type="button" className={`${btn} mt-2`} onClick={() => say('Asks first: the grid checks then have to run again on this design.')}>Use this design</button>
      )}
      <p className="mt-2 text-[10.5px] text-muted">From: {simSource(version, quick)}</p>
    </ChartFrame>
  )
}
const Dot = ({ fill, hollow }: { fill?: string; hollow?: boolean }) => (
  <svg width="10" height="10" aria-hidden className="inline-block align-[-1px]"><circle cx="5" cy="5" r="3.5" strokeWidth="1.5" style={{ fill: hollow ? 'none' : fill, stroke: hollow ? 'var(--color-chart-2)' : fill }} /></svg>
)

// ── What causes the shortfall ──
function Causes({ view, chosen }: { view: Point; chosen: Point }) {
  const known = view.id === chosen.id
  const max = 9.6
  return (
    <Block id="causes" title="Which outages cause the shortfall" note="Hours per year. Each hour counts once, under the outage that started it." source="outage simulation with AC load flow">
      {!known ? <p className="text-[12px] text-muted">Only calculated for the proposed design and the site as first dimensioned.</p> : (
        <table className="w-full text-[11.5px] text-text">
          <thead><tr className="text-[11px] text-muted"><th scope="col" className="text-left font-medium">Outage</th><th scope="col" className="w-[42%]"><span className="sr-only">Bars</span></th><th scope="col" className="text-right font-medium">Before</th><th scope="col" className="pl-3 text-right font-medium">After</th></tr></thead>
          <tbody>{SHARES.map(s => {
            const after = chosen.id === 'g3b1' ? s.best : s.chosen
            return (
              <tr key={s.cause} className="border-t border-border/60 align-middle">
                <th scope="row" className="py-1.5 pr-2 text-left font-normal leading-snug">{s.cause}</th>
                <td aria-hidden><span className="block h-[7px] rounded-[1px]" style={{ width: `${100 * s.base / max}%`, background: 'var(--color-chart-4)' }} />
                  <span className="mt-[2px] block h-[7px] rounded-[1px]" style={{ width: `${100 * after / max}%`, background: 'var(--color-chart-key)' }} /></td>
                <td className="text-right font-mono tabular-nums text-muted">{one(s.base)}</td><td className="pl-3 text-right font-mono font-semibold tabular-nums">{one(after)}</td>
              </tr>)
          })}
          <tr className="border-t border-border-2"><th scope="row" className="py-1.5 text-left font-semibold">Together</th><td /><td className="text-right font-mono text-muted">{one(BASE.lole)}</td><td className="pl-3 text-right font-mono font-semibold">{one(chosen.lole)}</td></tr>
          </tbody>
        </table>
      )}
    </Block>
  )
}

// ── Grid checks ──
const CHECK: Record<Check['state'], { word: string; tone: string; Icon: typeof Tick }> = {
  pass: { word: 'Passes', tone: 'text-success', Icon: Tick }, fail: { word: 'Fails', tone: 'text-danger', Icon: X }, not_checked: { word: 'Not checked', tone: 'text-warn', Icon: Minus },
}
function GridChecks({ mode, state, version, picked, say, quick }: { mode: Mode; state: RunState; version: Version; picked: boolean; say: (s: string) => void; quick: boolean }) {
  const rows = [...checks(state)].sort((a, b) => ['fail', 'not_checked', 'pass'].indexOf(a.state) - ['fail', 'not_checked', 'pass'].indexOf(b.state))
  const n = (s: Check['state']) => rows.filter(r => r.state === s).length
  const [open, setOpen] = useState(true)
  if (quick) return <Block id="grid" title="Grid checks"><p className="text-[12px] text-muted">A quick estimate leaves the grid checks out. The full run makes them on the final design.</p></Block>
  if (picked) return <Block id="grid" title="Grid checks"><p className="text-[12px] text-muted">The grid checks ran on the proposed design only, not on the one you picked.</p></Block>
  return (
    <Block id="grid" title="Grid checks on the final design"
      note={[`${n('pass')} of ${rows.length} pass`, n('fail') ? `${n('fail')} fails` : '', n('not_checked') ? `${n('not_checked')} not checked` : ''].filter(Boolean).join(' · ')}>
      <div className="grid gap-x-8 gap-y-3 lg:grid-cols-[3fr_2fr]">
        <ul className="flex flex-col">
          {rows.map(r => { const c = CHECK[r.state]; return (
            <li key={r.name} className="border-b border-border/60 py-1.5 text-[12px] last:border-0">
              <div className="grid grid-cols-[96px_1fr_auto] items-baseline gap-x-3">
                <span className={`inline-flex items-center gap-1 text-[11px] font-semibold ${c.tone}`}><c.Icon size={12} aria-hidden />{c.word}</span>
                <span className="text-text">{r.name}{mode === 'expert' && <span className="block text-[10.5px] text-muted">{r.engine}</span>}</span>
                <span className="text-right"><span className="font-mono font-semibold">{r.value}</span><span className="block text-[11px] text-muted">{r.limit}</span></span>
              </div>
              {r.why && <p className="mt-0.5 pl-[108px] text-[11.5px] text-muted">{r.why} <button type="button" className={link} onClick={() => say(`Opens ${r.fix}, with a Back link to this page.`)}>{r.fix} ›</button></p>}
            </li>) })}
        </ul>
        <div>
          <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)} className="text-[12px] font-semibold text-text">{open ? '▾' : '▸'} Control strategy used in the checks</button>
          {open && <dl className="mt-1 flex flex-col gap-2 text-[11.5px]">{CONTROL.map(c => <div key={c.unit}><dt className="font-semibold text-text">{c.unit}</dt><dd className="m-0 leading-snug text-muted">{c.does}</dd></div>)}</dl>}
          <p className="mt-2 text-[11.5px] text-muted">Screening only: confirm it in a detailed grid study.</p>
        </div>
      </div>
      <p className="pt-1 text-[10.5px] text-muted">From: campus study · AC load flow, short-circuit calculation{version === 'full' ? ', frequency simulation' : ' and frequency simulation'} · design version of 2026-12-22 14:05</p>
    </Block>
  )
}

// ── Progress of a run ──
function Progress({ state, version, setState, go }: ResultProps) {
  const steps = STEPS[version]
  const at = version === 'full' ? 2 : 1
  const full = version === 'full'
  const word = (i: number) => i < at ? 'Done' : i > at ? 'Waiting' : state === 'running' ? 'Running' : state === 'failed' ? 'Failed' : 'Cancelled'
  const tone = (i: number) => (i < at ? 'good' : i > at ? 'plain' : state === 'running' ? 'info' : state === 'failed' ? 'bad' : 'warn') as keyof typeof TONE
  const head = state === 'running' ? `Step ${at + 1} of ${steps.length}: ${steps[at].name.toLowerCase()}`
    : state === 'failed' ? `The run failed in step ${at + 1} of ${steps.length}` : `Cancelled in step ${at + 1} of ${steps.length}`
  const line = state === 'running' ? (full ? '2 h 45 min so far · about 3 h 15 min left' : '3 min so far · about 5 min left')
    : state === 'failed' ? (full ? 'The computer ran out of memory while it simulated set 3 of 6. The finished parts are saved.' : 'The solver reported an error, so the upgrades could not be worked out.')
      : full ? 'The finished parts are saved. Resume goes on with set 3 of 6.' : 'Run again starts from the beginning.'
  return (
    <section aria-label="Run progress" data-block="progress" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-[18px] font-semibold text-text">{head}</h2><p className="mt-0.5 text-[12px] text-text">{line}</p>
          {state === 'running' && <p className="mt-0.5 text-[11.5px] text-muted">{full ? 'The estimate comes from the parts already finished, so it can still change. You can close the app: the run goes on and saves each finished part.' : 'The estimate comes from the step already finished, so it can still change.'}</p>}</div>
        <div className="flex gap-2">
          {state === 'running' ? <button type="button" className={btn} onClick={() => setState('stopped')}>Cancel the run</button> : <>
            {full && <button type="button" className={primary} onClick={() => setState('running')}>Resume</button>}
            <button type="button" className={btn} onClick={() => go('run')}>Go to Readiness and run ›</button></>}
        </div>
      </div>
      <ol className="mt-3 flex flex-col">
        {steps.map((s, i) => (
          <li key={s.name} aria-current={i === at ? 'step' : undefined} className="grid grid-cols-[20px_1fr_auto] gap-x-3 border-t border-border py-2 text-[12px]">
            <span className="text-right font-mono text-muted">{i + 1}</span>
            <div><span className="font-semibold text-text">{s.name}</span> <span className="text-muted">{s.does}</span>
              <span className="block text-[10.5px] text-muted">{s.engine}</span>
              {i === at && s.share !== undefined && state !== 'failed' && <>
                <div role="progressbar" aria-label={s.name} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(s.share * 100)} className="mt-1.5 h-1.5 max-w-[420px] overflow-hidden rounded-full bg-border-2"><div className="h-full bg-info" style={{ width: `${s.share * 100}%` }} /></div>
                <span className="mt-1 block text-[11px] text-muted">{s.count}</span></>}
            </div>
            <span className="flex flex-col items-end gap-1"><Pill tone={tone(i)}>{word(i)}</Pill>
              <span className="text-[11px] text-muted">{i < at ? s.took : state === 'running' ? s.left : ''}</span></span>
          </li>))}
      </ol>
    </section>
  )
}
