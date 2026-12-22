// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. Screen A, the goal: one stored goal, five parts. Guided shows one part at a
// time, Expert all of them on one screen. Then the run choice of section 9.
import { useState, type ReactNode } from 'react'
import { AssumedChip, AssumedKey } from '@app/components/AssumedChip'
import { NO_PROPOSAL, goalRows, goalSentence, type Goal, type GoalRow, type Site, type Version } from './data'
import { btn, link, primary, type Mode } from './result'

type Part = 'minimise' | 'reliability' | 'sustain' | 'limits' | 'missing'
const PARTS: { id: Part; title: string; short: string; intro: string }[] = [
  { id: 'minimise', short: 'Cost', title: 'What should be as low as possible?', intro: 'The design is the cheapest one that meets every goal you set next.' },
  { id: 'reliability', short: 'Reliability', title: 'How reliable must the site be?', intro: 'Tick one or more. The design has to meet all of them.' },
  { id: 'sustain', short: 'Sustainability', title: 'Is there a sustainability goal?', intro: 'Leave all of them off if the campus has none.' },
  { id: 'limits', short: 'Limits', title: 'Are there other limits?', intro: 'The design stays within them, even if the reliability goal is then out of reach.' },
  { id: 'missing', short: 'Missing values', title: 'Values the calculation still needs', intro: 'Only what your project does not say yet. Each has a proposed value you can change.' },
]

export function GoalPage({ site, mode, version, goal, saved, setGoal, save, go, say }: {
  site: Site; mode: Mode; version: Version; goal: Goal; saved: boolean; setGoal: (g: Goal) => void; save: () => void; go: (to: 'run') => void; say: (s: string) => void
}) {
  const [at, setAt] = useState(0)
  const p = { site, mode, version, goal, setGoal, say }
  const bad = goalRows(goal).some(r => r.on && !(version === 'first' && r.missingWhy) && !valid(r)) || goal.missing.some(r => !valid(r))
  const sentence = (
    <div className="rounded-card border border-border-2 bg-panel px-4 py-3" data-block="sentence">
      <p className="text-[11px] text-muted">Your goal in one sentence</p>
      <p aria-live="polite" className="mt-0.5 text-[15px] font-semibold leading-snug text-text">{goalSentence(site, goal, version)}</p>
    </div>
  )
  const saveRow = (
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" className={primary} disabled={saved || bad} onClick={save}>Save goal</button>
      <span role="status" className={`text-[12px] ${bad ? 'text-warn' : 'text-muted'}`}>{bad ? 'A ticked goal has no valid value yet.' : saved ? 'Saved. Guided and Expert show the same goal.' : 'Not saved yet.'}</span>
      <button type="button" className={`${link} ml-auto`} onClick={() => go('run')}>Go to Readiness and run ›</button>
    </div>
  )
  if (mode === 'expert') return (
    <div className="mx-auto flex max-w-[1180px] flex-col gap-3 px-4 pb-24 pt-3">
      {sentence}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        <div className="flex flex-col gap-3"><Section part={PARTS[0]}><Body part="minimise" {...p} /></Section><Section part={PARTS[1]}><Body part="reliability" {...p} /></Section></div>
        <div className="flex flex-col gap-3"><Section part={PARTS[2]}><Body part="sustain" {...p} /></Section><Section part={PARTS[3]}><Body part="limits" {...p} /></Section></div>
      </div>
      <Section part={PARTS[4]}><Body part="missing" {...p} /></Section>
      <div className="sticky bottom-14 rounded-card border border-border-2 bg-bg px-4 py-2.5">{saveRow}</div>
    </div>
  )
  const part = PARTS[at]
  return (
    <div className="mx-auto flex max-w-[760px] flex-col gap-4 px-4 pb-24 pt-4">
      <ol className="flex flex-wrap gap-1.5" aria-label="Parts of the goal">
        {PARTS.map((q, i) => (
          <li key={q.id}><button type="button" aria-current={i === at ? 'step' : undefined} onClick={() => setAt(i)}
            className={`rounded-control border px-2.5 py-1 text-[12px] ${i === at ? 'border-accent font-semibold text-text' : 'border-border text-muted hover:border-border-3'}`}>
            <span className="mr-1.5 font-mono text-[11px]">{i + 1}</span>{q.short}</button></li>))}
      </ol>
      <section aria-labelledby="part" className="flex flex-col gap-4 rounded-card border border-border bg-panel p-5">
        <header><h2 id="part" className="text-[17px] font-semibold text-text">{part.title}</h2><p className="mt-1 text-[12px] leading-relaxed text-muted">{part.intro}</p></header>
        <Body part={part.id} {...p} />
        <footer className="flex items-center justify-between border-t border-border/60 pt-3">
          <button type="button" className={btn} disabled={at === 0} onClick={() => setAt(at - 1)}>Back</button>
          {at < PARTS.length - 1 && <button type="button" className={saved ? primary : btn} onClick={() => setAt(at + 1)}>Next: {PARTS[at + 1].short.toLowerCase()}</button>}
        </footer>
      </section>
      {sentence}{saveRow}
    </div>
  )
}

