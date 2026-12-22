// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. Screen B, the result page, "the answer first" (owner decision RESULT-PAGE-1):
// answer, periods, before and after, what to add, curve, causes, the campus in an outage, grid checks.
// One set of blocks for every site type: they read the facts of a Site and never ask which type it is.
import { Fragment, useState, type ReactNode } from 'react'
import { CartesianGrid, ErrorBar, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, XAxis, YAxis } from 'recharts'
import { Check as Tick, Minus, X } from 'lucide-react'
import ResultState, { StatePill } from '@app/components/ResultState'
import { ChartFrame, ChartSourceProvider, CHART_TICK } from '@app/components/charts/chartTheme'
import {
  MEANINGS, OUTCOME, STEPS, atWorst, baseFigs, bought, chosenFor, closest, goalFor, goalRows, goalSentence, noUpgrade, outcome, plain, points, show, split, unitCount, unitsText,
  type Check, type Goal, type Meaning, type Outcome, type Point, type RunState, type Site, type TableRow, type Version,
} from './data'
import { CampusOneLine, OneLineKey, changes } from './oneline'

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
  : v === 'first' ? 'outage simulation · 20,000 draws · one week of hours, scaled to a year'
    : 'outage simulation with AC load flow · 20,000 draws · every hour of the year'
const OUTCOME_TONE: Record<Outcome, string> = { reached: 'text-success', not_reached: 'text-danger', not_decided: 'text-warn' }
const select = 'rounded-control border border-border-2 bg-bg px-2 py-1 text-[12px] text-text'

export interface ResultProps {
  site: Site; mode: Mode; version: Version; state: RunState; goal: Goal
  go: (to: 'goal' | 'run') => void; setState: (s: RunState) => void; say: (s: string) => void
}

export function ResultPage(props: ResultProps) {
  const { site, state, version, mode, goal, go, say } = props
  const missed = state === 'not_reached'
  const shown = missed ? closest(site) : chosenFor(site)
  const target = goalFor(site, state)
  const [picked, setPicked] = useState<string | null>(null)
  const [at, setAt] = useState(shown.worst)
  const [meaning, setMeaning] = useState<Meaning>('dimensioned')
  const quick = state === 'quick'
  const view = points(site).find(p => p.id === picked) ?? shown
  const staged = site.periods.length > 1
  const name = missed ? 'closest' : 'proposed'

  const goalLine = (
    <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-text" data-block="goal">
      <span><span className="font-semibold">Goal: </span>{goalSentence(site, goal, version, target)}</span>
      <button type="button" className={link} onClick={() => go('goal')}>Change the goal ›</button>
    </p>
  )

  if (state === 'empty') return (
    <Page>{goalLine}
      <ResultState state="not_run" reason="The integrated design has not run for this project. It works out how reliable the site is without upgrades, finds the cheapest upgrades that reach the goal, and checks the grid with them."
        action={{ label: 'Go to Readiness and run ›', onClick: () => go('run') }} />
    </Page>
  )

  const compare = (v: Point | null, pendingWord?: string) => <Compare {...{ site, mode, version, view: v, at, target, quick, goal, meaning, setMeaning, pendingWord }} picked={picked !== null} />
  if (state === 'running' || state === 'stopped' || state === 'failed') return (
    <Page>{goalLine}
      <Progress {...props} />
      <h3 className="text-h3 font-semibold text-text">What is known so far</h3>
      {staged && <PeriodPick {...{ site, at, setAt }} />}
      {compare(null, state === 'running' ? 'not finished yet' : 'not calculated')}
    </Page>
  )

  const curve = <Curve {...{ site, mode, version, target, chosen: shown, name, picked, setPicked, say, quick }} />
  const upgrades = <Upgrades title={missed && !picked ? 'The closest design adds' : 'What to add'} {...{ site, mode, version, view, quick }} />
  const full = version === 'full' && !quick
  const causes = full ? <Causes site={site} known={view.id === shown.id} chosen={shown} at={at} /> : null
  const grid = <GridChecks {...{ site, mode, state, version, say, quick }} year={staged ? site.periods[at].year : null} picked={picked !== null} />
  return (
    <ChartSourceProvider value={{ line: null as unknown as string, stale: state === 'stale' }}>
      <Page>
        {goalLine}
        <Verdict {...props} shown={shown} target={target} />
        <div className={`flex flex-col gap-3 ${state === 'stale' ? 'is-stale' : ''}`}>
          {picked && picked !== shown.id && (
            <p role="status" className="flex flex-wrap items-center gap-3 rounded-card border border-border-2 bg-panel px-4 py-2 text-[12px] text-text">
              <span>You are looking at {unitsText(site, view)} for {eur(view.capex)}, not at the {name} design.</span>
              <button type="button" className={btn} onClick={() => setPicked(null)}>Back to the {name} design</button>
            </p>
          )}
          {staged && <Periods {...{ site, version, view, target, at, setAt }} />}
          {mode === 'expert' ? <>
            {compare(view)}
            <div className="grid items-start gap-3 lg:grid-cols-[3fr_2fr]">{curve}<div className="flex min-w-0 flex-col gap-3">{upgrades}{causes}</div></div>
          </> : <>
            <div className="grid items-start gap-3 lg:grid-cols-[3fr_2fr]">{compare(view)}<div className="flex min-w-0 flex-col gap-3">{upgrades}{causes}</div></div>
            {curve}
          </>}
          {full && <Outage site={site} />}
          {grid}
        </div>
      </Page>
    </ChartSourceProvider>
  )
}

