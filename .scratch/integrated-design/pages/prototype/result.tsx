// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. Screen B, the result page, "the answer first" (owner decision RESULT-PAGE-1):
// answer, periods, before and after, what to add, curve, causes, the campus in an outage, grid checks.
// One set of blocks for every site type: they read the facts of a Site and never ask which type it is.
import { Fragment, useState, type ReactNode } from 'react'
import { CartesianGrid, ErrorBar, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, XAxis, YAxis } from 'recharts'
import { Check as Tick, Minus, X } from 'lucide-react'
import { AssumedChip } from '@app/components/AssumedChip'
import ResultState, { StatePill } from '@app/components/ResultState'
import { ChartFrame, ChartSourceProvider, CHART_TICK } from '@app/components/charts/chartTheme'
import { money } from '@app/utils/money'
import {
  MARK, MEANINGS, NOT_COVERED, NOT_COVERED_TITLE, OUTCOME, STATES, STEPS, amount, assumedBy, baseFigs, bought, boughtBy, causeWeights, contained, covered, figText, frontOf, goalRows, goalSentence, have, hoursOnly, leftOpen, limitWord, loss, notModelled, plain, rangeText, runOf, show, sizedFor, split, tell, unitCount, unitsText, worstPeriod,
  type Check, type Fig, type Goal, type Meaning, type Outcome, type Point, type Run, type RunState, type Site, type TableRow, type Target, type Version,
} from './data'
import { CampusOneLine, OneLineKey, changes } from './oneline'

export type Mode = 'guided' | 'expert'
/** One decimal from € 1 m up; below that the app's own notation. */
export const eur = (m: number) => (m >= 1 ? `€ ${m.toFixed(1)} m` : money(m * 1e6, 'EUR'))
const card = 'rounded-card border border-border bg-bg-2'
export const btn = 'rounded-control border border-border-2 bg-bg px-2.5 py-1 text-[11px] font-semibold text-text hover:border-border-3 disabled:border-border disabled:text-muted'
export const primary = 'rounded-control border border-transparent bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:border-border-2 disabled:bg-panel-2! disabled:text-muted!'
export const link = 'text-[11px] text-link underline underline-offset-2'
const small = 'block whitespace-normal font-sans text-[10.5px] font-normal text-muted'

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

export const simSource = (run: Run) => run.state === 'quick'
  ? `outage simulation · 500 draws · ${run.site.time.source} · no load flow of the outage states`
  : run.judged ? `outage simulation with AC load flow · 20,000 draws · ${run.site.time.source}`
    : `outage simulation · ${run.site.time.source} · no load flow of the outage states`
const OUTCOME_TONE: Record<Outcome, string> = { reached: 'text-success', not_reached: 'text-danger', not_decided: 'text-text' }
const PILL_TONE: Record<Outcome, keyof typeof TONE> = { reached: 'good', not_reached: 'bad', not_decided: 'plain' }
const select = 'rounded-control border border-border-2 bg-bg px-2 py-1 text-[12px] text-text'
const yearOf = (run: Run, i: number) => (run.staged ? ` · ${run.site.periods[i].year}` : '')
const NO_PRICE = 'no price yet'
export const lower = (t: string) => t[0].toLowerCase() + t.slice(1), capital = (t: string) => t[0].toUpperCase() + t.slice(1)
const article = (p: Point) => p.unpriced.map(u => `a ${u.one}`).join(' and ')
/** "€ 5.8 m of upgrades and a second transformer" */
const upgradesText = (p: Point) => [p.capex > 0 || !p.unpriced.length ? `${eur(p.capex)} of upgrades` : '', article(p)].filter(Boolean).join(' and ')

export interface ResultProps {
  site: Site; mode: Mode; version: Version; state: RunState; goal: Goal; goalChanged?: boolean
  go: (to: 'goal' | 'run' | 'missing') => void; setState: (s: RunState) => void; say: (s: string) => void
}
const opens = (say: (s: string) => void, place: string) => () => say(`Opens ${place}, with a Back link to this page.`)

/** The one line on the Summary tab: no figures, only the two marks. */
export function SummaryLine({ site, version, state, open }: { site: Site; version: Version; state: RunState; open: () => void }) {
  if (!covered(site, version) || ['empty', 'no_goal', 'running'].includes(state)) return null
  const run = runOf(site, version, state)
  const words = state === 'quick' ? 'quick estimate only' : `reliability goal ${OUTCOME[run.result]}, ${state === 'validated' && run.result === 'reached' ? MARK.yes.toLowerCase() : MARK.no.toLowerCase()}${state === 'stale' ? ', out of date' : ''}`
  return <button type="button" className={`${link} self-start text-[12px]`} onClick={open}>Integrated design: {words} ›</button>
}

export function ResultPage(props: ResultProps) {
  const { site, state, version, goal, go } = props
  const run = runOf(site, version, state)
  const goalLine = (
    <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-text" data-block="goal">
      <span><span className="font-semibold">Goal: </span>{goalSentence(site, goal, version, run.limits)}</span>
      <button type="button" className={link} onClick={() => go('goal')}>Change the goal ›</button>
    </p>
  )
  if (!covered(site, version)) return <Page><p data-block="not-covered" className={`${card} px-4 py-3 text-[13px] text-text`}>{NOT_COVERED}</p></Page>
  if (state === 'no_goal') return (
    <Page><div data-block="no-goal" className={`${card} flex flex-wrap items-baseline gap-3 px-4 py-3 text-[13px] text-text`}>No reliability goal set.
      <button type="button" className={`${link} text-[12px]`} onClick={() => go('goal')}>Set the goal ›</button></div></Page>
  )
  if (state === 'empty') return (
    <Page>{goalLine}
      <ResultState state="not_run" reason="The integrated design has not run for this project. It works out how reliable the site is without upgrades, finds the cheapest upgrades that reach the goal, and checks the grid with them."
        action={{ label: 'Go to Readiness and run ›', onClick: () => go('run') }} />
    </Page>
  )
  if (state === 'running') return <Page>{goalLine}<Progress {...props} /><Known {...props} run={run} /></Page>
  const old = state === 'running_old' || state === 'stopped' || state === 'failed'
  return (
    <Page>{goalLine}
      {old && <><Progress {...props} /><p className="text-[12px] text-text" data-block="earlier"><span className="font-semibold">The figures below are from the run of 2026-12-21 16:40.</span></p></>}
      <Result {...props} run={run} />
    </Page>
  )
}

const Page = ({ children }: { children: ReactNode }) => <div className="mx-auto flex max-w-[1180px] flex-col gap-3 px-4 pb-24 pt-3">{children}</div>

/** The first run is going on: only the finished step has figures. */
function Known({ run, mode, goal }: ResultProps & { run: Run }) {
  const [at, setAt] = useState(run.period)
  const [meaning, setMeaning] = useState<Meaning>('dimensioned')
  return <><h3 className="text-h3 font-semibold text-text">What is known so far</h3>
    {run.staged && <PeriodPick {...{ run, at, setAt }} />}
    <Compare {...{ run, mode, view: null, at, goal, meaning, setMeaning }} picked={false} /></>
}

function Result(props: ResultProps & { run: Run }) {
  const { run, state, mode, goal, say, version } = props
  const { shown, name } = run, stale = state === 'stale', full = version === 'full' && state !== 'quick'
  const [picked, setPicked] = useState<string | null>(null)
  const [at, setAt] = useState(run.period)
  const [meaning, setMeaning] = useState<Meaning>('dimensioned')
  const view = run.points.find(p => p.id === picked) ?? shown
  const other = view !== shown
  const compare = <Compare {...{ run, mode, view, at, goal, meaning, setMeaning }} picked={other} />
  const curve = <Curve {...{ run, mode, picked, setPicked, say }} />
  const upgrades = <Upgrades {...{ run, mode, view, say }} picked={other} />
  const causes = full ? <Causes run={run} known={!other} at={at} /> : null
  return (
    <ChartSourceProvider value={{ line: null as unknown as string, stale }}>
      {stale && (
        <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-card border border-border-2 bg-panel px-4 py-2 text-[12px] text-text">
          <StatePill state="stale" /><span>{props.goalChanged ? 'The goal changed after this run. These figures are for the earlier goal.' : run.site.staleText}</span>
          <button type="button" className={btn} onClick={() => props.go('run')}>Go to Readiness and run ›</button>
        </div>
      )}
      <div className={`flex flex-col gap-3 ${stale ? 'is-stale' : ''}`}>
        <Verdict {...props} />
        {other && (
          <div className="flex flex-wrap items-center gap-3 rounded-card border border-border-2 bg-panel px-4 py-2 text-[12px] text-text">
            <span role="status">You are looking at {unitsText(run.site, view)} for {eur(view.capex)}, not at the {name} design.</span>
            <button type="button" className={btn} onClick={() => setPicked(null)}>Back to the {name} design</button>
          </div>
        )}
        {run.staged && <Periods {...{ run, view, at, setAt }} />}
        {mode === 'expert' ? <>
          {compare}
          <div className="grid items-start gap-3 lg:grid-cols-[3fr_2fr]">{curve}<div className="flex min-w-0 flex-col gap-3">{upgrades}{causes}</div></div>
        </> : <>
          <div className="grid items-start gap-3 lg:grid-cols-[3fr_2fr]">{compare}<div className="flex min-w-0 flex-col gap-3">{upgrades}{causes}</div></div>
          {curve}
        </>}
        {full && <Outage run={run} at={at} />}
        <GridChecks {...{ run, mode, say, at }} picked={other} />
      </div>
    </ChartSourceProvider>
  )
}

