// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. The "Integrated design" chapter of the report: the same sentences as the page (`answerOf`, `addedOf`),
// in what the app's report writer can do: headings, paragraphs, bullets, plain tables and one picture. Always light, no buttons.
import type { ReactNode } from 'react'
import { ALL_RAN, CHECK_WORD, addedOf, answerOf, axis, causeTable, eur, lower, simSource, type Line } from './result'
import {
  MARK, NOT_COVERED, NOT_COVERED_TITLE, OUTCOME, assumedRows, bought, covered, figText, frontOf, goalSentence, limitWord, plain, rangeText, runOf, unitCount, unitsText, worstPeriod,
  type Goal, type Run, type RunState, type Site, type Version,
} from './data'

/** No figures without a result that belongs to the project as it is now: the rule of the report's other chapters. */
const NOT_ESTABLISHED: Partial<Record<RunState, string>> = {
  empty: 'the integrated design has not run for this project', no_goal: 'the project has no reliability goal', running: 'the integrated design is still running',
  running_old: 'a new run of the integrated design is under way', stopped: 'the last run was cancelled', failed: 'the last run failed',
  stale: 'the project changed after the last run', quick: 'so far there is only a quick estimate, which is not a result',
}

let table = 0
const P = ({ children, bold }: { children: ReactNode; bold?: boolean }) => <p style={{ margin: '0 0 8px', fontWeight: bold ? 700 : 400 }}>{children}</p>
const H = ({ children }: { children: ReactNode }) => <h3 style={{ margin: '18px 0 6px', fontSize: 17, fontWeight: 700, color: '#365f91' }}>{children}</h3>
const List = ({ rows }: { rows: string[] }) => <ul style={{ margin: '0 0 10px', paddingLeft: 22, listStyle: 'disc' }}>{rows.map(x => <li key={x} style={{ marginBottom: 3 }}>{x}</li>)}</ul>
const Caption = ({ children }: { children: ReactNode }) => <p style={{ margin: '0 0 12px', textAlign: 'center', fontStyle: 'italic', fontSize: 12, color: '#52514e' }}>{children}</p>
/** `right`: columns of figures. `strong`: rows that are sums or ends. */
function Table({ head, rows, caption, right = [], strong = [] }: { head: string[]; rows: string[][]; caption: string; right?: number[]; strong?: number[] }) {
  const cell = (i: number) => ({ border: '1px solid #000', padding: '3px 7px', textAlign: right.includes(i) ? 'right' as const : 'left' as const, verticalAlign: 'top' as const })
  table += 1
  return <><div style={{ overflowX: 'auto' }}><table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13, marginBottom: 4 }}><thead><tr>{head.map((x, i) => <th key={x} scope="col" style={{ ...cell(i), fontWeight: 700 }}>{x}</th>)}</tr></thead>
    <tbody>{rows.map((r, k) => <tr key={k} style={{ fontWeight: strong.includes(k) ? 700 : 400 }}>{r.map((x, i) => <td key={i} style={cell(i)}>{x}</td>)}</tr>)}</tbody></table></div><Caption>Table {table}. {caption}</Caption></>
}
/** A link of the page is the name of the place here. */
const told = (m: Line) => m.fix && !m.to ? `${m.text} (${m.place ?? m.fix})` : m.text
const capital = (t: string) => t[0].toUpperCase() + t.slice(1)

export function ReportChapter({ site, version, state, goal }: { site: Site; version: Version; state: RunState; goal: Goal }) {
  table = 0
  const none = !covered(site, version) ? lower(NOT_COVERED.replace(/\.$/, '')) : NOT_ESTABLISHED[state]
  return (
    <div className="overflow-x-hidden bg-[#dcdcda] px-2 py-4 sm:px-6">
      <article data-report aria-label="Report chapter: Integrated design" style={{ colorScheme: 'light', background: '#fff', color: '#000', font: '14.5px/1.42 Calibri, Carlito, Arial, sans-serif', maxWidth: 794, margin: '0 auto', boxShadow: '0 1px 6px #0003' }} className="px-4 py-8 sm:px-[76px] sm:py-[64px]">
        <h2 style={{ margin: '0 0 10px', fontSize: 21, fontWeight: 700, color: '#365f91' }}>Integrated design</h2>
        {none ? <P>Not established: {none}.</P> : <Chapter run={runOf(site, version, state)} goal={goal} />}
      </article>
    </div>
  )
}