const Section = ({ part, children }: { part: typeof PARTS[number]; children: ReactNode }) => (
  <section aria-labelledby={`p-${part.id}`} data-block={part.id} className="rounded-card border border-border bg-bg-2 px-4 py-3">
    <h3 id={`p-${part.id}`} className="text-h3 font-semibold text-text">{part.title}</h3>
    <p className="mb-2 mt-0.5 text-[11.5px] text-muted">{part.intro}</p>{children}
  </section>
)

const valid = (r: GoalRow) => r.value.trim() !== '' && Number.isFinite(Number(r.value)) && Number(r.value) >= 0

function Body({ site, part, mode, version, goal, setGoal, say }: { site: Site; part: Part; mode: Mode; version: Version; goal: Goal; setGoal: (g: Goal) => void; say: (s: string) => void }) {
  const patch = (key: 'sustain' | 'limits' | 'missing') => (id: string, change: Partial<GoalRow>) =>
    setGoal({ ...goal, [key]: goal[key].map(r => (r.id === id ? { ...r, ...change } : r)) })
  if (part === 'minimise') return (
    <fieldset className="m-0 flex flex-col gap-2 border-0 p-0"><legend className="sr-only">What is minimised</legend>
      {([['capex', 'Investment', 'What the upgrades cost to buy and build. The default.'], ['lifetime', 'Lifetime cost', 'Investment plus fuel, upkeep and replacements over the project’s life.']] as const).map(([id, name, text]) => (
        <label key={id} className={`flex cursor-pointer gap-3 rounded-control border bg-bg px-3 py-2.5 text-[12px] ${goal.minimise === id ? 'border-text' : 'border-border'}`}>
          <input type="radio" name="minimise" checked={goal.minimise === id} onChange={() => setGoal({ ...goal, minimise: id })} className="mt-0.5 accent-[var(--color-accent)]" />
          <span><span className="font-semibold text-text">{name}</span><span className="block text-muted">{text}</span></span>
        </label>))}
      <p className="text-[11.5px] leading-snug text-muted">The difference: a unit that is cheap to buy but dear to run wins on investment and can lose on lifetime cost.</p>
    </fieldset>
  )
  if (part === 'reliability') {
    const ready = (r: GoalRow) => version === 'full' || !r.missingWhy
    const later = goal.reliability.flatMap(x => x.rows).filter(r => !ready(r))
    const set = (id: string, change: Partial<GoalRow>) => setGoal({ ...goal, reliability: goal.reliability.map(x => ({ ...x, rows: x.rows.map(r => (r.id === id ? { ...r, ...change } : r)) })) })
    const years = site.periods.map(p => p.year)
    return (
      <div className="flex flex-col gap-3">
        <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px] text-text"><span>Site type: <span className="font-semibold">{site.siteType}</span> <span className="text-muted">· decides the proposed values</span></span>
          <button type="button" className={link} onClick={() => say('Opens Connection & grid, with a Back link to the goal.')}>Site type in Connection &amp; grid ›</button></p>
        {years.length > 1 && <p className="text-[12px] text-text">Each value has to hold in every period: {years.join(', ')}. There is no average over the years.</p>}
        {goal.reliability.map(x => (
          <fieldset key={x.title} className="m-0 flex flex-col gap-2 border-0 p-0">
            <legend className={goal.reliability.length > 1 || x.contract ? 'mb-1 text-[12px] font-semibold text-text' : 'sr-only'}>{x.title}</legend>
            {x.intro && <p className="text-[11.5px] text-muted">{x.intro}</p>}
            {x.contract && <p className="flex flex-wrap items-baseline gap-x-3 text-[12px] text-text"><span>Contract: <span className="font-mono">{x.contract}</span></span>
              <button type="button" className={link} onClick={() => say('Opens Commercial & parties, with a Back link to the goal.')}>Set in Commercial &amp; parties ›</button></p>}
            <Rows rows={x.rows.filter(ready)} set={set} tick />
          </fieldset>))}
        {site.counted.unit.startsWith('t') && (
          <label className="flex items-start gap-2.5 text-[12px] text-text"><input type="checkbox" checked={goal.fromStore} onChange={e => setGoal({ ...goal, fromStore: e.target.checked })} className="mt-0.5 accent-[var(--color-accent)]" />
            <span>What the store delivers during an outage counts as delivered.<span className="block text-[11.5px] text-muted">Off: every hour in which the plant makes too little counts, even if the store covers it.</span></span></label>)}
        {later.length > 0 && (
          <div className="rounded-control border border-dashed border-border-2 px-3 py-2">
            <p className="text-[12px] font-semibold text-text">Not yet available</p>
            <ul className="mt-1 flex flex-col gap-1 text-[11.5px] text-muted">{later.map(r => <li key={r.id}><span className="text-text">{r.label}.</span> {r.missingWhy}</li>)}</ul>
          </div>)}
        {site.noMeaning && <p className="text-[11.5px] text-muted">{site.noMeaning}</p>}
        {!goal.reliability.some(x => x.rows.some(r => r.on && ready(r))) && <p role="status" className="text-[12px] text-warn">No reliability goal is ticked, so the cheapest design adds nothing for outages.</p>}
      </div>)
  }
  if (part === 'sustain') return (
    <div className="flex flex-col gap-2">
      <p className="text-[12px] text-text">Campus: <span className="font-semibold">Example campus</span> <span className="text-muted">· a project with several campuses sets this for each one</span></p>
      <Rows rows={goal.sustain} set={patch('sustain')} tick />
      {!goal.sustain.some(r => r.on) && <p role="status" className="text-[12px] text-muted">No sustainability goal. The result still shows the CO₂ of each design.</p>}
    </div>)
  if (part === 'limits') return (
    <div className="flex flex-col gap-2">
      <Rows rows={[goal.limits[0]]} set={patch('limits')} tick />
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-control border border-border bg-bg px-3 py-2.5 text-[12px]">
        <span className="font-semibold text-text">Grid connection</span><span>{site.grid === 'absent' ? 'None: the site supplies itself.' : site.gridText.replace('a grid connection of ', '')}</span>
        <button type="button" className={link} onClick={() => say('Opens Connection & grid, with a Back link to the goal.')}>Set in Connection &amp; grid ›</button>
      </div>
    </div>)
  const open = goal.missing.filter(r => !r.typed && !r.kept).length
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3 text-[12px] text-text">
        <span role="status">{open ? `${open} of ${goal.missing.length} still use a proposed value.` : 'You have looked at every value.'}</span>
        {open > 0 && <button type="button" className={btn} onClick={() => setGoal({ ...goal, missing: goal.missing.map(r => (r.typed ? r : { ...r, kept: true })) })}>Keep all proposed values</button>}
      </div>
      <Rows rows={goal.missing} set={patch('missing')} grid={mode === 'expert'} />
      <div className="text-[10.5px]"><AssumedKey /></div>
    </div>)
}

