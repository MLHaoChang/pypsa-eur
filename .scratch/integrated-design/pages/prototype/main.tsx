// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. The question: what should the goal setup and the result page of the integrated
// design look like? State lives in memory; the hash only makes a view shareable, e.g.
//   #screen=result&state=running&site=hydrogen&mode=expert&theme=dark&version=full
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import './style.css'
import { STATES, covered, initialGoal, withGoal, type Goal, type RunState, type Version } from './data'
import { SITES, siteById } from './sites'
import { ResultPage, SummaryLine, btn, type Mode } from './result'
import { GoalPage, RunPage } from './goal'
import { ReportChapter } from './report'

type Screen = 'goal' | 'run' | 'result' | 'report'
interface View { screen: Screen; site: string; state: RunState; mode: Mode; theme: 'light' | 'dark'; version: Version; bar: string; part: string }
const START: View = { screen: 'result', site: 'dc', state: 'reached', mode: 'guided', theme: 'light', version: 'first', bar: '1', part: '' }
const fromHash = (): View => ({ ...START, ...Object.fromEntries(new URLSearchParams(location.hash.slice(1))) }) as View

const RAIL = ['Project & site', 'Carriers & processes', 'Connection & grid', 'Loads & demand', 'Assets & sizing', 'Time series & profiles', 'Commercial & parties', 'Scenarios & optimisation', 'Readiness and run', 'Results & reports']
const TABS: Record<Mode, string[]> = {
  guided: ['Summary', 'Integrated design', 'Capacity expansion', 'Reliability', 'Commercial & finance', 'Hand-off'],
  expert: ['Summary', 'Integrated design', 'Capacity expansion', 'AC power flow & grid', 'Control', 'Reliability', 'Commercial & finance', 'Hand-off'],
}

const statesOf = (v: View) => STATES.filter(s => (!s.only || s.only === v.version) && (!s.rule || siteById(v.site).rule) && (!s.example || siteById(v.site).example) && (s.id !== 'goal_reached' || siteById(v.site).complete))