function Chapter({ run, goal }: { run: Run; goal: Goal }) {
  const { site, shown, base, limits, staged } = run, a = answerOf(run), added = addedOf(run), rows = bought(run, shown), causes = run.judged ? causeTable(run, run.period) : null
  const years = site.periods.map((p, i) => ({ i, year: staged ? String(p.year) : '' })), after = a.missed ? 'Closest design' : 'With upgrades'
  // One row for the periods in which a check says the same.
  const checks = years.flatMap(({ i, year }) => site.checks(run.state, i).map(k => ({ year, cells: [k.name, CHECK_WORD[k.state], k.value, k.limit] }))).reduce<{ years: string[]; cells: string[] }[]>((all, k) => {
    const same = all.find(x => x.cells.join('|') === k.cells.join('|')); if (same) same.years.push(k.year); else all.push({ years: [k.year], cells: k.cells }); return all
  }, []).sort((p, q) => site.checks(run.state, 0).findIndex(k => k.name === p.cells[0]) - site.checks(run.state, 0).findIndex(k => k.name === q.cells[0]))
  const c = run.target.counted
  return <>
    {a.note && <p data-example style={{ margin: '0 0 10px', border: '1px dashed #555', padding: '6px 9px' }}><b>Example. </b>{a.note}</p>}
    <P bold>{a.marks.join('. ')}.</P>
    <P>{a.head}. {!a.many && a.sub}</P>
    {a.why.map(m => <P key={m.text}>{told(m)}</P>)}
    {a.switchgear && <P>{a.switchgear}</P>}
    {[a.closest, ...a.noPrice, a.firstCost, a.ruleLine, a.unsettled, a.restsOn, a.leftOver].filter(Boolean).map(x => <P key={x}>{x}</P>)}
    <P><b>Goal: </b>{goalSentence(site, goal, run.version, limits)}</P>
    <Table right={[2, 3, 4].map(i => i + (staged ? 1 : 0))} caption={`The goal, before and after${staged ? '; every period has to hold it' : ''}. Range: 95 %, with the added effects.`}
      head={['Goal', ...(staged ? ['Period'] : []), 'Limit', 'As first dimensioned', after, 'Range', 'Result']}
      rows={site.targets.flatMap(t => years.map(({ i, year }) => [t.counted.label, ...(staged ? [year] : []), `${limitWord(t.counted)} ${plain(limits[t.id])} ${t.counted.unit}`, figText(t.counted, base.figs[t.id][i]), figText(t.counted, shown.figs[t.id][i]), rangeText(t.counted, shown.figs[t.id][i]), OUTCOME[run.outcomeOf(shown, t, i)]]))} />

    <H>{a.missed ? 'The closest design adds' : 'The proposed design adds'}</H>
    {rows.length ? <Table right={[staged ? 3 : 2, staged ? 4 : 3]} strong={[rows.length]} head={['Unit', ...(staged ? ['Buy for'] : []), 'Size', 'Investment', 'With one fewer']}
      rows={[...rows.map(r => [capital(unitCount(r)), ...(staged ? [String(site.periods[r.stage].year)] : []), r.unit.size, r.cost === null ? 'no price yet' : eur(r.cost), r.without ? `${figText(c, r.without.figs[run.target.id][run.period])} ${c.unit}` : 'not simulated']),
        ['Together', ...(staged ? [''] : []), '', eur(shown.capex), `now ${figText(c, shown.figs[run.target.id][run.period])} ${c.unit}`]]}
      caption={`Units added, and ${c.noun}${staged ? ` in ${site.periods[run.period].year}` : ''} with one unit fewer.`} /> : <P>Nothing: this is the site as first dimensioned.</P>}
    <Picture run={run} />

    <H>What the answer rests on</H>
    {a.validated ? <P><b>{MARK.yes}. </b>{ALL_RAN}</P> : <><P bold>Missing for “{MARK.word}”</P><List rows={a.missing.map(told)} /></>}
    <P bold>{NOT_COVERED_TITLE}</P><List rows={a.notCovered} />
    {added.parts.map(p => <Table key={p.id} head={['Effect', p.title.startsWith('Added') ? 'Upper end' : 'Lower end']} right={[1]} rows={[...p.first, ...p.rows, ...p.last]} strong={p.last.map((_, i) => p.first.length + p.rows.length + i)} caption={`${p.title}.`} />)}
    {added.hoursOnly && <P>{added.hoursOnly}</P>}
    <Table head={['Assumed input', 'Value', 'Source']} rows={assumedRows(site, goal)} caption="Every assumed input. A value the project states is not in this list." />

    {causes && <><H>{site.causesTitle}{staged ? ` · ${site.periods[run.period].year}` : ''}</H>
      <Table head={['Outage', ...(causes.same ? ['No upgrade'] : ['Before', 'After'])]} right={[1, 2]} strong={[causes.rows.length]} rows={[...causes.rows, causes.sum]} caption={`In ${causes.unit}. Each hour counts once, under the outages present when the shortfall began.`} /></>}
    <H>Grid checks</H>
    <Table head={[...(staged ? ['Period'] : []), 'Check', 'Result', 'Value', 'Limit']} rows={checks.map(k => [...(staged ? [k.years.join(', ')] : []), ...k.cells])} caption={`On the ${run.name} design. Screening only: confirm it in a detailed grid study.`} />
    {site.notApplicable && <P>Does not apply: {lower(site.notApplicable.names)}, because {site.notApplicable.why}.</P>}
    <Caption>From: {simSource(run)}. Run of 2026-12-22 14:05.</Caption>
  </>
}

