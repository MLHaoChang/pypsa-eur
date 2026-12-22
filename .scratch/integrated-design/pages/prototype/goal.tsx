// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. Screen A, the goal: one stored goal, five parts. Guided shows one part at a
// time, Expert all of them on one screen. Then the run choice of section 9.
import { useEffect, useState, type ReactNode } from 'react'
import { AssumedChip, AssumedKey } from '@app/components/AssumedChip'
import { MARK, NOT_COVERED, NO_PROPOSAL, contained, covered, goalRows, goalSentence, type Goal, type GoalRow, type Site, type Version } from './data'
import { btn, link, primary, type Mode } from './result'

type Part = 'minimise' | 'reliability' | 'sustain' | 'limits' | 'missing'
const PARTS: { id: Part; title: string; short: string; intro: string }[] = [
  { id: 'minimise', short: 'Cost', title: 'What should be as low as possible?', intro: 'The design is the cheapest one that meets every goal you set next.' },
  { id: 'reliability', short: 'Reliability', title: 'How reliable must the site be?', intro: 'Tick one or more. The design has to meet all of them.' },
  { id: 'sustain', short: 'Sustainability', title: 'Is there a sustainability goal?', intro: 'Leave all of them off if the campus has none.' },
  { id: 'limits', short: 'Limits', title: 'Are there other limits?', intro: 'The design stays within them, even if the reliability goal is then out of reach.' },
  { id: 'missing', short: 'Missing values', title: 'Values the calculation still needs', intro: 'Only what your project does not say yet. Where there is a source, a value is proposed.' },
]

export function GoalPage({ site, mode, version, goal, saved, hasResult, start, setGoal, save, go, say }: {
  site: Site; mode: Mode; version: Version; goal: Goal; saved: boolean; hasResult: boolean; start?: Part; setGoal: (g: Goal) => void; save: () => void; go: (to: 'run') => void; say: (s: string) => void
}) {
  const [at, setAt] = useState(Math.max(PARTS.findIndex(q => q.id === start), 0))
  useEffect(() => { if (start && mode === 'expert') document.getElementById(`p-${start}`)?.scrollIntoView({ block: 'start' }) }, [start, mode])
  const p = { site, mode, version, goal, setGoal, say }
  // A value still missing never blocks; one that was typed wrong does.
  const bad = [...goalRows(goal).filter(r => r.on && !(version === 'first' && r.missingWhy)), ...goal.reliability.flatMap(x => (x.makeUp ? [x.makeUp] : [])), ...goal.missing.filter(r => r.value.trim() !== '')].find(r => !valid(r))
  const sentence = (
    <div className="rounded-card border border-border-2 bg-panel px-4 py-3" data-block="sentence">
      <p className="text-[11px] text-muted">Your goal in one sentence</p>
      <p aria-live="polite" className="mt-0.5 text-[15px] font-semibold leading-snug text-text">{goalSentence(site, goal, version)}</p>
    </div>
  )
  const saveRow = (
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" className={primary} disabled={saved || !!bad} aria-describedby="save-why" onClick={save}>Save goal</button>
      <span role="status" id="save-why" className={`min-w-0 text-[12px] ${bad ? 'text-warn' : 'text-muted'}`}>{bad ? `Cannot be saved: “${bad.label}” ${wrong(bad)}` : saved ? 'Nothing new to save. Guided and Expert show the same goal.' : `Not saved yet.${hasResult ? ' Saving makes the last result out of date.' : ''}`}</span>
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

/** Why a value cannot stand, or null. */
const wrong = (r: GoalRow) => (r.value.trim() === '' ? 'has no value yet.' : !(Number(r.value) >= 0) ? 'needs a number of 0 or more.' : r.unit.startsWith('%') && Number(r.value) > 100 ? 'cannot be more than 100 %.' : null)
const valid = (r: GoalRow) => !wrong(r)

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
            <legend className={goal.reliability.length > 1 || x.reference ? 'mb-1 text-[12px] font-semibold text-text' : 'sr-only'}>{x.title}</legend>
            {x.intro && <p className="text-[11.5px] text-muted">{x.intro}</p>}
            {x.reference && <p className="flex flex-wrap items-baseline gap-x-3 text-[12px] text-text"><span>{x.reference.text}</span>
              {x.reference.set && <button type="button" className={link} onClick={() => say(`Opens ${x.reference?.set}, with a Back link to the goal.`)}>Set in {x.reference.set} ›</button>}</p>}
            <Rows rows={x.rows.filter(ready)} set={set} say={say} tick within={r => { const w = goal.reliability.flatMap(g => g.rows).find(q => q.id === r.within); return w?.on && valid(w) && valid(r) && contained(Number(w.value), Number(r.value)) ? w : undefined }} />
            {x.makeUp && <Rows rows={[x.makeUp]} say={say} set={(_id, change) => setGoal({ ...goal, reliability: goal.reliability.map(g => (g === x ? { ...g, makeUp: { ...(g.makeUp as GoalRow), ...change } } : g)) })} />}
          </fieldset>))}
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
      <Rows rows={goal.sustain} set={patch('sustain')} say={say} tick none={OWN} />
      {!goal.sustain.some(r => r.on) && <p role="status" className="text-[12px] text-muted">No sustainability goal. The result still shows the CO₂ of each design.</p>}
    </div>)
  if (part === 'limits') return (
    <div className="flex flex-col gap-2">
      <Rows rows={goal.limits} set={patch('limits')} say={say} tick none={OWN} />
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-control border border-border bg-bg px-3 py-2.5 text-[12px]">
        <span className="font-semibold text-text">Grid connection</span><span>{site.grid === 'absent' ? 'None: the site supplies itself.' : site.gridText.replace('a grid connection of ', '')}</span>
        <button type="button" className={link} onClick={() => say('Opens Connection & grid, with a Back link to the goal.')}>Set in Connection &amp; grid ›</button>
      </div>
    </div>)
  const proposed = (r: GoalRow) => !!r.source && !r.typed && !r.kept, open = goal.missing.filter(proposed).length, empty = goal.missing.filter(r => r.value.trim() === '').length
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3 text-[12px] text-text">
        <span role="status">{open ? `${open} of ${goal.missing.length} still use a proposed value.` : 'No proposed value is left to confirm.'}{empty ? ` ${empty} ${empty === 1 ? 'has' : 'have'} no value yet: the run goes ahead and names ${empty === 1 ? 'it' : 'them'} in the result.` : ''}</span>
        {open > 0 && <button type="button" className={btn} onClick={() => setGoal({ ...goal, missing: goal.missing.map(r => (proposed(r) ? { ...r, kept: true } : r)) })}>Confirm all proposed values</button>}
      </div>
      <Rows rows={goal.missing} set={patch('missing')} say={say} none="No proposal: no source found. Type your own value." grid={mode === 'expert'} />
      <div className="text-[10.5px]"><AssumedKey /><p className="mt-0.5 text-muted">Confirmed: the result still lists it as assumed.</p></div>
    </div>)
}