// ── The answer first ──
export const ALL_RAN = 'The outage simulation with load flow, the grid checks and the control strategy all ran on this design, and all of them pass.'
const LOAD_FLOW = 'No load flow was run for the outages. Overloads and voltage problems inside the site’s network are not counted, so the real shortfall can be higher.'
/** A sentence, and the place where it can be put right: a link on the page, its name in the report. */
export interface Line { text: string; fix?: string; place?: string; to?: 'run' }
/** Every sentence of the answer. The page and the report print these and write none of their own. */
export function answerOf(run: Run) {
  const { state, version } = run
  const { site, shown, base, result, target: t, period, limits } = run
  const c = t.counted, quick = state === 'quick', limit = limits[t.id], many = site.targets.length > 1
  const missed = result === 'not_reached', none = shown === base, checked = site.checks(state, period)
  const now = shown.figs[t.id][period], was = base.figs[t.id][period]
  const year = run.staged ? ` in ${site.periods[period].year}, the period furthest from the goal` : ''
  const fails = site.periods.some((_, i) => site.checks(state, i).some(k => k.state === 'fail')), failText = fails ? ', but one grid check fails' : ''
  const note = state === 'validated' ? site.exampleNote : STATES.find(x => x.id === state)?.complete && site.complete ? site.completeNote : undefined
  const validated = state === 'validated' && result === 'reached', blind = site.noFailure
  const rule = run.ruleBreaker, onlyRule = missed && !!rule
  const head = quick ? (none ? 'The site would reach the goal without upgrades' : `About ${upgradesText(shown)} would reach the goal`)
    : result === 'reached' ? (none ? `The site reaches the reliability goal without upgrades${failText}` : `${upgradesText(shown)} reach the goal${failText}`)
      : result === 'not_decided' ? `The simulation cannot decide yet whether ${none ? 'the site reaches the goal without upgrades' : `${upgradesText(shown)} reach the goal`}${failText}`
        : onlyRule ? 'No set of units within the project’s rules reaches the goal'
          : many ? 'No set of the offered units reaches every goal' : `No set of the offered units reaches ${plain(limit)} ${c.long}`
  const includes = (q: Target) => site.targets.find(w => w.id === q.within && contained(limits[w.id], limits[q.id]))
  const goes = c.better === 'lower' ? 'falls' : 'rises'
  const text = (f: Fig) => `${figText(c, f)} ${c.long}`
  const sub = none ? `${c.label}: ${text(now)}${year}, range ${rangeText(c, now)}. The goal is ${limitWord(c)} ${plain(limit)}.`
    : missed ? `The closest design leaves ${text(now)}${year}, for ${eur(shown.capex)}: ${unitsText(site, shown)}. As first dimensioned it is ${figText(c, was)}.`
      : `${c.label} ${goes} from ${figText(c, was)}, as first dimensioned, to ${text(now)}${year}, range ${rangeText(c, now)}. The goal is ${limitWord(c)} ${plain(limit)}.`
  const why: Line[] = quick || result !== 'not_decided' ? [] : [
    ...(state === 'undecided' && site.unjudged ? [{ text: `Hours with the grid out add ${site.unjudged} h/yr to the upper end of the range: the project has no island data, so nobody could judge them.`, fix: 'Enter the island data', place: 'Island data' }] : []),
    ...(blind ? [{ text: `${capital(blind.units)} ${blind.one ? 'has' : 'have'} no failure data. The goal counts as reached only when every unit has them.`, fix: 'Assets & sizing' }] : []),
    ...(!run.free && !(state === 'undecided' && site.unjudged) ? [{ text: 'The goal counts as reached when the whole likely range is within it.' }] : []),
  ]
  // The one added effect that can decide the answer by itself, and that no further unit lowers.
  const gear = quick || c.better === 'higher' ? undefined : site.sized.find(x => x.switchgear), gearHours = gear ? amount(t, gear, boughtBy(shown, period)) as number : 0
  const decides = gearHours > 0 && now.hi > limit && now.hi - gearHours <= limit
  const dim = site.dimensioning, notMade = site.periods.flatMap((p, i) => site.checks(state, i).filter(k => k.state === 'not_checked').map(k => ({ ...k, year: p.year }))).reduce<(Check & { years: number[] })[]>((all, k) => { const x = all.find(q => q.name === k.name); if (x) x.years.push(k.year); else all.push({ ...k, years: [k.year] }); return all }, []), unjudged = site.open.filter(o => o.text !== 'none'), higher = c.better === 'lower' ? 'shortfall can be higher' : 'delivery can be lower'
  const missing: Line[] = quick
    ? [{ text: 'This is a quick estimate. Only a full run can end as “' + MARK.word + '”.', fix: 'Go to Readiness and run', to: 'run' }]
    : [
      ...(version === 'first' ? [{ text: LOAD_FLOW }] : []),
      ...(fails ? [{ text: 'One grid check fails: the fault level at the main switchgear.' }] : []),
      ...(result !== 'reached' ? [{ text: missed ? 'The goal is not reached.' : 'It is not decided whether the goal is reached.' }] : []),
      ...notMade.map(k => ({ text: `One grid check was not made${run.staged ? ` for ${k.years.join(', ')}` : ''}: ${lower(k.name)}. ${k.why}`, fix: k.fix })),
      ...(site.time.gap ? [{ text: site.time.gap }] : []),
      ...(version === 'full' && unjudged.length ? [{ text: `Some outage states were left out: ${unjudged.map(o => `${lower(o.label)}, ${o.text}`).join('; ')}.` }] : []),
      ...(site.noFailure ? [{ text: `No failure data for ${blind?.units}. The run takes ${blind?.one ? 'it' : 'them'} as never failing, so the real ${higher}.`, fix: 'Assets & sizing' }] : []),
      ...shown.unpriced.map(u => ({ text: `The ${u.one} has ${NO_PRICE}, so it is not shown that this design is the cheapest.` })),
    ]
  const marks = [quick ? 'Quick estimate' : `Reliability goal ${OUTCOME[result]}`, ...(fails ? ['1 grid check fails'] : []), validated ? MARK.yes : run.judged ? MARK.no : `${MARK.no}: no load flow of the outage states`]
  const switchgear = gear && !missed ? `Of the ${tell(now.hi, limit, c.digits)} ${c.unit} at the upper end, ${gearHours.toFixed(1)} come from switchgear faults. Their failure rate is assumed, with repair around the clock.${decides ? ' They alone decide the answer: more units do not reduce them, a switchboard in two sections would.' : ''}` : ''
  const notCovered = notModelled({ cause: site.causes.some(x => x.common && (run.judged || x.fixed)), mustStay: site.mustStay, season: run.judged && !!site.maintenance && !!site.time.gap })
  const noPrice = shown.unpriced.map(u => `The ${u.one} has ${NO_PRICE}, so ${eur(shown.capex)} is not the whole sum.`)
  const firstCost = dim.capex > 0 ? `First dimensioning costs ${eur(dim.capex)} on top: it is needed even when nothing fails. Together ${eur(dim.capex + shown.capex)}.` : ''
  const ruleLine = rule ? `Without the project’s rule “${site.rule?.words}”, ${blind ? 'a cheaper set has its whole range within the goal: ' : ''}${eur(rule.capex)}${rule.unpriced.length ? ` plus the ${rule.unpriced[0].one}` : ''}${blind ? ', ' : ' would reach the goal: '}${unitsText(site, rule)}.` : ''
  const unsettled = run.open.length > 0 && !missed ? `Not settled: ${run.open.slice(0, 2).map(p => `${unitsText(site, p)} for ${eur(p.capex)}`).join(' and ')} ${run.open.length > 1 ? 'are' : 'is'} cheaper, and the range still crosses the goal.` : ''
  const closest = many && missed ? `The closest design is ${unitsText(site, shown)}, for ${eur(shown.capex)}.` : ''
  const restsOn = site.restsOn && !missed && !none && !have(shown)[site.restsOn.unless] ? site.restsOn.text : '', leftOver = missed && !onlyRule ? site.leftOver : ''
  return { closest, restsOn, leftOver, quick, many, missed, none, onlyRule, fails, year, note, validated, marks, head, sub, why, switchgear, decides, noPrice, firstCost, ruleLine, unsettled, missing, notCovered, includes }
}