/** Drawn as the report's other pictures are: on white, one hue, shapes and words instead of colours alone. */
function Picture({ run }: { run: Run }) {
  const { site, points, shown, staged } = run, t = run.target, c = t.counted, low = c.better === 'lower', limit = run.limits[t.id]
  const fig = (p: typeof shown) => p.figs[t.id][worstPeriod(t, p)], front = frontOf(points, t), W = 640, X0 = 56, X1 = 620, Y0 = 210, Y1 = 26
  const far = low ? Math.max(...points.map(p => fig(p).hi), limit) : Math.max(...points.map(p => 100 - fig(p).lo), 100 - limit) * 1.1
  const xs = low ? axis(far) : axis(far).map(v => Math.round((100 - v) * 100) / 100).reverse(), ys = axis(Math.max(...points.map(p => p.capex), 1) * 1.12)
  const x = (v: number) => X0 + (v - xs[0]) / (xs[xs.length - 1] - xs[0]) * (X1 - X0), y = (v: number) => Y0 - v / ys[ys.length - 1] * (Y0 - Y1)
  const tag = (p: typeof shown, text: string) => { const right = x(fig(p).v) > 340; return <text x={x(fig(p).v) + (right ? 4 : 10)} y={y(p.capex) - 10} textAnchor={right ? 'end' : 'start'} fontWeight="700" stroke="#fff" strokeWidth="4" paintOrder="stroke">{text}</text> }
  return <figure style={{ margin: '14px 0 0' }}>
    <svg viewBox={`0 0 ${W} 262`} width="100%" role="img" aria-label={`Investment against ${c.noun} for ${points.length} sets of units`} style={{ font: '11px Arial, sans-serif', display: 'block' }}>
      {ys.map(v => <g key={v}><line x1={X0} x2={X1} y1={y(v)} y2={y(v)} stroke="#e6e5e1" /><text x={X0 - 7} y={y(v) + 4} textAnchor="end" fill="#52514e">{v}</text></g>)}
      {xs.map(v => <text key={v} x={x(v)} y={Y0 + 17} textAnchor="middle" fill="#52514e">{v}</text>)}
      <text x={(X0 + X1) / 2} y={Y0 + 40} textAnchor="middle" fill="#52514e">{c.label} ({c.unit}){staged && ', worst period'}, {low ? 'lower' : 'higher'} is more reliable</text>
      <text transform={`translate(13 ${(Y0 + Y1) / 2}) rotate(-90)`} textAnchor="middle" fill="#52514e">Investment (€ m)</text>
      <line x1={x(limit)} x2={x(limit)} y1={Y1} y2={Y0} stroke="#0b0b0b" strokeDasharray="4 3" /><text x={x(limit)} y={Y1 - 8} textAnchor="middle">Goal {plain(limit)} {low ? c.unit : '%'}</text>
      {points.map(p => { const f = fig(p), cx = x(f.v), cy = y(p.capex), fill = p === shown ? '#0b0b0b' : front.has(p.id) ? '#2a78d6' : '#fcfcfb', stroke = p === shown ? '#0b0b0b' : '#2a78d6'; return <g key={p.id}><line x1={x(f.lo)} x2={x(f.hi)} y1={cy} y2={cy} stroke="#52514e" />
        {p.breaks ? <path d={`M${cx - 5} ${cy - 4} h10 l-5 9 z`} fill={fill} stroke={stroke} /> : <circle cx={cx} cy={cy} r="4.5" fill={fill} stroke={stroke} strokeWidth="1.4" />}</g> })}
      {tag(points[0], 'As first dimensioned')}{shown !== points[0] && tag(shown, `${capital(run.name)}: ${unitsText(site, shown, true)}`)}
    </svg>
    <Caption>Figure 1. Cost against reliability, {points.length} sets of units. Black: {run.name}. Bars: 95 % range.{points.some(p => !front.has(p.id)) && ' Hollow: another set costs no more and is at least as reliable.'}{points.some(p => p.breaks) && ` Triangle: breaks the project’s rule “${site.rule?.words}”.`}</Caption>
  </figure>
}