const OWN = 'No proposal: this is your own choice.'
function Rows({ rows, set, say, tick, grid, within, none = NO_PROPOSAL }: { rows: GoalRow[]; set: (id: string, c: Partial<GoalRow>) => void; say: (s: string) => void; tick?: boolean; grid?: boolean; within?: (r: GoalRow) => GoalRow | undefined; none?: string }) {
  return (
    <ul className={grid ? 'grid gap-2 lg:grid-cols-2' : 'flex flex-col gap-2'}>
      {rows.map(r => {
        if (r.home) return (
          <li key={r.id} className="rounded-control border border-border bg-bg px-3 py-2.5 text-[12px]">
            <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1"><span className="font-semibold text-text">{r.label}</span><span className="text-muted">{r.value ? `${r.value} ${r.unit}` : 'not set'}</span>
              <button type="button" className={link} onClick={() => say(`Opens ${r.home}, with a Back link to the goal.`)}>Set in {r.home} ›</button></p>
            <p className="mt-0.5 text-[11.5px] leading-snug text-muted">{r.hint}</p>
          </li>)
        const active = !tick || r.on, part = active ? within?.(r) : undefined
        // A value the project does not say yet may stay empty: the run names it.
        const err = active && !valid(r) && (tick || r.value.trim() !== '')
        return (
          <li key={r.id} className={`rounded-control border bg-bg px-3 py-2.5 text-[12px] ${tick && r.on ? 'border-text' : 'border-border'}`}>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              {tick ? <label className="flex min-w-[10rem] flex-1 cursor-pointer items-center gap-2.5 font-semibold text-text"><input type="checkbox" checked={r.on} onChange={e => set(r.id, { on: e.target.checked })} className="accent-[var(--color-accent)]" />{r.label}</label>
                : <span className="min-w-[10rem] flex-1 font-semibold text-text">{r.label}</span>}
              {active && <span className="flex items-center gap-1.5">
                <span className="text-[11px] text-muted">{tick ? r.word ?? 'at most' : ''}</span>
                <input type="number" min={0} step="any" aria-label={`${r.label}, ${r.unit}`} aria-invalid={err || undefined} value={r.value}
                  onChange={e => set(r.id, { value: e.target.value, typed: true })} className="w-24 rounded-control border border-border-2 bg-bg px-2 py-1 text-right font-mono text-[12px] text-text" />
                <span className="w-[112px] text-[11px] text-muted">{r.unit}</span></span>}
            </div>
            {r.hint && <p className={`mt-0.5 text-[11.5px] leading-snug text-muted ${tick ? 'pl-[23px]' : ''}`}>{r.hint}</p>}
            {!active && <p className="mt-0.5 pl-[23px] text-[11px] text-muted">{r.source ? <>Proposed: <span className="font-mono text-text">{Number(r.value).toLocaleString('en')}</span> {r.unit} · {r.source}</> : r.typed ? <>Your value: <span className="font-mono text-text">{Number(r.value).toLocaleString('en')}</span> {r.unit}</> : none}</p>}
            {part && <p className="mt-0.5 pl-[23px] text-[11.5px] leading-snug text-text">Asks for nothing more: these hours are part of “{part.label}”, which already has to stay within {part.value} {part.unit}.</p>}
            {err && r.value.trim() !== '' && <p className={`mt-0.5 text-[11.5px] text-warn ${tick ? 'pl-[23px]' : ''}`}>{r.label} {wrong(r)}</p>}
            {active && r.value.trim() !== '' && (r.source || r.typed) && <p className={`mt-1 text-[10.5px] ${tick ? 'pl-[23px]' : ''}`}><AssumedChip source={r.source} typed={r.typed} confirmed={r.kept} /></p>}
            {active && !r.source && !r.typed && <p className={`mt-1 text-[11px] text-muted ${tick ? 'pl-[23px]' : ''}`}>{none}</p>}
          </li>)
      })}
    </ul>
  )
}

