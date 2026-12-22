// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE, throwaway. The question: what should the goal setup and the result page of the integrated
// design look like? State lives in memory; the hash only makes a view shareable, e.g.
//   #screen=result&state=running&site=hydrogen&mode=expert&theme=dark&version=full
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import './style.css'
import { STATES, initialGoal, type Goal, type RunState, type Version } from './data'
import { SITES, siteById } from './sites'
import { ResultPage, type Mode } from './result'
import { GoalPage, RunPage } from './goal'

type Screen = 'goal' | 'run' | 'result'
interface View { screen: Screen; site: string; state: RunState; mode: Mode; theme: 'light' | 'dark'; version: Version; bar: string }
const START: View = { screen: 'result', site: 'dc', state: 'reached', mode: 'guided', theme: 'light', version: 'first', bar: '1' }
const fromHash = (): View => ({ ...START, ...Object.fromEntries(new URLSearchParams(location.hash.slice(1))) }) as View

const RAIL = ['Project & site', 'Carriers & processes', 'Connection & grid', 'Loads & demand', 'Assets & sizing', 'Time series & profiles', 'Commercial & parties', 'Scenarios & optimisation', 'Readiness and run', 'Results & reports']
const TABS: Record<Mode, string[]> = {
  guided: ['Summary', 'Integrated design', 'Capacity expansion', 'Reliability', 'Commercial & finance', 'Hand-off'],
  expert: ['Summary', 'Integrated design', 'Capacity expansion', 'AC power flow & grid', 'Control', 'Reliability', 'Commercial & finance', 'Hand-off'],
}

function App() {
  const [v, setV] = useState<View>(fromHash)
  const site = siteById(v.site)
  const [goals, setGoals] = useState<Record<string, Goal>>({})
  const goal = goals[site.id] ?? initialGoal(site)
  const [saved, setSaved] = useState(true)
  const [note, setNote] = useState('')
  const set = (c: Partial<View>) => setV(o => {
    const n = { ...o, ...c }
    if (STATES.find(s => s.id === n.state)?.only === 'full' && n.version === 'first') n.state = 'reached'
    return n
  })
  useEffect(() => {
    document.documentElement.dataset.theme = v.theme
    try { history.replaceState(null, '', `#${new URLSearchParams({ ...v })}`) } catch { /* a sandboxed frame has no history */ }
  }, [v])
  useEffect(() => { const f = () => setV(fromHash()); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }, [])
  useEffect(() => { if (!note) return; const t = setTimeout(() => setNote(''), 5000); return () => clearTimeout(t) }, [note])
  const go = (screen: Screen) => set({ screen })
  const active = v.screen === 'result' ? 9 : v.screen === 'run' ? 8 : 7
  const states = STATES.filter(s => !s.only || s.only === v.version)
  const step = (d: number) => set({ screen: 'result', state: states[(states.findIndex(s => s.id === v.state) + d + states.length) % states.length].id })
  const hasResult = ['reached', 'validated', 'undecided', 'check_fails', 'not_reached', 'quick'].includes(v.state)
  const sel = 'rounded border border-white/30 bg-[#222] px-1.5 py-1 text-[11px] text-white'
  return (
    <div className="flex h-full flex-col bg-bg text-text">
      <header className="flex h-11 shrink-0 items-center gap-3 border-b border-border px-4 text-[12px]" style={{ background: 'var(--band-gradient)' }}>
        <span className="text-muted">Projects /</span><span className="font-semibold">Example campus</span><span className="text-muted">· {site.label}</span>
        <span className="hidden rounded-control border border-border-2 bg-bg px-2 py-0.5 text-[11px] text-muted sm:inline">Prototype · every figure is invented</span>
        <div role="group" aria-label="Mode" className="ml-auto flex overflow-hidden rounded-control border border-border-2 bg-bg">
          {(['guided', 'expert'] as const).map(m => <button key={m} type="button" aria-pressed={v.mode === m} onClick={() => set({ mode: m })}
            className={`px-3 py-1 text-[11px] font-semibold ${v.mode === m ? 'bg-accent text-white' : 'text-text'}`}>{m === 'guided' ? 'Guided' : 'Expert'}</button>)}
        </div>
        <button type="button" onClick={() => set({ theme: v.theme === 'dark' ? 'light' : 'dark' })} className="rounded-control border border-border-2 bg-bg px-2 py-1 text-[11px]">{v.theme === 'dark' ? 'Light theme' : 'Dark theme'}</button>
      </header>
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
            <h1 className="text-h2 font-semibold">{v.screen === 'result' ? 'Integrated design' : v.screen === 'run' ? 'Readiness and run' : 'Goal'}</h1>
          </div>
          {v.screen === 'result' && <div className="flex overflow-x-auto border-b border-border px-2 text-[12px]" role="tablist" aria-label="Results">
            {TABS[v.mode].map(t => <button key={t} type="button" role="tab" aria-selected={t === 'Integrated design'} onClick={() => t !== 'Integrated design' && setNote(`${t} is as it is today; not part of this prototype.`)}
              className={`whitespace-nowrap border-b-2 px-3 py-2 ${t === 'Integrated design' ? 'border-accent font-semibold text-text' : 'border-transparent text-muted'}`}>{t}</button>)}
          </div>}
          {v.screen === 'result' && <ResultPage key={`${site.id}${v.state}${v.version}${v.mode}`} {...v} site={site} goal={goal} go={go} setState={state => set({ state })} say={setNote} />}
          {v.screen === 'goal' && <GoalPage key={site.id} {...v} site={site} goal={goal} saved={saved} setGoal={g => { setGoals(o => ({ ...o, [site.id]: g })); setSaved(false) }} go={go} say={setNote}
            save={() => { setSaved(true); if (hasResult) { set({ state: 'stale' }); setNote('Goal saved. The last result is now out of date.') } }} />}
          {v.screen === 'run' && <RunPage {...v} site={site} goal={goal} go={go} start={k => set({ screen: 'result', state: k === 'quick' ? 'quick' : 'running' })} />}
        </main>
      </div>
      <div role="status" className="pointer-events-none fixed inset-x-0 bottom-16 z-20 flex justify-center">{note && <span className="rounded-control border border-border-2 bg-bg px-3 py-2 text-[12px] shadow-lg">{note}</span>}</div>
      {v.bar === '1' && (
        <div aria-label="Prototype controls" role="group" className="fixed bottom-3 left-1/2 z-30 flex max-w-[96vw] -translate-x-1/2 items-center gap-2 overflow-x-auto rounded-full bg-[#222] px-4 py-2 text-[11px] text-white shadow-lg">
          <span className="whitespace-nowrap font-semibold">Prototype</span>
          <button type="button" aria-label="Previous state" onClick={() => step(-1)}><ChevronLeft size={16} /></button>
          <select aria-label="Result state" className={sel} value={v.state} onChange={e => set({ screen: 'result', state: e.target.value as RunState })}>{states.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
          <button type="button" aria-label="Next state" onClick={() => step(1)}><ChevronRight size={16} /></button>
          <select aria-label="Version" className={sel} value={v.version} onChange={e => set({ version: e.target.value as Version })}><option value="first">First version</option><option value="full">Full version</option></select>
          <select aria-label="Site type" className={sel} value={site.id} onChange={e => set({ site: e.target.value })}>{SITES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
        </div>)}
    </div>
  )
}
createRoot(document.getElementById('root') as HTMLElement).render(<App />)