function Rows({ rows, set, tick, grid }: { rows: GoalRow[]; set: (id: string, c: Partial<GoalRow>) => void; tick?: boolean; grid?: boolean }) {
  return (
    <ul className={grid ? 'grid gap-2 lg:grid-cols-2' : 'flex flex-col gap-2'}>
      {rows.map(r => {
        const active = !tick || r.on
        const err = active && !valid(r)
        return (
          <li key={r.id} className={`rounded-control border bg-bg px-3 py-2.5 text-[12px] ${tick && r.on ? 'border-text' : 'border-border'}`}>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              {tick ? <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 font-semibold text-text"><input type="checkbox" checked={r.on} onChange={e => set(r.id, { on: e.target.checked })} className="accent-[var(--color-accent)]" />{r.label}</label>
                : <span className="min-w-0 flex-1 font-semibold text-text">{r.label}</span>}
              {active && <span className="flex items-center gap-1.5">
                <span className="text-[11px] text-muted">{tick ? r.word ?? 'at most' : ''}</span>
                <input type="number" min={0} step="any" aria-label={`${r.label}, ${r.unit}`} aria-invalid={err || undefined} value={r.value}
                  onChange={e => set(r.id, { value: e.target.value, typed: true })} className="w-24 rounded-control border border-border-2 bg-bg px-2 py-1 text-right font-mono text-[12px] text-text" />
                <span className="w-[112px] text-[11px] text-muted">{r.unit}</span></span>}
            </div>
            {r.hint && <p className={`mt-0.5 text-[11.5px] leading-snug text-muted ${tick ? 'pl-[23px]' : ''}`}>{r.hint}</p>}
            {!active && <p className="mt-0.5 pl-[23px] text-[11px] text-muted">{r.source ? <>Proposed: <span className="font-mono text-text">{Number(r.value).toLocaleString('en')}</span> {r.unit} · {r.source}</> : r.typed ? <>Your value: <span className="font-mono text-text">{Number(r.value).toLocaleString('en')}</span> {r.unit}</> : NO_PROPOSAL}</p>}
            {active && (r.source || r.typed) && <p className={`mt-1 text-[10.5px] ${tick ? 'pl-[23px]' : ''}`}><AssumedChip source={r.source} typed={r.typed} confirmed={r.kept} /></p>}
            {active && !r.source && !r.typed && <p className={`mt-1 text-[11px] text-muted ${tick ? 'pl-[23px]' : ''}`}>{NO_PROPOSAL}</p>}
          </li>)
      })}
    </ul>
  )
}