function Verdict({ run, state, version, goal, go, say }: ResultProps & { run: Run }) {
  const { site, shown, base, result, period, limits } = run
  const { closest, restsOn, leftOver, quick, many, missed, fails, year, note, validated, marks, head, sub, why, switchgear, decides, noPrice, firstCost, ruleLine, unsettled, missing, notCovered, includes } = answerOf(run)
  const Fix = ({ m }: { m: Line }) => m.fix ? <button type="button" className={link} onClick={m.to ? () => go('run') : opens(say, m.place ?? m.fix)}>{m.fix} ›</button> : null
  return (
    <section aria-label="Result" data-block="verdict" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      {note && <p data-example className="mb-3 rounded-control border border-dashed border-border-3 px-3 py-2 text-[12px] text-text"><span className="font-semibold">Example. </span>{note}</p>}
      <div className="flex flex-wrap items-center gap-2" data-marks>
        {marks.map((m, i) => <Pill key={m} tone={i === marks.length - 1 ? (validated ? 'good' : 'warn') : i > 0 && fails ? 'bad' : quick ? 'info' : PILL_TONE[result]}>{m}</Pill>)}
      </div>
      <h2 className="mt-2 text-[20px] font-semibold leading-tight text-text">{head}</h2>
      {many ? (
        <div className="relative overflow-x-auto"><table className="mt-2 text-[13px] text-text" data-goals><thead><tr className="text-[11px] text-muted"><th scope="col" className="text-left font-medium">Goal{year && <span className="font-normal"> · {site.periods[period].year}</span>}</th>
          <th scope="col" className="pl-5 text-right font-medium">Before</th><th scope="col" className="pl-5 text-right font-medium">{missed ? 'Closest design' : 'With upgrades'}</th><th scope="col" className="pl-5 text-left font-medium">Limit</th><th scope="col" className="pl-5 text-left font-medium">Result{run.staged && ', every period'}</th></tr></thead>
          <tbody>{site.targets.map(q => { const o = run.outcomeOf(shown, q); return (
            <tr key={q.id}><th scope="row" className="py-0.5 text-left font-semibold">{q.name}{includes(q) && <span className="block max-w-[340px] text-[11px] font-normal text-muted">asks for nothing more: these hours are part of “{includes(q)?.name}”</span>}</th><td className="pl-5 text-right font-mono">{figText(q.counted, base.figs[q.id][period])}</td>
              <td className="pl-5 text-right font-mono font-semibold">{figText(q.counted, shown.figs[q.id][period])}</td><td className="whitespace-nowrap pl-5">{limitWord(q.counted)} {plain(limits[q.id])} {q.counted.unit}</td>
              <td className={`pl-5 font-semibold ${OUTCOME_TONE[o]}`}>{OUTCOME[o]}</td></tr>) })}</tbody></table></div>
      ) : <p className="mt-1 text-[13px] text-text">{sub}</p>}
      {closest && <p className="mt-1 text-[13px] text-text">{closest}</p>}
      {why.map((x, i) => <p key={i} className="mt-1 text-[12px] text-text">{x.text} <Fix m={x} /></p>)}
      {switchgear && <p className={`mt-1 text-[12px] ${decides ? 'text-text' : 'text-muted'}`} data-switchgear>{switchgear}</p>}
      {noPrice.map(x => <p key={x} className="mt-1 text-[12px] text-text">{x} <button type="button" className={link} onClick={() => go('missing')}>Enter the price ›</button></p>)}
      {firstCost && <p className="mt-1 text-[12px] text-text">{firstCost}</p>}
      {ruleLine && <p className="mt-1 text-[12px] text-muted" data-rule>{ruleLine} <button type="button" className={link} onClick={opens(say, site.rule?.where ?? '')}>{site.rule?.where} ›</button></p>}
      {unsettled && <p className="mt-1 text-[12px] text-muted">{unsettled}</p>}
      {restsOn && <p className="mt-1 text-[12px] text-muted">{restsOn} <button type="button" className={link} onClick={() => go('missing')}>Change the length ›</button></p>}
      {leftOver && <p className="mt-1 text-[12px] text-muted">{leftOver}</p>}
      {missed && (
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className={btn} onClick={() => go('goal')}>Change the goal ›</button>
          <button type="button" className={btn} onClick={opens(say, 'Assets & sizing')}>Offer more units ›</button>
        </div>
      )}
      <div className="mt-3 grid items-start gap-x-8 gap-y-3 border-t border-border pt-2.5 lg:grid-cols-2" data-basis>
        <div className="flex min-w-0 flex-col gap-3">
          {validated
            ? <div><h3 className={basisHead}>{MARK.yes}</h3><p className={basisText}>{ALL_RAN}</p></div>
            : <div><h3 className={basisHead}>Missing for “{MARK.word}”</h3>
              <Dots rows={missing.map(m => <>{m.text} <Fix m={m} /></>)} /></div>}
          <Assumed site={site} goal={goal} look={() => go('missing')} />
        </div>
        <div className="flex min-w-0 flex-col gap-3">
          {quick ? <p className={basisText.replace('mt-1 ', '')}>Effects of known size, such as a breaker that fails to open, are not added in a quick estimate.</p> : <Added run={run} />}
          <div data-not-covered><h3 className={basisHead}>{NOT_COVERED_TITLE}</h3><Dots rows={notCovered} /></div>
        </div>
      </div>
    </section>
  )
}

// ── What stands under the second mark (VALIDATED-1): what is missing, what is assumed, what was added to the range, what no run covers ──
const basisHead = 'text-[12px] font-semibold text-text', basisText = 'mt-1 text-[12px] leading-snug text-muted'
const Dots = ({ rows }: { rows: ReactNode[] }) => (
  <ul className="mt-1 flex flex-col gap-1 text-[12px] leading-snug text-muted">{rows.map((x, i) => <li key={i} className="flex gap-2"><span aria-hidden>·</span><span className="min-w-0">{x}</span></li>)}</ul>
)

function Assumed({ site, goal, look }: { site: Site; goal: Goal; look: () => void }) {
  const [all, setAll] = useState(false)
  const kinds = assumedBy(site, goal), more = kinds.some(k => k.labels.length > 5)
  if (!kinds.length) return <p className={basisText} data-assumed>No input is assumed.</p>
  return (
    <div data-assumed>
      <h3 className="text-[12px]"><AssumedChip bare source="named below" /></h3>
      <dl className="mt-1 flex flex-col gap-1 text-[12px] leading-snug text-muted">{kinds.map(({ kind, labels }) => (
        <div key={kind}><dt className="inline text-text">{kind}: </dt><dd className="m-0 inline">{(all ? labels : labels.slice(0, 5)).join(' · ')}{!all && labels.length > 5 && ` · and ${labels.length - 5} more`}</dd></div>))}</dl>
      <p className="mt-1 flex gap-3">{more && <button type="button" aria-expanded={all} className={link} onClick={() => setAll(o => !o)}>{all ? 'Show fewer' : 'Show all'}</button>}<button type="button" className={link} onClick={look}>Look at them ›</button></p>
    </div>
  )
}