const lead = (gap: string) => { const x = gap.split('. ')[0]; return `${x[0].toLowerCase()}${x.slice(1)}.` }
/** Section 9: what a run takes, before it starts. */
export function RunPage({ site, version, goal, unsaved, start, go }: { site: Site; version: Version; goal: Goal; unsaved: boolean; start: (kind: 'full' | 'quick') => void; go: (to: 'goal') => void }) {
  const [kind, setKind] = useState<'full' | 'quick'>('full')
  const full = version === 'full'
  const options = [
    { id: 'full' as const, name: 'Full run', time: full ? 'about 6 h' : 'about 8 min', text: full ? `Every hour the project models, and an AC load flow of each outage state. Only this run can end as “${MARK.word}”.${site.time.gap ? ` This project cannot yet: ${lead(site.time.gap)}` : ''}` : `Baseline, cheapest upgrades and grid checks. It cannot end as “${MARK.word}” yet: the load flow of the outage states is not part of it.` },
    ...(full ? [{ id: 'quick' as const, name: 'Quick estimate', time: 'about 4 min', text: `Fewer draws and no load flow of the outage states. Good for trying goals; never counts as “${MARK.word}”.` }] : []),
  ]
  if (!covered(site, version)) return <div className="mx-auto max-w-[760px] px-4 pb-24 pt-4"><p data-block="not-covered" className="rounded-card border border-border bg-panel px-4 py-3 text-[13px] text-text">{NOT_COVERED}</p></div>
  return (
    <div className="mx-auto flex max-w-[760px] flex-col gap-4 px-4 pb-24 pt-4">
      <section aria-labelledby="run" className="flex flex-col gap-4 rounded-card border border-border bg-panel p-5">
        <header><h2 id="run" className="text-[17px] font-semibold text-text">Run the integrated design</h2>
          <p className="mt-1 text-[12px] text-text"><span className="font-semibold">Goal: </span>{goalSentence(site, goal, version)} <button type="button" className={link} onClick={() => go('goal')}>Change the goal ›</button></p>
          {unsaved && <p role="status" className="mt-1 text-[12px] text-warn">The goal page has changes that are not saved. This run would use the saved goal above.</p>}</header>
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