function App() {
  const [v, setV] = useState<View>(fromHash)
  const plainSite = siteById(v.site), extra = v.state === 'validated' ? plainSite.example : STATES.find(s => s.id === v.state)?.complete ? plainSite.complete : undefined
  const site = extra ? { ...plainSite, ...extra, id: `${plainSite.id}_example` } : plainSite
  // Per site: the goal being typed, the saved one, and the one the last run used.
  const [goals, setGoals] = useState<Record<string, { typed?: Goal; saved: Goal; ran: Goal }>>({})
  const start = initialGoal(site), mine = goals[site.id] ?? { saved: start, ran: start }
  const setMine = (c: Partial<typeof mine>) => setGoals(o => ({ ...o, [site.id]: { ...mine, ...c } }))
  const [tab, setTab] = useState('Integrated design')
  const [note, setNote] = useState('')
  const set = (c: Partial<View>) => setV(o => {
    const n = { ...o, ...c }
    if (!statesOf(n).some(s => s.id === n.state)) n.state = 'reached'
    if (c.screen && c.part === undefined) n.part = ''
    return n
  })
  useEffect(() => {
    document.documentElement.dataset.theme = v.theme
    try { history.replaceState(null, '', `#${new URLSearchParams({ ...v })}`) } catch { /* a sandboxed frame has no history */ }
  }, [v])
  useEffect(() => { const f = () => setV(fromHash()); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }, [])
  useEffect(() => { if (!note) return; const t = setTimeout(() => setNote(''), 5000); return () => clearTimeout(t) }, [note])
  const go = (to: Screen | 'missing') => { setTab('Integrated design'); set(to === 'missing' ? { screen: 'goal', part: 'missing' } : { screen: to }) }
  const active = v.screen === 'result' || v.screen === 'report' ? 9 : v.screen === 'run' ? 8 : 7
  const states = statesOf(v)
  const shows = v.screen === 'report' ? 'report' : 'result'
  const step = (d: number) => set({ screen: shows, state: states[(states.findIndex(s => s.id === v.state) + d + states.length) % states.length].id })
  const hasResult = covered(site, v.version) && !['running', 'empty', 'no_goal'].includes(v.state), goalChanged = mine.saved !== mine.ran
  const run = withGoal(site, mine.ran), going = v.state === 'running' || v.state === 'running_old'
  const example = v.state === 'not_reached' && site.targets.some(t => t.tight !== t.limit) ? ' This state uses a stricter goal than the default, as an example.' : ''
  const strip = v.screen === 'result' || v.screen === 'report' ? site.figures + example : 'Proposed values on this page are examples; their sources are not checked.'
  const sel = 'rounded border border-white/30 bg-[#222] px-1.5 py-1 text-[11px] text-white'
  return (
    <div className="flex h-full flex-col bg-bg text-text">
      <header className="flex h-11 shrink-0 items-center gap-3 border-b border-border px-4 text-[12px]" style={{ background: 'var(--band-gradient)' }}>
        <span className="min-w-0 truncate"><span className="hidden text-muted sm:inline">Projects / </span><span className="font-semibold">Example campus</span><span className="text-muted"> · {site.label}</span></span>
        <div role="group" aria-label="Mode" className="ml-auto flex shrink-0 overflow-hidden rounded-control border border-border-2 bg-bg">
          {(['guided', 'expert'] as const).map(m => <button key={m} type="button" aria-pressed={v.mode === m} onClick={() => set({ mode: m })}
            className={`px-3 py-1 text-[11px] font-semibold ${v.mode === m ? 'bg-accent text-white' : 'text-text'}`}>{m === 'guided' ? 'Guided' : 'Expert'}</button>)}
        </div>
        <button type="button" onClick={() => set({ theme: v.theme === 'dark' ? 'light' : 'dark' })} className="shrink-0 whitespace-nowrap rounded-control border border-border-2 bg-bg px-2 py-1 text-[11px]">{v.theme === 'dark' ? 'Light theme' : 'Dark theme'}</button>
      </header>
      <p data-strip className="shrink-0 border-b border-border bg-panel-2 px-4 py-1.5 text-[11px] text-text"><span className="font-semibold">Prototype.</span> {strip}</p>
      <nav aria-label="Project sections, small screen" className="flex shrink-0 border-b border-border bg-nav text-[12px] md:hidden">{([['goal', 'Goal'], ['run', 'Run'], ['result', 'Result']] as const).map(([id, name]) => (
        <button key={id} type="button" aria-current={v.screen === id ? 'page' : undefined} onClick={() => go(id)} className={`flex-1 border-b-2 py-2 ${v.screen === id ? 'border-accent font-semibold text-text' : 'border-transparent text-muted'}`}>{name}</button>))}</nav>
      <div className="flex min-h-0 flex-1">
        <nav aria-label="Project sections" className="hidden w-[212px] shrink-0 overflow-y-auto border-r border-border bg-nav py-3 md:block">
          <ol className="flex flex-col text-[12px]">{RAIL.map((r, i) => {
            const to = i === 7 ? 'goal' : i === 8 ? 'run' : i === 9 ? 'result' : null
            const c = `flex w-full items-baseline gap-2.5 border-l-2 px-4 py-1.5 text-left ${i === active ? 'border-accent bg-nav-hover font-semibold text-text' : 'border-transparent text-muted'}`
            const inner = <><span className="w-4 text-right font-mono text-[10.5px]">{i + 1}</span>{r}</>
            return <li key={r}>{to ? <button type="button" aria-current={i === active ? 'page' : undefined} className={`${c} hover:text-text`} onClick={() => go(to)}>{inner}</button> : <span className={c}>{inner}</span>}</li>
          })}</ol>
        </nav>
        <main className="min-w-0 flex-1 overflow-y-auto">
          <div className="border-b border-border px-4 py-2.5" style={{ background: 'var(--panel-header-bg)' }}>
            <p className="text-[9px] font-semibold uppercase tracking-wider text-muted">{RAIL[active]}</p>
            <h1 className="text-h2 font-semibold">{v.screen === 'report' ? 'Reports: the chapter “Integrated design”' : v.screen === 'result' ? tab : v.screen === 'run' ? 'Readiness and run' : 'Goal'}</h1>
          </div>
          {v.screen === 'result' && <div className="flex overflow-x-auto border-b border-border px-2 text-[12px]" role="tablist" aria-label="Results">
            {TABS[v.mode].map(t => <button key={t} type="button" role="tab" aria-selected={t === tab} onClick={() => (t === 'Integrated design' || t === 'Summary' ? setTab(t) : setNote(`${t} is as it is today; not part of this prototype.`))}
              className={`whitespace-nowrap border-b-2 px-3 py-2 ${t === tab ? 'border-accent font-semibold text-text' : 'border-transparent text-muted'}`}>{t}</button>)}
          </div>}
          {v.screen === 'result' && going && covered(site, v.version) && <p className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-2 text-[11.5px] text-muted">In this prototype a run does not finish by itself.
            <button type="button" className={btn} onClick={() => set({ state: 'reached' })}>Show the finished run</button></p>}
          {v.screen === 'result' && tab === 'Summary' && <div className="flex flex-col gap-3 px-4 py-4"><SummaryLine site={run} version={v.version} state={v.state} open={() => setTab('Integrated design')} />
            <p className="text-[12px] text-muted">The rest of the Summary stays as it is today.</p></div>}
          {v.screen === 'result' && tab !== 'Summary' && <ResultPage key={`${site.id}${v.state}${v.version}${v.mode}`} {...v} site={run} goal={mine.ran} goalChanged={goalChanged} go={go} setState={state => set({ state })} say={setNote} />}
          {v.screen === 'report' && <ReportChapter site={run} version={v.version} state={v.state} goal={mine.ran} />}
          {v.screen === 'goal' && <GoalPage key={`${site.id}${v.part}`} {...v} site={site} goal={mine.typed ?? mine.saved} saved={!mine.typed} hasResult={hasResult} start={v.part === 'missing' ? 'missing' : undefined} setGoal={typed => setMine({ typed })} go={go} say={setNote}
            save={() => { setMine({ saved: mine.typed ?? mine.saved, typed: undefined }); if (hasResult) { set({ state: 'stale' }); setNote('Goal saved. The last result is now out of date.') } else setNote('Goal saved.') }} />}
          {v.screen === 'run' && <RunPage {...v} site={site} goal={mine.saved} unsaved={!!mine.typed} go={go} start={k => { setMine({ ran: mine.saved }); set({ screen: 'result', state: k === 'quick' ? 'quick' : hasResult ? 'running_old' : 'running' }) }} />}
        </main>
      </div>
      <div role="status" className="pointer-events-none fixed inset-x-0 bottom-16 z-20 flex justify-center">{note && <span className="rounded-control border border-border-2 bg-bg px-3 py-2 text-[12px] shadow-lg">{note}</span>}</div>
      {v.bar === '1' && (
        <div aria-label="Prototype controls" role="group" className="fixed bottom-3 left-1/2 z-30 flex w-max max-w-[96vw] -translate-x-1/2 flex-wrap items-center justify-center gap-2 rounded-2xl bg-[#222] px-4 py-2 text-[11px] text-white shadow-lg">
          <span className="whitespace-nowrap font-semibold">Prototype</span>
          <button type="button" aria-label="Previous state" onClick={() => step(-1)}><ChevronLeft size={16} /></button>
          <select aria-label="Result state" className={sel} value={v.state} onChange={e => set({ screen: shows, state: e.target.value as RunState })}>{states.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
          <button type="button" aria-label="Next state" onClick={() => step(1)}><ChevronRight size={16} /></button>
          <button type="button" aria-pressed={v.screen === 'report'} className="whitespace-nowrap rounded border border-white/30 px-2 py-1" onClick={() => set({ screen: v.screen === 'report' ? 'result' : 'report' })}>{v.screen === 'report' ? 'Back to the page' : 'Show the report part'}</button>
          <select aria-label="Version" className={sel} value={v.version} onChange={e => set({ version: e.target.value as Version })}><option value="first">First version</option><option value="full">Full version</option></select>
          <select aria-label="Site type" className={sel} value={v.site} onChange={e => set({ site: e.target.value })}>{SITES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
        </div>)}
    </div>
  )
}
createRoot(document.getElementById('root') as HTMLElement).render(<App />)