/** What is in the worse end of the range beside the draws, one by one: per kind of figure, since hours and a share cannot be added. */
export function addedOf(run: Run) {
  const { site, period, shown, target } = run, firsts = [target, ...site.targets.filter(t => t.counted.better !== target.counted.better).slice(0, 1)]
  const share = site.targets.find(t => t.counted.better === 'higher'), only = share ? hoursOnly(site, share) : []
  const parts = firsts.flatMap(q => {
    const c = q.counted, hours = c.better === 'lower', unit = hours ? c.unit : '%', same = site.targets.filter(t => t.counted.better === c.better)
    const open = run.judged ? leftOpen(site, q, period) : 0
    const rows: [string, number][] = [...sizedFor(site, q).map((x): [string, number] => [`${x.label} · ${x.source}`, amount(q, x, boughtBy(shown, period)) as number]),
      ...(open ? [['Outage states not judged or not checked', open] as [string, number]] : []),
      ...(run.state === 'undecided' && site.unjudged ? [['Hours with the grid out, no island data', site.unjudged] as [string, number]] : [])]
    if (!rows.length) return []
    // Three digits at most, and the same rounding on every line: the column adds up as it is printed.
    const milli = (x: number) => Math.round(x * 1000), all = rows.reduce((n, [, x]) => n + milli(x), 0), end = (t: Target) => { const f = shown.figs[t.id][period]; return milli(hours ? f.hi : f.lo) }
    const digits = Math.max(c.digits + 1, ...rows.map(([, x]) => String(milli(x) / 1000).split('.')[1]?.length ?? 0), ...same.map(t => String(end(t) / 1000).split('.')[1]?.length ?? 0))
    const put = (m: number) => `${(m / 1000).toFixed(digits)} ${unit}`, of = (t: Target) => `${site.targets.length > 1 ? `, ${lower(t.name)}` : ''}${yearOf(run, period)}`, word = hours ? 'Upper' : 'Lower'
    const seen = same.filter(t => !shown.figs[t.id][period].none)
    return [{ id: q.id, title: hours ? 'Added to the upper end of the range' : 'Taken off the lower end of the range', first: seen.map(t => [`${word} end of the simulation${of(t)}`, put(end(t) + (hours ? -all : all))]),
      rows: rows.map(([label, x]) => [label, `${hours ? '+' : '−'} ${put(milli(x))}`]), last: seen.map(t => [`${word} end with these effects${of(t)}`, put(end(t))]) }]
  })
  return { parts, hoursOnly: only.length ? `${site.targets.length > 1 && share ? `${share.counted.label}: size known for hours only: ` : 'Size known for hours only: '}${only.map(x => lower(x.label)).join('; ')}.` : '' }
}
function Added({ run }: { run: Run }) {
  const { parts, hoursOnly: only } = addedOf(run), line = 'flex justify-between gap-4', figure = 'whitespace-nowrap font-mono tabular-nums'
  return (
    <div data-added className="flex flex-col gap-3">
      {parts.map(p => (
        <div key={p.id}><h3 className={basisHead}>{p.title}</h3>
          <ul className="mt-1 flex flex-col gap-1 text-[12px] leading-snug text-muted">
            {[...p.first, ...p.rows].map(([label, x]) => <li key={label} className={line}><span className="min-w-0">{label}</span><span className={figure}>{x}</span></li>)}
            {p.last.map(([label, x]) => <li key={label} className={`${line} border-t border-border/60 pt-1 text-text`}><span className="min-w-0">{label}</span><span className={`${figure} font-semibold`}>{x}</span></li>)}
            {p.last.length === 0 && <li>No loss was seen, so there is no range yet.</li>}
          </ul></div>))}
      {only && <p className="text-[12px] leading-snug text-muted">{only}</p>}
    </div>
  )
}

// ── Staged projects: every period has to hold the goal, so they stand side by side and are never averaged ──
function PeriodPick({ run, at, setAt }: { run: Run; at: number; setAt: (i: number) => void }) {
  return (
    <div role="group" aria-label="Period shown below" className="flex flex-wrap items-center gap-2 text-[12px] text-text">Period shown below
      <span className="flex overflow-hidden rounded-control border border-border-2 bg-bg">{run.site.periods.map((p, i) => (
        <button key={p.year} type="button" aria-pressed={i === at} onClick={() => setAt(i)} className={`px-3 py-1 font-mono text-[12px] ${i === at ? 'bg-panel-2 font-semibold text-text underline underline-offset-4' : 'text-muted hover:text-text'}`}>{p.year}</button>))}</span>
    </div>
  )
}
/** "6 of 7 pass" never stands alone when a check fails or was not made. */
const checkCount = (rows: Check[]) => {
  const n = (s: Check['state']) => rows.filter(q => q.state === s).length
  return [`${n('pass')} of ${rows.length} pass`, n('fail') ? `${n('fail')} ${n('fail') === 1 ? 'fails' : 'fail'}` : '', n('not_checked') ? `${n('not_checked')} not checked` : ''].filter(Boolean)
}
function Periods({ run, view, at, setAt }: { run: Run; view: Point; at: number; setAt: (i: number) => void }) {
  const { site, base, limits } = run, one = site.targets.length === 1
  const buys = bought(run, view), h = 'py-1 pl-4 font-medium'
  return (
    <Block id="periods" title="Period by period" note="Every goal has to hold in every period. There is no average over the years. “Before” is the site as first dimensioned.">
      <div className="relative overflow-x-auto"><table className="w-full text-[12px] text-text">
        <thead><tr className="border-b border-border text-[11px] text-muted">
          <th scope="col" className="py-1 text-left font-medium">From</th><th scope="col" className={`${h} text-left`}>Site in that period</th><th scope="col" className={`${h} text-left`}>Bought</th>
          {site.targets.map(t => <Fragment key={t.id}><th scope="col" className={`${h} text-right`}>{one ? '' : `${t.name}: `}{one ? 'Before' : 'before'} ({t.counted.unit})</th>
            <th scope="col" className={`${h} text-right font-semibold text-text`}>{one ? 'After' : 'after'} · {limitWord(t.counted)} {plain(limits[t.id])}</th></Fragment>)}
          <th scope="col" className={`${h} text-left`}>Grid checks</th>
        </tr></thead>
        <tbody>{site.periods.map((p, i) => { const b = buys.filter(x => x.stage === i); return (
          <tr key={p.year} className={`border-b border-border/60 align-baseline last:border-0 ${i === at ? 'bg-panel-2' : ''}`}>
            <th scope="row" className="py-1.5 pl-1 text-left font-mono font-semibold">{p.year}<span className="block font-sans text-[10.5px] font-normal text-muted">stands for {p.weight} years</span></th>
            <td className="py-1.5 pl-4 text-[11.5px]">{p.note}{i === run.period && <span className="block text-[10.5px] text-muted">furthest from the goal{one ? '' : `, ${lower(run.target.name)}`}</span>}</td>
            <td className="py-1.5 pl-4 text-[11.5px]">{b.length ? b.map(unitCount).join(' + ') : <span className="text-muted">nothing</span>}</td>
            {site.targets.map(t => { const o = run.outcomeOf(view, t, i); return <Fragment key={t.id}>
              <td className="py-1.5 pl-4 text-right font-mono tabular-nums">{figText(t.counted, base.figs[t.id][i])}</td>
              <td className="py-1.5 pl-4 text-right"><span className="font-mono font-semibold tabular-nums">{figText(t.counted, view.figs[t.id][i])}</span><span className={`block text-[11px] font-semibold ${OUTCOME_TONE[o]}`}>{OUTCOME[o]}</span></td></Fragment> })}
            <td className="py-1.5 pl-4 text-[11.5px]">{run.state === 'quick' ? <span className="text-muted">not made in an estimate</span> : view !== run.shown ? <span className="text-muted">only for the {run.name} design</span>
              : checkCount(site.checks(run.state, i)).map((x, k) => <span key={x} className={k ? `block text-[11px] ${x.includes('fail') ? 'font-semibold text-danger' : 'text-muted'}` : 'block'}>{x}</span>)}</td>
          </tr>) })}</tbody>
      </table></div>
      <PeriodPick {...{ run, at, setAt }} />
    </Block>
  )
}