const Page = ({ children }: { children: ReactNode }) => <div className="mx-auto flex max-w-[1180px] flex-col gap-3 px-4 pb-24 pt-3">{children}</div>

// ── The answer first ──
function Verdict({ site, state, version, go, say, shown, target }: ResultProps & { shown: Point; target: number }) {
  const c = site.counted, quick = state === 'quick', fig = atWorst(shown), base = noUpgrade(site)
  // Every period has to hold the goal, so the one furthest from it decides.
  const result = outcome(fig, target, version)
  const missed = result === 'not_reached'
  const staged = site.periods.length > 1
  const inYear = staged ? ` in ${site.periods[shown.worst].year}, the period furthest from the goal` : ''
  const amount = (v: number) => `${show(site, v)} ${c.long}`
  const head = quick ? `About ${eur(shown.capex)} of upgrades would reach the goal`
    : missed ? `No combination of the offered units reaches ${plain(target)} ${c.long}`
      : `${eur(shown.capex)} of upgrades ${result === 'reached' ? 'reach the goal' : `bring ${c.noun} down to ${amount(fig.v)}`}${state === 'check_fails' ? ', but one grid check fails' : ''}`
  const was = show(site, base.figs[shown.worst].v)
  const sub = missed
    ? `The closest design leaves ${amount(fig.v)}${inYear}, for ${eur(shown.capex)}: ${unitsText(site, shown)}. As first dimensioned it is ${was}.`
    : `${c.label} falls from ${was}, as first dimensioned, to ${amount(fig.v)}${inYear}. The goal is at most ${plain(target)}.`
  const open = quick || missed || result === 'reached' ? null
    : version === 'first'
      ? `Not decided yet: in the outage simulation alone the whole range, ${show(site, fig.lo)} to ${show(site, fig.hi)}, is within the goal. The load flow of the outage states can still add to it.`
      : `Not decided yet: the range, ${show(site, fig.lo)} to ${show(site, fig.hi)}, crosses the goal. More draws narrow it.`
  const missing: { text: string; fix?: string; to?: 'run' }[] = state === 'validated' ? [] : quick
    ? [{ text: 'This is a quick estimate. Only a full run can validate a design.', fix: 'Go to Readiness and run', to: 'run' }]
    : [
      ...(state === 'check_fails' ? [{ text: 'One grid check fails: the fault level at the main switchgear.' }] : []),
      ...(missed ? [{ text: 'The goal is not reached.' }] : []),
      ...(version === 'first' ? [
        { text: 'The load flow of the outage states is not part of the study yet, so nothing shows that the site’s own network can carry the load during an outage.' },
        { text: `${c.label} comes from one week of hours, scaled to a year.` },
      ] : result === 'not_decided' ? [{ text: 'It is not decided whether the goal is reached.' }] : []),
      ...site.checks(state).filter(k => k.state === 'not_checked').map(k => ({ text: `One grid check was not made: ${k.name.toLowerCase()}. ${k.why}`, fix: k.fix })),
    ]
  return (
    <section aria-label="Result" data-block="verdict" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      {state === 'stale' && (
        <div role="status" className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border pb-3 text-[12px] text-text">
          <StatePill state="stale" />
          <span>{site.staleText}</span>
          <button type="button" className={btn} onClick={() => go('run')}>Go to Readiness and run ›</button>
        </div>
      )}
      <div className={state === 'stale' ? 'is-stale' : ''}>
        <div className="flex flex-wrap items-center gap-2">
          {quick && <Pill tone="info">Quick estimate</Pill>}
          <Pill tone={quick ? 'info' : result === 'reached' ? 'good' : missed ? 'bad' : 'warn'}>{quick ? 'Goal reached in the estimate' : `Goal ${OUTCOME[result]}`}</Pill>
          {state === 'check_fails' && <Pill tone="bad">1 grid check fails</Pill>}
          <Pill tone={state === 'validated' ? 'good' : 'warn'}>{state === 'validated' ? 'Validated' : 'Not validated'}</Pill>
        </div>
        <h2 className="mt-2 text-[20px] font-semibold leading-tight text-text">{head}</h2>
        <p className="mt-1 text-[13px] text-text">{sub}</p>
        {open && <p className="mt-1 text-[12px] text-text">{open}</p>}
        {missed && version === 'full' && <p className="mt-1 text-[12px] text-muted">{site.leftOver}</p>}
        {missed && (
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

// ── Staged projects: every period has to hold the goal, so they stand side by side and are never averaged ──
function PeriodPick({ site, at, setAt }: { site: Site; at: number; setAt: (i: number) => void }) {
  return (
    <div role="group" aria-label="Period shown below" className="flex flex-wrap items-center gap-2 text-[12px] text-text">Period shown below
      <span className="flex overflow-hidden rounded-control border border-border-2 bg-bg">{site.periods.map((p, i) => (
        <button key={p.year} type="button" aria-pressed={i === at} onClick={() => setAt(i)} className={`px-3 py-1 font-mono text-[12px] ${i === at ? 'bg-panel-2 font-semibold text-text underline underline-offset-4' : 'text-muted hover:text-text'}`}>{p.year}</button>))}</span>
    </div>
  )
}
function Periods({ site, version, view, target, at, setAt }: { site: Site; version: Version; view: Point; target: number; at: number; setAt: (i: number) => void }) {
  const c = site.counted, base = noUpgrade(site)
  return (
    <Block id="periods" title="Period by period" note="The goal has to hold in every period. There is no average over the years. “Before” is the site as first dimensioned.">
      <div className="overflow-x-auto"><table className="w-full text-[12px] text-text">
        <thead><tr className="border-b border-border text-[11px] text-muted">
          <th scope="col" className="py-1 text-left font-medium">From</th><th scope="col" className="py-1 pl-4 text-left font-medium">Site in that period</th><th scope="col" className="py-1 pl-4 text-left font-medium">Bought</th>
          <th scope="col" className="py-1 pl-4 text-right font-medium">Before ({c.unit})</th><th scope="col" className="py-1 pl-4 text-right font-semibold text-text">After ({c.unit})</th><th scope="col" className="py-1 pl-4 text-left font-medium">Goal: at most {plain(target)}</th>
        </tr></thead>
        <tbody>{site.periods.map((p, i) => { const o = outcome(view.figs[i], target, version); const b = bought(site, view).filter(x => x.stage === i); return (
          <tr key={p.year} className={`border-b border-border/60 align-baseline last:border-0 ${i === at ? 'bg-panel-2' : ''}`}>
            <th scope="row" className="py-1.5 pl-1 text-left font-mono font-semibold">{p.year}<span className="ml-2 font-sans text-[11px] font-normal text-muted">stands for {p.weight} years</span></th>
            <td className="py-1.5 pl-4 text-[11.5px]">{p.note}</td><td className="py-1.5 pl-4 text-[11.5px]">{b.length ? b.map(unitCount).join(' + ') : <span className="text-muted">nothing</span>}</td>
            <td className="py-1.5 pl-4 text-right font-mono tabular-nums">{show(site, base.figs[i].v)}</td><td className="py-1.5 pl-4 text-right font-mono font-semibold tabular-nums">{show(site, view.figs[i].v)}</td>
            <td className={`py-1.5 pl-4 text-[11.5px] font-semibold ${OUTCOME_TONE[o]}`}>{OUTCOME[o]}{i === view.worst && <span className="ml-2 font-normal text-muted">furthest from the goal</span>}</td>
          </tr>) })}</tbody>
      </table></div>
      <PeriodPick {...{ site, at, setAt }} />
    </Block>
  )
}

// ── Before and after ──
function Compare({ site, mode, version, view, at, target, quick, goal, meaning, setMeaning, picked, pendingWord }: {
  site: Site; mode: Mode; version: Version; view: Point | null; at: number; target: number; quick: boolean; goal: Goal
  meaning: Meaning; setMeaning: (m: Meaning) => void; picked: boolean; pendingWord?: string
}) {
  const expert = mode === 'expert', staged = site.periods.length > 1
  const base = baseFigs(site, meaning)?.[at], now = view?.figs[at]
  const chosen = site.baselines[meaning], why = 'why' in chosen ? chosen.why : null
  const counted = site.tables[0].rows[0].id
  const goalOf = (id: string) => id === counted ? `at most ${plain(target)}` : (r => (r ? `${r.word ?? 'at most'} ${Number(r.value).toLocaleString('en')}` : ''))(goalRows(goal).find(r => r.id === id && r.on && r.value))
  const num = 'py-1.5 pl-4 text-right font-mono tabular-nums whitespace-nowrap'
  const cols = expert ? 5 : 4
  const judged = version === 'full' && !quick
  const Line = ({ r }: { r: TableRow }) => {
    const main = r.id === counted, o = main && now ? outcome(now, target, quick ? 'first' : version) : null
    const small = 'block text-[10.5px] font-normal text-muted'
    return (
      <tr className="border-b border-border/60 align-baseline last:border-0">
        <th scope="row" className={`py-1.5 text-left font-normal ${r.sub ? 'pl-4 text-[11.5px] text-muted' : ''}`}>{r.sub ? <span className="sr-only">of these, </span> : null}{!judged && r.firstLabel ? r.firstLabel : r.label}</th>
        {r.firstWhy && !judged ? <td colSpan={2} className="py-1.5 pl-4 text-right text-[11.5px] text-muted">{r.firstWhy}</td> : <>
          <td className={num}>{base ? <><span className={main ? 'text-[15px]' : r.sub ? 'text-[11.5px]' : ''}>{r.cell(base.v, judged)}</span>{expert && main && <span className={small}>{show(site, base.lo)} to {show(site, base.hi)}</span>}</> : <span className="font-sans text-[11.5px] text-muted">not calculated</span>}</td>
          <td className={num}>{now ? <><span className={main ? 'text-[20px] font-semibold' : r.sub ? 'text-[11.5px]' : 'font-semibold'}>{r.cell(now.v, judged)}</span>{expert && main && <span className={small}>{show(site, now.lo)} to {show(site, now.hi)}</span>}</> : <span className="font-sans text-[11.5px] text-muted">{pendingWord}</span>}</td></>}
        <td className="whitespace-nowrap py-1.5 pl-4 text-[11.5px]">{r.sub ? '' : goalOf(r.id) || <span className="text-muted">no goal</span>}
          {o && <span className={`block font-semibold ${OUTCOME_TONE[o]}`}>{quick && o === 'not_decided' ? 'estimate only' : OUTCOME[o]}</span>}</td>
        {expert && <td className="py-1.5 pl-4 text-[11px] text-muted">{r.engine}</td>}
      </tr>)
  }
  const Money = ({ label, before, after, limit, engine = 'Cost optimisation' }: { label: string; before: string; after?: string; limit?: string; engine?: string }) => (
    <tr className="border-b border-border/60 align-baseline last:border-0"><th scope="row" className="py-1.5 text-left font-normal">{label}</th><td className={num}>{before}</td>
      <td className={`${num} font-semibold`}>{after ?? <span className="font-sans text-[11.5px] font-normal text-muted">{pendingWord}</span>}</td>
      <td className="py-1.5 pl-4 text-[11.5px]">{limit || <span className="text-muted">no goal</span>}</td>{expert && <td className="py-1.5 pl-4 text-[11px] text-muted">{engine}</td>}</tr>)
  const co2 = (v?: { v: number }) => v && `${Math.round(site.co2 * (view && v === now ? 1.003 : 1)).toLocaleString('en')} t/yr`
  const budget = goalRows(goal).find(r => r.id === 'budget' && r.on && r.value)
  const dim = site.dimensioning
  const dimCost = dim.capex ? eur(dim.capex) : 'none'
  return (
    <Block id="compare" title={`Before and after${staged ? ` · ${site.periods[at].year}` : ''}`} source={`${simSource(version, quick)}. CO₂ and cost: cost optimisation`}>
      <div className="flex flex-col gap-1">
        <label className="flex flex-wrap items-center gap-2 text-[12px] text-text">Compared with
          <select className={select} value={meaning} onChange={e => setMeaning(e.target.value as Meaning)}>
            {(Object.keys(MEANINGS) as Meaning[]).map(m => <option key={m} value={m}>{MEANINGS[m].label}{'why' in site.baselines[m] ? ' (not calculated)' : ''}</option>)}</select></label>
        <p role="status" className="text-[11.5px] leading-snug text-muted">{MEANINGS[meaning].text}{meaning === 'dimensioned' && ` ${dim.text}`}{why && <span className="text-text"> Not calculated: {why}</span>}</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-[12px] text-text">
          <thead><tr className="border-b border-border text-[11px] text-muted">
            <th scope="col" className="py-1 text-left font-medium"><span className="sr-only">Figure</span></th>
            <th scope="col" className="py-1 pl-4 text-right font-medium">{MEANINGS[meaning].label}</th>
            <th scope="col" className="py-1 pl-4 text-right font-semibold text-text">{picked ? 'Design you picked' : 'With upgrades'}</th>
            <th scope="col" className="py-1 pl-4 text-left font-medium">Goal</th>
            {expert && <th scope="col" className="py-1 pl-4 text-left font-medium">Source</th>}
          </tr></thead>
          {site.tables.map(t => (
            <tbody key={t.title}>
              {site.tables.length > 1 && <tr><th scope="rowgroup" colSpan={cols} className="pb-0.5 pt-3 text-left text-[11px] font-semibold text-text">{t.title}</th></tr>}
              {t.rows.map(r => <Fragment key={r.id}>{Line({ r })}</Fragment>)}
            </tbody>))}
          <tbody>
            {site.tables.length > 1 && <tr><th scope="rowgroup" colSpan={cols} className="pb-0.5 pt-3 text-left text-[11px] font-semibold text-text">Emissions and cost</th></tr>}
            {Money({ label: 'CO₂', before: co2(base) ?? 'not calculated', after: co2(now), limit: goalOf('co2') })}
            {dim.capex > 0 && Money({ label: 'Investment, first dimensioning', before: meaning === 'dimensioned' ? dimCost : 'none', after: view ? dimCost : undefined })}
            {Money({ label: `Investment in upgrades${staged ? ', all periods' : ''}`, before: 'none', after: view ? eur(view.capex) : undefined, limit: budget ? `budget € ${budget.value} m` : '' })}
            {Money({ label: 'Upgrades, cost per year', before: 'none', after: view ? eur(view.yearly) : undefined })}
          </tbody>
        </table>
      </div>
      {site.noMeaning && <p className="text-[11.5px] text-muted">{site.noMeaning}</p>}
      {expert && view && <p className="text-[11px] text-muted">Small figures: 95 % range. The goal is reached when the whole range is within it, hours not judged and not checked included; it is not reached when the whole range is above it; otherwise it is not decided.</p>}
    </Block>
  )
}

// ── The upgrades ──
function Upgrades({ site, title, mode, version, view, quick }: { site: Site; title: string; mode: Mode; version: Version; view: Point; quick: boolean }) {
  const rows = bought(site, view), staged = site.periods.length > 1, c = site.counted
  const [open, setOpen] = useState(false)
  return (
    <Block id="upgrades" title={title} source={mode === 'expert' ? `cost optimisation (cost) · ${simSource(version, quick).split(' · ')[0]} (effect)` : 'cost optimisation (cost) and outage simulation (effect)'}
      note={rows.length ? `The effect is what happens to ${c.noun} when that unit is left out${staged ? ', in the period furthest from the goal' : ''}.` : undefined}>
      {rows.length === 0 ? <p className="text-[12px] text-muted">Nothing: this is the site without upgrades.</p> : (
        <ul className="flex flex-col">
          {rows.map((r, i) => (
            <li key={`${r.stage}${r.unit.id}`} className="border-b border-border/60 py-2 text-[12px]">
              {staged && rows[i - 1]?.stage !== r.stage && <p className="mb-1 text-[11px] font-semibold text-muted">Buy for {site.periods[r.stage].year}</p>}
              <div className="grid grid-cols-[1fr_auto] gap-x-4">
                <span><span className="font-semibold text-text">{unitCount(r)}</span> <span className="text-muted">· {r.unit.size}</span></span>
                <span className="text-right font-mono tabular-nums">{eur(r.cost)}</span>
                {r.without && <span className="col-span-2 mt-0.5 text-[11.5px] text-muted">{r.n > 1 ? 'With one fewer' : 'Without it'}: <span className="font-mono text-text">{show(site, atWorst(r.without).v)} {c.unit}</span> instead of {show(site, atWorst(view).v)}</span>}
              </div>
            </li>
          ))}
          <li className="grid grid-cols-[1fr_auto] gap-x-4 py-2 text-[12px] font-semibold"><span>Together</span><span className="font-mono tabular-nums">{eur(view.capex)}</span></li>
        </ul>
      )}
      <div>
        <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)} className="text-[11px] text-muted hover:text-text">{open ? '▾' : '▸'} Already in the design, no added cost</button>
        {open && <p className="mt-1 text-[11.5px] text-muted">{site.has}</p>}
      </div>
    </Block>
  )
}

// ── Cost against reliability: same axes as the app's front chart (reliability across, cost up) ──
const axis = (x: number) => {
  const p = 10 ** Math.floor(Math.log10(x / 4)), step = [1, 2, 2.5, 5, 10].map(k => k * p).find(k => k * 5 >= x) as number
  return Array.from({ length: Math.ceil(x / step) + 1 }, (_, i) => Math.round(i * step * 100) / 100)
}
const ALONE: Record<Outcome, string> = { reached: 'within the goal', not_decided: 'crosses the goal', not_reached: 'above the goal' }
function Curve({ site, mode, version, target, chosen, name, picked, setPicked, say, quick }: {
  site: Site; mode: Mode; version: Version; target: number; chosen: Point; name: string; picked: string | null; setPicked: (id: string | null) => void; say: (s: string) => void; quick: boolean
}) {
  const [table, setTable] = useState(mode === 'expert')
  const all = points(site), c = site.counted, staged = site.periods.length > 1
  const where = staged ? ', period furthest from the goal' : ''
  const Name = name[0].toUpperCase() + name.slice(1)
  const data = all.map(q => ({ ...q, x: atWorst(q).v, y: q.capex, err: [atWorst(q).v - atWorst(q).lo, atWorst(q).hi - atWorst(q).v],
    tag: q.id === chosen.id ? `${Name}: ${unitsText(site, q)}` : q === all[0] ? 'No upgrade' : '' }))
  const xs = axis(Math.max(...all.map(q => atWorst(q).hi))), ys = axis(Math.max(...all.map(q => q.capex)) * 1.12)
  const current = picked ?? chosen.id
  const next = all.find(q => q.capex > chosen.capex && atWorst(q).hi < atWorst(chosen).v)
  // The labels are drawn last, so that no other point covers them.
  const tag = (props: { cx?: number; cy?: number; payload?: typeof data[number] }) => {
    const { cx = 0, cy = 0, payload: q } = props
    if (!q?.tag) return <g />
    const key = q.id === chosen.id
    return <text x={cx + (key ? 8 : 0)} y={cy - 14} textAnchor={key ? 'start' : 'middle'} style={{ pointerEvents: 'none', fontSize: 11, fontWeight: 600, fill: 'var(--color-text)', stroke: 'var(--color-bg)', strokeWidth: 4, paintOrder: 'stroke' }}>{q.tag}</text>
  }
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
      </g>
    )
  }
  const front = data.filter(q => q.front).sort((a, b) => a.x - b.x)
  const judged = version === 'full' && !quick
  return (
    <ChartFrame title="Cost against reliability" hint={`${all.length} sets of units simulated`} className="min-w-0"
      right={<button type="button" aria-expanded={table} className={btn} onClick={() => setTable(t => !t)}>{table ? 'Hide table' : 'Show as table'}</button>}>
      <div className="h-[260px]" data-curve role="img" aria-label={`Investment against ${c.noun} for ${all.length} sets of units${where}. The ${name} set costs ${eur(chosen.capex)} and leaves ${show(site, atWorst(chosen).v)} ${c.long}. The table lists every set.`}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 16, right: 20, bottom: 24, left: 4 }}>
            <CartesianGrid stroke="var(--color-grid)" strokeDasharray="2 4" vertical={false} />
            {/* allowDataOverflow: the chart library otherwise widens the cost axis by the whiskers of the other axis.
                It also clips, so the cost axis starts just below 0 to keep the point without upgrades whole. */}
            <XAxis type="number" allowDataOverflow dataKey="x" domain={[0, xs[xs.length - 1]]} ticks={xs} tickFormatter={v => Number(v).toLocaleString('en')} tick={CHART_TICK} tickLine={false} stroke="var(--color-grid)"
              label={{ value: `${c.label} (${c.unit})${where}, lower is more reliable`, position: 'insideBottom', offset: -14, style: { fontSize: 10.5, fill: 'var(--color-muted)' } }} />
            <YAxis type="number" allowDataOverflow dataKey="y" domain={[-0.06 * ys[ys.length - 1], ys[ys.length - 1]]} ticks={ys} tick={CHART_TICK} tickLine={false} stroke="var(--color-grid)" width={48}
              label={{ value: 'Investment (€ m)', angle: -90, position: 'insideLeft', offset: 12, style: { fontSize: 10.5, fill: 'var(--color-muted)', textAnchor: 'middle' } }} />
            <ReferenceLine x={target} stroke="var(--color-text)" strokeDasharray="4 3" label={{ value: `Goal ${plain(target)}`, position: 'top', style: { fontSize: 10.5, fill: 'var(--color-text)' } }} />
            <Scatter data={front} line={{ stroke: 'var(--color-chart-4)', strokeWidth: 1.25 }} shape={() => <g />} isAnimationActive={false} />
            <Scatter data={data} shape={dot} isAnimationActive={false}>
              <ErrorBar dataKey="err" direction="x" width={4} stroke="var(--color-muted)" strokeWidth={1} />
            </Scatter>
            <Scatter data={data} shape={tag} isAnimationActive={false} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-[10.5px] text-muted">
        <span><Dot fill="var(--color-chart-key)" /> {name}</span><span><Dot fill="var(--color-chart-2)" /> other sets</span>
        {all.some(q => !q.front) && <span><Dot hollow /> another set costs no more and is more reliable</span>}<span>ring: shown on this page</span><span>whiskers: 95 % range</span>
      </p>
      {name === 'proposed' && next && (
        <p className="mt-2 text-[12px] text-text">For {eur(next.capex - chosen.capex)} more, {unitsText(site, next)} would leave {show(site, atWorst(next).v)} {c.long} instead of {show(site, atWorst(chosen).v)}.{' '}
          <button type="button" className={link} onClick={() => setPicked(next.id)}>Look at this design</button></p>
      )}
      {table && (
        <div className="mt-2 overflow-x-auto"><table className="w-full text-[11.5px]">
          <thead><tr className="text-[11px] text-muted"><th scope="col" className="py-1 text-left font-medium">Units added</th><th scope="col" className="py-1 text-right font-medium">Investment (€ m)</th>
            <th scope="col" className="py-1 pl-4 text-right font-medium">{c.label} ({c.unit})</th><th scope="col" className="py-1 pl-4 text-right font-medium">95 % range</th><th scope="col" className="py-1 pl-4 text-left font-medium">{judged ? 'Goal' : 'Outage simulation alone'}</th><th scope="col"><span className="sr-only">Show</span></th></tr></thead>
          <tbody>{all.map(q => { const f = atWorst(q), o = outcome(f, target, 'full'); return (
            <tr key={q.id} aria-current={q.id === current || undefined} className={`border-t border-border/60 ${q.id === current ? 'bg-panel-2 font-semibold' : ''}`}>
              <td className="py-1">{unitsText(site, q)}{q.id === chosen.id && <span className="ml-2 font-normal text-muted">{name}</span>}</td>
              <td className="py-1 text-right font-mono">{one(q.capex)}</td><td className="py-1 pl-4 text-right font-mono">{show(site, f.v)}</td>
              <td className="whitespace-nowrap py-1 pl-4 text-right font-mono text-muted">{show(site, f.lo)} to {show(site, f.hi)}</td>
              <td className="py-1 pl-4">{judged ? OUTCOME[o] : ALONE[o]}</td>
              <td className="py-1 pl-3 text-right">{q.id === current ? <span className="font-normal text-muted">shown</span> : <button type="button" className={link} onClick={() => setPicked(q.id === chosen.id ? null : q.id)} aria-label={`Show ${unitsText(site, q)}, ${eur(q.capex)}`}>Show</button>}</td>
            </tr>) })}</tbody>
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

// ── What causes it ──
function Causes({ site, known, chosen, at }: { site: Site; known: boolean; chosen: Point; at: number }) {
  const c = site.counted, before = noUpgrade(site).figs[at].v, after = chosen.figs[at].v
  const rows = site.causes.map((r, i) => ({ ...r, base: split(site, before, site.causes.map(x => x.base))[i], after: split(site, after, site.causes.map(x => x.after))[i] }))
  const max = Math.max(...rows.map(r => r.base))
  const fig = (v: number) => (v === 0 ? `< ${c.digits ? '0.1' : '1'}` : show(site, v))
  return (
    <Block id="causes" title={c.causes} note={`${c.unit === 'h/yr' ? 'Hours per year' : `In ${c.unit}`}. Each hour counts once, under the outages present when the shortfall began. Outages that were present together have a line of their own.`} source="outage simulation with AC load flow">
      {!known ? <p className="text-[12px] text-muted">Only calculated for the proposed design and the site without upgrades.</p> : (<>
        <table className="w-full text-[11.5px] text-text">
          <thead><tr className="text-[11px] text-muted"><th scope="col" className="text-left font-medium">Outage</th><th scope="col" className="w-[34%]"><span className="sr-only">Bars</span></th><th scope="col" className="text-right font-medium">Before</th><th scope="col" className="pl-3 text-right font-medium">After</th></tr></thead>
          <tbody>{rows.map(s => (
            <tr key={s.label} className="border-t border-border/60 align-middle">
              <th scope="row" className="py-1.5 pr-2 text-left font-normal leading-snug">{s.label}</th>
              <td aria-hidden><span className="block h-[7px] rounded-[1px]" style={{ width: `${100 * s.base / max}%`, background: 'var(--color-chart-4)' }} />
                <span className="mt-[2px] block h-[7px] rounded-[1px]" style={{ width: `${100 * s.after / max}%`, background: 'var(--color-chart-key)' }} /></td>
              <td className="whitespace-nowrap text-right font-mono tabular-nums text-muted">{fig(s.base)}</td><td className="whitespace-nowrap pl-3 text-right font-mono font-semibold tabular-nums">{fig(s.after)}</td>
            </tr>))}
          <tr className="border-t border-border-2"><th scope="row" className="py-1.5 text-left font-semibold">Together</th><td /><td className="text-right font-mono text-muted">{show(site, before)}</td><td className="pl-3 text-right font-mono font-semibold">{show(site, after)}</td></tr>
          </tbody>
        </table>
        <div className="text-[11.5px] text-muted"><p className="font-semibold text-text">Not in these figures, only in the upper end of the range</p>
          <dl className="mt-0.5">{site.open.map(o => <div key={o.label} className="flex gap-2"><dt className="w-[76px] shrink-0">{o.label}</dt><dd className="m-0">{o.text}</dd></div>)}</dl></div></>)}
    </Block>
  )
}

// ── The campus in one outage: the diagram the switches editor shows too ──
function Outage({ site }: { site: Site }) {
  const [id, setId] = useState(site.outages[0].id)
  const [after, setAfter] = useState(true)
  const o = site.outages.find(x => x.id === id) ?? site.outages[0]
  const state = after && o.after ? o.after : o.before
  const list = changes(site.campus, state)
  return (
    <Block id="outage" title="The campus in an outage" note="What the load flow finds when something is out: what has no supply, what is overloaded, and what a switch can bring back." source="AC load flow of the outage states">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12px] text-text">
        <label className="flex items-center gap-2">Outage<select className={select} value={o.id} onChange={e => setId(e.target.value)}>{site.outages.map(x => <option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
        {o.after ? <span role="group" aria-label="Before or after switching over" className="flex overflow-hidden rounded-control border border-border-2 bg-bg">
          {[false, true].map(v => <button key={String(v)} type="button" aria-pressed={after === v} onClick={() => setAfter(v)} className={`px-3 py-1 text-[11.5px] ${after === v ? 'bg-panel-2 font-semibold underline underline-offset-4' : 'text-muted hover:text-text'}`}>{v ? 'After switching over' : 'Before switching over'}</button>)}</span>
          : <span className="text-[11.5px] text-muted">{site.switchNote}</span>}
      </div>
      <CampusOneLine campus={site.campus} state={state} title={`${o.label}${o.after ? (after ? ', after switching over' : ', before switching over') : ''}`} />
      {after && o.note && <p className="text-[12px] text-text">{o.note}</p>}
      <OneLineKey campus={site.campus} state={state} />
      <ul aria-live="polite" className="flex flex-col gap-0.5 text-[11.5px] text-text">{list.map(t => <li key={t}><span aria-hidden className="mr-2 text-muted">·</span>{t}</li>)}</ul>
    </Block>
  )
}

// ── Grid checks ──
const CHECK: Record<Check['state'], { word: string; tone: string; Icon: typeof Tick }> = {
  pass: { word: 'Passes', tone: 'text-success', Icon: Tick }, fail: { word: 'Fails', tone: 'text-danger', Icon: X }, not_checked: { word: 'Not checked', tone: 'text-warn', Icon: Minus },
}
function GridChecks({ site, year, mode, state, version, picked, say, quick }: { site: Site; year: number | null; mode: Mode; state: RunState; version: Version; picked: boolean; say: (s: string) => void; quick: boolean }) {
  const rows = [...site.checks(state)].sort((a, b) => ['fail', 'not_checked', 'pass'].indexOf(a.state) - ['fail', 'not_checked', 'pass'].indexOf(b.state))
  const n = (s: Check['state']) => rows.filter(r => r.state === s).length
  const [open, setOpen] = useState(true)
  if (quick) return <Block id="grid" title="Grid checks"><p className="text-[12px] text-muted">A quick estimate leaves the grid checks out. The full run makes them on the final design.</p></Block>
  if (picked) return <Block id="grid" title="Grid checks"><p className="text-[12px] text-muted">The grid checks ran on the proposed design only, not on the one you picked.</p></Block>
  return (
    <Block id="grid" title={`Grid checks on the final design${year ? ` · ${year}` : ''}`}
      note={[`${n('pass')} of ${rows.length} pass`, n('fail') ? `${n('fail')} fails` : '', n('not_checked') ? `${n('not_checked')} not checked` : ''].filter(Boolean).join(' · ')}>
      <div className="grid gap-x-8 gap-y-3 lg:grid-cols-[3fr_2fr]">
        <div>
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
        {site.notApplicable && <p className="border-t border-border/60 pt-1.5 text-[11.5px] text-muted">Does not apply: {site.notApplicable.names.toLowerCase()}, because {site.notApplicable.why}.</p>}
        </div>
        <div>
          <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)} className="text-[12px] font-semibold text-text">{open ? '▾' : '▸'} Control strategy used in the checks</button>
          {open && <dl className="mt-1 flex flex-col gap-2 text-[11.5px]">{site.control.map(c => <div key={c.unit}><dt className="font-semibold text-text">{c.unit}</dt><dd className="m-0 leading-snug text-muted">{c.does}</dd></div>)}</dl>}
          <p className="mt-2 text-[11.5px] text-muted">Screening only: confirm it in a detailed grid study.</p>
        </div>
      </div>
      <p className="pt-1 text-[10.5px] text-muted">From: campus study · AC load flow, short-circuit calculation{version === 'full' ? ', frequency simulation' : ' and frequency simulation'} · design version of 2026-12-22 14:05</p>
    </Block>
  )
}

// ── Progress of a run ──
function Progress({ site, state, version, setState, go }: ResultProps) {
  const steps = STEPS[version]
  const at = version === 'full' ? 2 : 1
  const full = version === 'full'
  const period = site.periods.length > 1 ? `period 1 of ${site.periods.length} · ` : ''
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
                <span className="mt-1 block text-[11px] text-muted">{period}{s.count}</span></>}
            </div>
            <span className="flex flex-col items-end gap-1"><Pill tone={tone(i)}>{word(i)}</Pill>
              <span className="text-[11px] text-muted">{i < at ? s.took : state === 'running' ? s.left : ''}</span></span>
          </li>))}
      </ol>
    </section>
  )
}