/** Section 9: what a run takes, before it starts. */
export function RunPage({ site, version, goal, start, go }: { site: Site; version: Version; goal: Goal; start: (kind: 'full' | 'quick') => void; go: (to: 'goal') => void }) {
  const [kind, setKind] = useState<'full' | 'quick'>('full')
  const full = version === 'full'
  const options = [
    { id: 'full' as const, name: 'Full run', time: full ? 'about 6 h' : 'about 8 min', text: full ? 'Every hour of the year, and an AC load flow of each outage state. The only run that can validate a design.' : 'Baseline, cheapest upgrades and grid checks. It cannot validate a design yet: the load flow of the outage states is not part of it.' },
    ...(full ? [{ id: 'quick' as const, name: 'Quick estimate', time: 'about 4 min', text: 'One week of hours and no load flow of the outage states. Good for trying goals; never counts as validated.' }] : []),
  ]
  return (
    <div className="mx-auto flex max-w-[760px] flex-col gap-4 px-4 pb-24 pt-4">
      <section aria-labelledby="run" className="flex flex-col gap-4 rounded-card border border-border bg-panel p-5">
        <header><h2 id="run" className="text-[17px] font-semibold text-text">Run the integrated design</h2>
          <p className="mt-1 text-[12px] text-text"><span className="font-semibold">Goal: </span>{goalSentence(site, goal, version)} <button type="button" className={link} onClick={() => go('goal')}>Change the goal ›</button></p></header>
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0"><legend className="sr-only">Kind of run</legend>
          {options.map(o => (
            <label key={o.id} className={`flex cursor-pointer gap-3 rounded-control border bg-bg px-3 py-2.5 text-[12px] ${kind === o.id && options.length > 1 ? 'border-text' : 'border-border'}`}>
              {options.length > 1 && <input type="radio" name="kind" checked={kind === o.id} onChange={() => setKind(o.id)} className="mt-0.5 accent-[var(--color-accent)]" />}
              <span className="flex-1"><span className="flex justify-between gap-3"><span className="font-semibold text-text">{o.name}</span><span className="font-mono text-text">{o.time}</span></span><span className="mt-0.5 block leading-snug text-muted">{o.text}</span></span>
            </label>))}
        </fieldset>
        <p className="text-[11.5px] leading-snug text-muted">{full ? 'Times are estimates for this project on this computer. You can close the app during the run, cancel it, and resume it later from the last saved part.' : 'The time is an estimate for this project on this computer. You can cancel the run.'}</p>
        <div><button type="button" className={primary} onClick={() => start(kind)}>{kind === 'quick' ? 'Run quick estimate' : 'Run integrated design'}</button></div>
      </section>
    </div>
  )
}