// ── Before and after ──
function Compare({ run, mode, view, at, goal, meaning, setMeaning, picked }: {
  run: Run; mode: Mode; view: Point | null; at: number; goal: Goal; meaning: Meaning; setMeaning: (m: Meaning) => void; picked: boolean
}) {
  const { site, limits, staged } = run, expert = mode === 'expert', first = site.targets[0]
  const chosen = site.baselines[meaning], why = 'why' in chosen ? chosen.why : null
  const pending = 'not finished yet', judged = run.judged
  const goalOf = (id: string) => (r => (r ? `${r.word ?? 'at most'} ${Number(r.value).toLocaleString('en')} ${r.unit}` : ''))(goalRows(goal).find(r => r.id === id && r.on && r.value))
  const num = 'py-1.5 pl-2 text-right font-mono tabular-nums sm:pl-4'
  const cols = expert ? 5 : 4
  const before = Object.fromEntries(site.targets.map(t => [t.id, baseFigs(run, meaning, t)?.[at]])), after = Object.fromEntries(site.targets.map(t => [t.id, view?.figs[t.id][at]]))
  const lossOf = (f?: Fig) => f && loss(first.counted, f.v)
  const Line = ({ r }: { r: TableRow }) => {
    const t = site.targets.find(x => x.id === r.target), o = t && view ? run.outcomeOf(view, t, at) : null
    const cell = (f: Record<string, Fig | undefined>, main: boolean) => {
      const x = lossOf(f[first.id]), g = t && f[t.id]
      if (x === undefined) return null
      return <><span className={t ? (main ? 'whitespace-nowrap text-[15px] font-semibold sm:text-[20px]' : 'whitespace-nowrap text-[13px] sm:text-[15px]') : r.sub ? 'text-[11.5px]' : main ? 'font-semibold' : ''}>{t && g ? `${figText(t.counted, g)} ${t.counted.better === 'higher' ? '%' : t.counted.unit}` : r.cell?.(x, judged, at).split(' · ').map((w, i) => <span key={w}>{i > 0 && ' · '}<span className="whitespace-nowrap">{w}</span></span>)}</span>
        {expert && t && g && <span className="block font-mono text-[10.5px] font-normal text-muted">{rangeText(t.counted, g)}</span>}</>
    }
    return (
      <tr className="border-b border-border/60 align-baseline last:border-0">
        <th scope="row" className={`py-1.5 text-left font-normal ${r.sub ? 'pl-4 text-[11.5px] text-muted' : ''}`}>{r.sub ? <span className="sr-only">of these, </span> : null}{!judged && r.firstLabel ? r.firstLabel : r.label}
          {t?.of && <span className={small}>of {t.of.amount[at].toLocaleString('en')} {t.of.unit}/yr, {t.of.text}</span>}</th>
        {r.firstWhy && !judged ? <td colSpan={2} className="py-1.5 pl-4 text-right text-[11.5px] text-muted">{r.firstWhy}</td> : <>
          <td className={num}>{cell(before, false) ?? <span className="font-sans text-[11.5px] text-muted">not calculated</span>}</td>
          <td className={num}>{cell(after, true) ?? <span className="font-sans text-[11.5px] text-muted">{pending}</span>}</td></>}
        <td className="whitespace-nowrap py-1.5 pl-2 text-[11.5px] sm:pl-4">{r.sub ? '' : t ? `${limitWord(t.counted)} ${plain(limits[t.id])}` : goalOf(r.id) || <span className="text-muted">no goal</span>}
          {o && <span className={`block font-semibold ${OUTCOME_TONE[o]}`}>{run.state === 'quick' ? 'estimate only' : OUTCOME[o]}</span>}</td>
        {expert && <td className="py-1.5 pl-4 text-[11px] text-muted">{r.engine}</td>}
      </tr>)
  }
  const Money = ({ label, was, now, limit, bold }: { label: string; was: string; now?: ReactNode; limit?: string; bold?: boolean }) => (
    <tr className="border-b border-border/60 align-baseline last:border-0"><th scope="row" className={`py-1.5 text-left ${bold ? 'font-semibold' : 'font-normal'}`}>{label}</th><td className={num}>{was}</td>
      <td className={`${num} font-semibold`}>{now ?? <span className="font-sans text-[11.5px] font-normal text-muted">{pending}</span>}</td>
      <td className="py-1.5 pl-4 text-[11.5px]">{limit || <span className="text-muted">no goal</span>}</td>{expert && <td className="py-1.5 pl-4 text-[11px] text-muted">Cost optimisation</td>}</tr>)
  const budget = goalRows(goal).find(r => r.id === 'budget' && r.on && r.value), dim = site.dimensioning
  const dimWas = meaning === 'dimensioned' ? dim.capex : 0, period = staged ? ', all periods, not discounted' : ''
  const part = view?.unpriced.length ? <span className={small}>without the {view.unpriced[0].one}</span> : null
  return (
    <Block id="compare" title={`Before and after${yearOf(run, at)}`} source={`${simSource(run)}. CO₂ and cost: cost optimisation`}>
      <div className="flex flex-col gap-1">
        <label className="flex flex-wrap items-center gap-2 text-[12px] text-text">Compared with
          <select className={select} value={meaning} onChange={e => setMeaning(e.target.value as Meaning)}>
            {(Object.keys(MEANINGS) as Meaning[]).map(m => <option key={m} value={m}>{MEANINGS[m].label}{'why' in site.baselines[m] ? ' (not calculated)' : ''}</option>)}</select></label>
        <p role="status" className="text-[11.5px] leading-snug text-muted">{MEANINGS[meaning].text}{meaning === 'dimensioned' && ` ${dim.text}`}{why && <span className="text-text"> Not calculated: {why}</span>}
          {meaning !== 'dimensioned' && <span className="block text-text">Only this table changes. The proposed design stays the same, and “before” everywhere else is still the site as first dimensioned.</span>}</p>
      </div>
      <div className="relative overflow-x-auto">
        <table className="w-full text-[12px] text-text">
          <thead><tr className="border-b border-border text-[11px] text-muted">
            <th scope="col" className="py-1 text-left font-medium"><span className="sr-only">Figure</span></th>
            <th scope="col" className="py-1 pl-4 text-right font-medium">{MEANINGS[meaning].label}</th>
            <th scope="col" className="py-1 pl-4 text-right font-semibold text-text">{picked ? 'Design you picked' : run.name === 'closest' ? 'Closest design' : view === run.base ? 'Proposed: no upgrade' : 'With upgrades'}</th>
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
            {Money({ label: 'CO₂', was: why ? 'not calculated' : `${site.co2.toLocaleString('en')} t/yr`, now: view ? `${Math.round(site.co2 * (view === run.base ? 1 : 1.003)).toLocaleString('en')} t/yr` : undefined, limit: goalOf('co2') })}
            {Money({ label: 'Investment, first dimensioning', was: dimWas ? eur(dimWas) : 'none', now: view ? (dim.capex ? eur(dim.capex) : 'none') : undefined })}
            {Money({ label: `Investment in upgrades${period}`, was: 'none', now: view ? (have(view) && view !== run.base ? <>{eur(view.capex)}{part}</> : 'none') : undefined, limit: budget ? `budget € ${budget.value} m` : '' })}
            {Money({ label: 'Investment, together', was: dimWas ? eur(dimWas) : 'none', now: view ? <>{dim.capex + view.capex ? eur(dim.capex + view.capex) : 'none'}{part}</> : undefined, bold: true })}
            {Money({ label: 'Yearly cost of the upgrades', was: 'none', now: view ? (view.yearly ? <>{eur(view.yearly)}{part}</> : 'none') : undefined })}
          </tbody>
        </table>
      </div>
      {goal.reliability.some(g => g.makeUp) && <p className="text-[11.5px] text-muted">A missed delivery counts as delivered when it is made up within {goal.reliability.find(g => g.makeUp)?.makeUp?.value} days. What the store delivers during an outage is on time.</p>}
      {site.noMeaning && <p className="text-[11.5px] text-muted">{site.noMeaning}</p>}
      {run.state !== 'quick' && first.counted.better === 'lower' && sizedFor(site, first).length > 0 && <p className="text-[11.5px] text-muted">Size known for hours only: {sizedFor(site, first).map(q => lower(q.label)).join('; ')}. They are not in the energy or in the number of interruptions.</p>}
      {expert && view && <p className="text-[11px] text-muted">Small figures: 95 % range. The goal is reached when the whole range is within it, hours not judged and not checked included; it is not reached when the whole range is outside; otherwise it is not decided.</p>}
    </Block>
  )
}

// ── The upgrades ──
function Upgrades({ run, mode, view, picked, say }: { run: Run; mode: Mode; view: Point; picked: boolean; say: (s: string) => void }) {
  const { site, staged, target: t, period } = run, rows = bought(run, view), c = t.counted
  const [open, setOpen] = useState(false)
  const when = staged ? ` in ${site.periods[period].year}, the period furthest from the goal` : ''
  return (
    <Block id="upgrades" title={picked ? 'The design you picked adds' : run.name === 'closest' ? 'The closest design adds' : 'The proposed design adds'} source={mode === 'expert' ? `cost optimisation (cost) · ${simSource(run).split(' · ')[0]} (effect)` : 'cost optimisation (cost) and outage simulation (effect)'}
      note={rows.length ? `The effect is what happens to ${c.noun}${when} when that unit is left out.` : undefined}>
      {rows.length === 0 ? <p className="text-[12px] text-text">{run.result === 'reached' ? 'Nothing: the site as first dimensioned reaches the goal.' : 'Nothing: this is the site as first dimensioned.'}</p> : (
        <ul className="flex flex-col">
          {rows.map((r, i) => (
            <li key={`${r.stage}${r.unit.id}`} className="border-b border-border/60 py-2 text-[12px]">
              {staged && rows[i - 1]?.stage !== r.stage && <p className="mb-1 text-[11px] font-semibold text-muted">Buy for {site.periods[r.stage].year}</p>}
              <div className="grid grid-cols-[1fr_auto] gap-x-4">
                <span><span className="font-semibold text-text">{capital(unitCount(r))}</span> <span className="text-muted">· {r.unit.size}</span></span>
                <span className={`text-right ${r.cost === null ? 'text-muted' : 'font-mono tabular-nums'}`}>{r.cost === null ? NO_PRICE : eur(r.cost)}</span>
                {r.without && <span className="col-span-2 mt-0.5 text-[11.5px] text-muted">{r.n > 1 ? 'With one fewer' : 'Without it'}: <span className="font-mono text-text">{figText(c, r.without.figs[t.id][period])} {c.unit}</span> instead of {figText(c, view.figs[t.id][period])}{r.without.breaks && !view.breaks && r.without !== run.base ? '. That breaks a project rule' : ''}</span>}
              </div>
            </li>
          ))}
          <li className="grid grid-cols-[1fr_auto] gap-x-4 py-2 text-[12px] font-semibold"><span>Together{view.unpriced.length > 0 && <span className="font-normal text-muted">, without the {view.unpriced[0].one}</span>}</span><span className="font-mono tabular-nums">{eur(view.capex)}</span></li>
        </ul>
      )}
      <div>
        <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)} className="text-[11px] text-muted hover:text-text">{open ? '▾' : '▸'} Already in the design, no added cost</button>
        {open && <p className="mt-1 text-[11.5px] text-muted">{site.has}</p>}
      </div>
      {view.breaks && picked && <p className="text-[11.5px] text-text">This set breaks the project’s rule “{site.rule?.words}”. <button type="button" className={link} onClick={opens(say, site.rule?.where ?? '')}>{site.rule?.where} ›</button></p>}
    </Block>
  )
}

// ── Cost against reliability: same axes as the app's front chart (reliability across, cost up) ──
const steps = (span: number) => { const p = 10 ** Math.floor(Math.log10(span / 4)); return [1, 2, 2.5, 5, 10].map(k => k * p).find(k => k * 5 >= span) as number }
export const axis = (x: number) => { const step = steps(x); return Array.from({ length: Math.ceil(x / step) + 1 }, (_, i) => Math.round(i * step * 100) / 100) }
type Dotted = Point & { x: number; y: number; err: [number, number]; tag: string }
function Curve({ run, mode, picked, setPicked, say }: { run: Run; mode: Mode; picked: string | null; setPicked: (id: string | null) => void; say: (s: string) => void }) {
  const { site, points: all, shown: chosen, name, limits, staged } = run
  const [table, setTable] = useState(mode === 'expert')
  const [goalId, setGoalId] = useState(run.target.id)
  const t = site.targets.find(x => x.id === goalId) ?? run.target, c = t.counted, low = c.better === 'lower', limit = limits[t.id]
  // Every goal has to hold in every period, so each set stands at its own worst one.
  const worstAt = (p: Point) => worstPeriod(t, p), fig = (p: Point) => p.figs[t.id][worstAt(p)], yearText = (p: Point) => (staged ? ` in ${site.periods[worstAt(p)].year}` : '')
  const front = frontOf(all, t)
  const Name = capital(name)
  // Sets with a unit that has no price yet are a line of their own: their cost cannot be compared with the others.
  const lines = [...new Set(all.map(article))].map(k => all.filter(q => front.has(q.id) && article(q) === k))
  const data: Dotted[] = all.map(q => ({ ...q, x: fig(q).v, y: q.capex, err: [fig(q).v - fig(q).lo, fig(q).hi - fig(q).v],
    tag: q === chosen ? (q === all[0] ? 'As first dimensioned: enough' : `${Name}: ${unitsText(site, q, true)}`) : q === all[0] ? 'As first dimensioned' : q === lines[1]?.[0] ? `With a ${article(q).slice(2)}` : '' }))
  const worst = low ? Math.max(...all.map(q => fig(q).hi), limit) : Math.max(...all.map(q => 100 - fig(q).lo), 100 - limit)
  const xs = low ? axis(worst) : axis(worst * 1.1).map(x => Math.round((100 - x) * 100) / 100).reverse()
  const ys = axis(Math.max(...all.map(q => q.capex), 1) * 1.12), dom: [number, number] = low ? [-0.02 * xs[xs.length - 1], xs[xs.length - 1]] : [xs[0], 100 + (100 - xs[0]) * 0.04]
  const current = picked ?? chosen.id, missing = [...new Set(all.flatMap(q => q.unpriced.map(u => u.one)))], breaks = all.some(q => q.breaks)
  const next = all.find(q => q.capex > chosen.capex && !q.breaks && q.unpriced.length === chosen.unpriced.length && !fig(q).none && (low ? fig(q).hi < fig(chosen).v : fig(q).lo > fig(chosen).v))
  // The labels are drawn last, so that no other point covers them.
  const tag = (props: { cx?: number; cy?: number; payload?: Dotted }) => {
    const { cx = 0, cy = 0, payload: q } = props
    if (!q?.tag) return <g />
    const right = (q.x - dom[0]) / (dom[1] - dom[0]) > 0.6
    return <text x={cx + (right ? 6 : -4)} y={cy - (q === data[0] || q.id === chosen.id ? 14 : 28)} textAnchor={right ? 'end' : 'start'} style={{ pointerEvents: 'none', fontSize: 11, fontWeight: 600, fill: 'var(--color-text)', stroke: 'var(--color-bg)', strokeWidth: 4, paintOrder: 'stroke' }}>{q.tag}</text>
  }
  const dot = (props: { cx?: number; cy?: number; payload?: Dotted }) => {
    const { cx = 0, cy = 0, payload: q } = props
    if (!q) return <g />
    const key = q.id === chosen.id, colour = key ? 'var(--color-chart-key)' : 'var(--color-chart-2)', fill = front.has(q.id) || q === chosen ? colour : 'var(--color-bg)'
    return (
      <g style={{ cursor: 'pointer' }} data-point={q.breaks ? 'breaks' : 'keeps'} onClick={() => setPicked(key ? null : q.id)}>
        <circle cx={cx} cy={cy} r={13} fill="transparent" />
        {q.id === current && <circle cx={cx} cy={cy} r={9.5} fill="none" style={{ stroke: 'var(--color-text)' }} strokeWidth={1.5} />}
        {q.breaks ? <path d={`M${cx - 5.5} ${cy - 4.5} h11 l-5.5 10 z`} style={{ fill, stroke: colour }} strokeWidth={1.5} /> : <circle cx={cx} cy={cy} r={5} style={{ fill, stroke: colour }} strokeWidth={1.5} />}
        <title>{`${unitsText(site, q)}, ${eur(q.capex)}${q.breaks ? `, breaks the rule “${site.rule?.words}”` : ''}`}</title>
      </g>
    )
  }
  return (
    <ChartFrame title={`Cost against reliability${staged ? ' · each set in its worst period' : ''}`} hint={`${all.length} sets of units simulated`} className="min-w-0"
      right={<button type="button" aria-expanded={table} className={btn} onClick={() => setTable(x => !x)}>{table ? 'Hide table' : 'Show as table'}</button>}>
      {site.targets.length > 1 && (
        <div role="group" aria-label="Goal on the chart" className="mb-2 flex flex-wrap items-center gap-2 text-[12px] text-text">Goal on the chart
          <span className="flex overflow-hidden rounded-control border border-border-2 bg-bg">{site.targets.map(q => <button key={q.id} type="button" aria-pressed={q === t} onClick={() => setGoalId(q.id)} className={`px-3 py-1 text-[11.5px] ${q === t ? 'bg-panel-2 font-semibold underline underline-offset-4' : 'text-muted hover:text-text'}`}>{q.name}: {OUTCOME[run.outcomeOf(chosen, q)]}</button>)}</span></div>
      )}
      <div className="h-[260px]" data-curve role="img" aria-label={`Investment against ${c.noun}${staged ? ' in the worst period of each set' : ''} for ${all.length} sets of units. The ${name} set costs ${eur(chosen.capex)} and gives ${figText(c, fig(chosen))} ${c.long}${yearText(chosen)}. The table lists every set.`}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 18, right: 24, bottom: 24, left: 4 }}>
            <CartesianGrid stroke="var(--color-grid)" strokeDasharray="2 4" vertical={false} />
            {/* allowDataOverflow: the chart library otherwise widens the cost axis by the whiskers of the other axis.
                It also clips, so the cost axis starts just below 0 to keep the point without upgrades whole. */}
            <XAxis type="number" allowDataOverflow dataKey="x" domain={dom} ticks={xs} tickFormatter={v => Number(v).toLocaleString('en')} tick={CHART_TICK} tickLine={false} stroke="var(--color-grid)"
              label={{ value: `${c.label} (${c.unit})${staged ? ', worst period' : ''}, ${low ? 'lower' : 'higher'} is more reliable`, position: 'insideBottom', offset: -14, style: { fontSize: 10.5, fill: 'var(--color-muted)' } }} />
            <YAxis type="number" allowDataOverflow dataKey="y" domain={[-0.06 * ys[ys.length - 1], ys[ys.length - 1]]} ticks={ys} tick={CHART_TICK} tickLine={false} stroke="var(--color-grid)" width={48}
              label={{ value: 'Investment (€ m)', angle: -90, position: 'insideLeft', offset: 12, style: { fontSize: 10.5, fill: 'var(--color-muted)', textAnchor: 'middle' } }} />
            <ReferenceLine x={limit} stroke="var(--color-text)" strokeDasharray="4 3" label={{ value: `Goal ${plain(limit)} ${low ? c.unit : '%'}`, position: 'top', style: { fontSize: 10.5, fill: 'var(--color-text)' } }} />
            {lines.map((l, i) => <Scatter key={i} data={data.filter(q => l.some(p => p.id === q.id)).sort((a, b) => a.x - b.x)} line={{ stroke: 'var(--color-chart-4)', strokeWidth: 1.25 }} shape={() => <g />} isAnimationActive={false} />)}
            <Scatter data={data} shape={dot} isAnimationActive={false}>
              <ErrorBar dataKey="err" direction="x" width={4} stroke="var(--color-muted)" strokeWidth={1} />
            </Scatter>
            <Scatter data={data} shape={tag} isAnimationActive={false} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-[10.5px] text-muted">
        <span><Dot fill="var(--color-chart-key)" /> {name}</span><span><Dot fill="var(--color-chart-2)" /> other sets</span>
        {breaks && <span data-key-breaks><Dot fill="var(--color-chart-2)" breaks /> breaks a project rule</span>}
        {all.some(q => !front.has(q.id)) && <span><Dot hollow /> hollow: another set costs no more and is at least as reliable</span>}<span>ring: shown on this page</span><span>whiskers: 95 % range</span>
      </p>
      {missing.length > 0 && <p className="mt-1 text-[11.5px] text-text">Costs are without the {missing.join(' and the ')}: {NO_PRICE}.</p>}
      {name === 'proposed' && next && (
        <p className="mt-2 text-[12px] text-text">For {eur(next.capex - chosen.capex)} more, {unitsText(site, next)} would give {figText(c, fig(next))} {c.long}{yearText(next)} instead of {figText(c, fig(chosen))}{yearText(next) === yearText(chosen) ? '' : yearText(chosen)}.{' '}
          <button type="button" className={link} onClick={() => setPicked(next.id)}>Look at this design</button></p>
      )}
      {table && (
        <div className="relative mt-2 overflow-x-auto"><table className="w-full text-[11.5px]">
          <thead><tr className="text-[11px] text-muted"><th scope="col" className="py-1 text-left font-medium">Units added</th><th scope="col" className="py-1 text-right font-medium">Investment (€ m)</th>
            <th scope="col" className="py-1 pl-4 text-right font-medium">{c.label} ({c.unit})</th>{staged && <th scope="col" className="py-1 pl-4 text-left font-medium">Worst in</th>}<th scope="col" className="py-1 pl-4 text-right font-medium">95 % range</th><th scope="col" className="py-1 pl-4 text-left font-medium">{site.targets.length > 1 ? 'Every goal' : 'Goal'}{staged && ', every period'}</th>{breaks && <th scope="col" className="py-1 pl-4 text-left font-medium">Rule “{site.rule?.words}”</th>}<th scope="col"><span className="sr-only">Show</span></th></tr></thead>
          <tbody>{all.map(q => (
            <tr key={q.id} aria-current={q.id === current || undefined} className={`border-t border-border/60 ${q.id === current ? 'bg-panel-2 font-semibold' : ''}`}>
              <td className="py-1">{q === all[0] ? 'As first dimensioned' : capital(unitsText(site, q))}{q === chosen && <span className="ml-2 font-normal text-muted">{name}</span>}</td>
              <td className="py-1 text-right font-mono">{q.capex.toFixed(1)}</td><td className="py-1 pl-4 text-right font-mono">{figText(c, fig(q))}</td>
              {staged && <td className="py-1 pl-4 font-mono">{site.periods[worstAt(q)].year}</td>}<td className="whitespace-nowrap py-1 pl-4 text-right font-mono text-muted">{rangeText(c, fig(q))}</td>
              <td className="py-1 pl-4">{OUTCOME[run.outcomeOf(q)]}</td>
              {breaks && <td className="py-1 pl-4 font-normal">{q.breaks ? 'breaks it' : <span className="text-muted">{q === all[0] ? 'does not apply' : 'kept'}</span>}</td>}
              <td className="py-1 pl-3 text-right">{q.id === current ? <span className="font-normal text-muted">shown</span> : <button type="button" className={link} onClick={() => setPicked(q === chosen ? null : q.id)} aria-label={`Show ${unitsText(site, q)}, ${eur(q.capex)}`}>Show</button>}</td>
            </tr>))}</tbody>
        </table></div>
      )}
      {run.version === 'full' && picked && picked !== chosen.id && (
        <button type="button" className={`${btn} mt-2`} onClick={() => say('Asks first: the grid checks then have to run again on this design.')}>Use this design</button>
      )}
      <p className="mt-2 text-[10.5px] text-muted">From: {simSource(run)}</p>
    </ChartFrame>
  )
}
const Dot = ({ fill, hollow, breaks }: { fill?: string; hollow?: boolean; breaks?: boolean }) => (
  <svg width="11" height="11" aria-hidden className="inline-block align-[-1px]">{breaks ? <path d="M0.8 1.5 h9.4 l-4.7 8.5 z" style={{ fill, stroke: fill }} /> : <circle cx="5.5" cy="5.5" r="3.8" strokeWidth="1.5" style={{ fill: hollow ? 'none' : fill, stroke: hollow ? 'var(--color-chart-2)' : fill }} />}</svg>
)

// ── What causes it: always the first goal, in what is lost ──
/** The causes as printed: every column adds up. */
export function causeTable(run: Run, at: number) {
  const { site, base, shown } = run, t: Target = site.targets[0], same = base === shown
  const digits = t.of ? 0 : t.counted.digits, unit = t.of ? `${t.of.unit}/yr` : t.counted.unit
  const lost = (p: Point) => { const x = loss(t.counted, p.figs[t.id][at].v); return t.of ? x / 100 * t.of.amount[at] : x }
  const before = lost(base), after = lost(shown), fig = (v: number) => (v === 0 ? `< ${10 ** -digits}` : v.toLocaleString('en', { minimumFractionDigits: digits, maximumFractionDigits: digits }))
  const b = split(digits, before, causeWeights(site.causes, have(base), before, 'base')), a = split(digits, after, same ? causeWeights(site.causes, have(base), after, 'base') : causeWeights(site.causes, have(shown), after, 'after')), max = Math.max(...b)
  return { same, unit, b, a, max, rows: site.causes.map((s, i) => [s.label, ...(same ? [] : [fig(b[i])]), fig(a[i])]), sum: ['Together', ...(same ? [] : [fig(before)]), fig(after)] }
}
function Causes({ run, known, at }: { run: Run; known: boolean; at: number }) {
  const { site, shown } = run, t: Target = site.targets[0], { same, unit, b, a, max, rows, sum } = causeTable(run, at)
  return (
    <Block id="causes" title={`${site.causesTitle}${yearOf(run, at)}`} note={`${unit === 'h/yr' ? 'Hours per year' : `In ${unit}`}. Each hour counts once, under the outages present when the shortfall began. Outages that were present together have a line of their own.`} source="outage simulation with AC load flow">
      {!known ? <p className="text-[12px] text-muted">Only calculated for the {run.name} design and the site as first dimensioned.</p> : (<>
        <table className="w-full text-[11.5px] text-text">
          <thead><tr className="text-[11px] text-muted"><th scope="col" className="text-left font-medium">Outage</th><th scope="col" className="w-[30%]"><span className="sr-only">Bars</span></th>{!same && <th scope="col" className="text-right font-medium">Before</th>}<th scope="col" className="pl-3 text-right font-medium">{same ? 'No upgrade' : run.name === 'closest' ? 'Closest' : 'After'}</th></tr></thead>
          <tbody>{site.causes.map((s, i) => (
            <tr key={s.label} className="border-t border-border/60 align-middle">
              <th scope="row" className="py-1.5 pr-2 text-left font-normal leading-snug">{s.label}</th>
              <td aria-hidden>{!same && <span className="block h-[7px] rounded-[1px]" style={{ width: `${100 * b[i] / max}%`, background: 'var(--color-chart-4)' }} />}
                <span className="mt-[2px] block h-[7px] rounded-[1px]" style={{ width: `${100 * a[i] / max}%`, background: 'var(--color-chart-key)' }} /></td>
              {!same && <td className="whitespace-nowrap text-right font-mono tabular-nums text-muted">{rows[i][1]}</td>}<td className="whitespace-nowrap pl-3 text-right font-mono font-semibold tabular-nums">{rows[i].at(-1)}</td>
            </tr>))}
          <tr className="border-t border-border-2"><th scope="row" className="py-1.5 text-left font-semibold">Together</th><td aria-hidden />{!same && <td className="text-right font-mono text-muted">{sum[1]}</td>}<td className="pl-3 text-right font-mono font-semibold">{sum.at(-1)}</td></tr>
          </tbody>
        </table>
        <div className="text-[11.5px] text-muted"><p className="font-semibold text-text">Not in these figures, only in the {t.of ? 'lower' : 'upper'} end of the range</p>
          <dl className="mt-0.5">{site.open.map(o => <div key={o.label} className="flex gap-2"><dt className="w-[76px] shrink-0">{o.label}</dt><dd className="m-0">{o.text}</dd></div>)}{sizedFor(site, t).length > 0 && !t.of && <div className="flex gap-2"><dt className="w-[76px] shrink-0">Added</dt><dd className="m-0">{plain(Math.round(sizedFor(site, t).reduce((n, q) => n + (amount(t, q, boughtBy(shown, at)) as number), 0) * 1000) / 1000)} {unit}: {sizedFor(site, t).map(q => lower(q.label)).join('; ')}</dd></div>}</dl></div></>)}
    </Block>
  )
}

// ── The campus in one outage: the diagram the switches editor shows too ──
function Outage({ run, at }: { run: Run; at: number }) {
  const { site } = run
  const [id, setId] = useState(site.outages[0].id)
  const [after, setAfter] = useState(true)
  const o = site.outages.find(x => x.id === id) ?? site.outages[0]
  const state = after && o.after ? o.after : o.before
  const list = changes(site.campus, state)
  return (
    <Block id="outage" title={`The campus in an outage${yearOf(run, at)}`} note="What the load flow finds when something is out: what has no supply, what is overloaded, and what a switch can bring back." source="AC load flow of the outage states">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12px] text-text">
        <label className="flex items-center gap-2">Outage<select aria-label="Outage" className={select} value={o.id} onChange={e => setId(e.target.value)}>{site.outages.map(x => <option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
        {o.after ? <span role="group" aria-label="Before or after switching over" className="flex overflow-hidden rounded-control border border-border-2 bg-bg">
          {[false, true].map(v => <button key={String(v)} type="button" aria-pressed={after === v} onClick={() => setAfter(v)} className={`px-3 py-1 text-[11.5px] ${after === v ? 'bg-panel-2 font-semibold underline underline-offset-4' : 'text-muted hover:text-text'}`}>{v ? 'After switching over' : 'Before switching over'}</button>)}</span>
          : <span className="text-[11.5px] text-muted">{site.campus.switches.length ? 'No switch can help in this outage.' : site.switchNote}</span>}
      </div>
      <CampusOneLine campus={site.campus} state={state} title={`${o.label}${o.after ? (after ? ', after switching over' : ', before switching over') : ''}`} />
      {after && o.note && <p className="text-[12px] text-text">{o.note}</p>}
      <OneLineKey campus={site.campus} state={state} />
      <ul aria-live="polite" className="flex flex-col gap-0.5 text-[11.5px] text-text">{list.map(x => <li key={x}><span aria-hidden className="mr-2 text-muted">·</span>{x}</li>)}</ul>
    </Block>
  )
}

// ── Grid checks ──
export const CHECK_WORD: Record<Check['state'], string> = { pass: 'Passes', fail: 'Fails', not_checked: 'Not checked' }
const CHECK: Record<Check['state'], { word: string; tone: string; Icon: typeof Tick }> = {
  pass: { word: CHECK_WORD.pass, tone: 'text-success', Icon: Tick }, fail: { word: CHECK_WORD.fail, tone: 'text-danger', Icon: X }, not_checked: { word: CHECK_WORD.not_checked, tone: 'text-warn', Icon: Minus },
}
function GridChecks({ run, at, mode, picked, say }: { run: Run; at: number; mode: Mode; picked: boolean; say: (s: string) => void }) {
  const { site, state } = run, order = ['fail', 'not_checked', 'pass']
  const rows = [...site.checks(state, at)].sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state))
  const [open, setOpen] = useState(true), title = `Grid checks${yearOf(run, at)}`
  if (state === 'quick') return <Block id="grid" title={title}><p className="text-[12px] text-muted">A quick estimate leaves the grid checks out. The full run makes them on the final design.</p></Block>
  if (picked) return <Block id="grid" title={title}><p className="text-[12px] text-muted">The grid checks ran on the {run.name} design only, not on the one you picked.</p></Block>
  return (
    <Block id="grid" title={title} note={`On the ${run.name} design: ${checkCount(rows).join(' · ')}`}>
      <div className="grid gap-x-8 gap-y-3 lg:grid-cols-[3fr_2fr]">
        <div>
        <ul className="flex flex-col">
          {rows.map(r => { const c = CHECK[r.state], [value, limit] = mode === 'guided' && r.guided ? r.guided : [r.value, r.limit]; return (
            <li key={r.name} className="border-b border-border/60 py-1.5 text-[12px] last:border-0">
              <div className="grid grid-cols-[92px_1fr] items-baseline gap-x-3 sm:grid-cols-[96px_1fr_auto]">
                <span className={`inline-flex items-center gap-1 text-[11px] font-semibold ${c.tone}`}><c.Icon size={12} aria-hidden />{c.word}</span>
                <span className="text-text">{r.name}{mode === 'expert' && <span className="block text-[10.5px] text-muted">{r.engine}</span>}</span>
                <span className="col-start-2 sm:col-start-auto sm:text-right"><span className="font-mono font-semibold">{value}</span><span className="block text-[11px] text-muted">{limit}</span></span>
              </div>
              {r.why && <p className="mt-0.5 pl-[108px] text-[11.5px] text-muted">{r.why} <button type="button" className={link} onClick={opens(say, r.fix ?? '')}>{r.fix} ›</button></p>}
            </li>) })}
        </ul>
        {site.notApplicable && <p className="border-t border-border/60 pt-1.5 text-[11.5px] text-muted">Does not apply: {lower(site.notApplicable.names)}, because {site.notApplicable.why}.</p>}
        </div>
        <div>
          <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)} className="text-[12px] font-semibold text-text">{open ? '▾' : '▸'} Control strategy used in the checks</button>
          {open && <dl className="mt-1 flex flex-col gap-2 text-[11.5px]">{site.control.map(c => <div key={c.unit}><dt className="font-semibold text-text">{c.unit}</dt><dd className="m-0 leading-snug text-muted">{c.does}</dd></div>)}</dl>}
          <p className="mt-2 text-[11.5px] text-muted">Screening only: confirm it in a detailed grid study.</p>
        </div>
      </div>
      <p className="pt-1 text-[10.5px] text-muted">From: campus study · AC load flow, short-circuit calculation, frequency simulation · design version of 2026-12-22 14:05</p>
    </Block>
  )
}

// ── Progress of a run ──
function Progress({ site, state, version, setState, go }: ResultProps) {
  const steps = STEPS[version], full = version === 'full', at = full ? 2 : 1, going = state === 'running' || state === 'running_old'
  const period = site.periods.length > 1 ? `period 1 of ${site.periods.length} · ` : ''
  const word = (i: number) => i < at ? 'Done' : i > at ? (going ? 'Waiting' : 'Not started') : going ? 'Running' : state === 'failed' ? 'Failed' : 'Cancelled'
  const tone = (i: number) => (i < at ? 'good' : i > at ? 'plain' : going ? 'info' : state === 'failed' ? 'bad' : 'warn') as keyof typeof TONE
  const head = going ? `Step ${at + 1} of ${steps.length}: ${lower(steps[at].name)}` : state === 'failed' ? `The run failed in step ${at + 1} of ${steps.length}` : `Cancelled in step ${at + 1} of ${steps.length}`
  const line = going ? (full ? '2 h 45 min so far · about 3 h 15 min left' : '3 min so far · about 5 min left')
    : `${state === 'failed' ? (full ? 'The computer ran out of memory. ' : 'The cost optimisation found no answer, so the upgrades could not be worked out. ') : ''}${full ? 'The finished parts are saved. Resume goes on with set 3 of 6.' : 'A new run starts from the beginning.'}`
  return (
    <section aria-label="Run progress" data-block="progress" className="rounded-card border border-border-2 bg-panel px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-[18px] font-semibold text-text">{head}</h2><p className="mt-0.5 text-[12px] text-text">{line}</p>
          {going && <p className="mt-0.5 text-[11.5px] text-muted">{full ? 'The estimate comes from the parts already finished, so it can still change. You can close the app: the run goes on and saves each finished part.' : 'The estimate comes from the step already finished, so it can still change.'}</p>}</div>
        <div className="flex gap-2">
          {going ? <button type="button" className={btn} onClick={() => setState('stopped')}>Cancel the run</button> : <>
            {full && <button type="button" className={primary} onClick={() => setState('running_old')}>Resume</button>}
            <button type="button" className={btn} onClick={() => go('run')}>Go to Readiness and run ›</button></>}
        </div>
      </div>
      <ol className="mt-3 flex flex-col">
        {steps.map((s, i) => (
          <li key={s.name} aria-current={i === at ? 'step' : undefined} className="grid grid-cols-[20px_1fr_auto] gap-x-3 border-t border-border py-2 text-[12px]">
            <span className="text-right font-mono text-muted">{i + 1}</span>
            <div><span className="font-semibold text-text">{s.name}</span> <span className="text-muted">{s.does}</span>
              <span className="block text-[10.5px] text-muted">{s.engine}</span>
              {i === at && s.share !== undefined && going && <>
                <div role="progressbar" aria-label={s.name} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(s.share * 100)} className="mt-1.5 h-1.5 max-w-[420px] overflow-hidden rounded-full bg-border-2"><div className="h-full bg-info" style={{ width: `${s.share * 100}%` }} /></div>
                <span className="mt-1 block text-[11px] text-muted">{period}{s.count}</span></>}
            </div>
            <span className="flex flex-col items-end gap-1"><Pill tone={tone(i)}>{word(i)}</Pill>
              <span className="text-[11px] text-muted">{i < at ? s.took : going ? s.left : ''}</span></span>
          </li>))}
      </ol>
    </section>
  )
}
