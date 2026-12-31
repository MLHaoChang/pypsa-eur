// The goal of an integrated design: one stored goal in five parts. Guided shows one part at a time, Expert all of them
// on one screen. The rows, the goal's sentence and what is wrong with a value come from the backend (`goal_page.py`), also
// while the user types: this page holds what was changed, asks for the page with it, and stores the change the backend
// names. What was typed stays when the page is left (`designGoalStore`).
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import {
  designGoalKey, integratedDesignApi,
  type DesignGoalEdits, type GoalGroup, type GoalPage, type GoalPart, type GoalPlaceId, type GoalSource, type GoalTarget,
} from '../../api/integratedDesign'
import { formatApiDetail } from '../../api/client'
import { simulationApi } from '../../api/simulation'
import type { SolverConfig } from '../../api/types'
import { AssumedChip, AssumedKey } from '../../components/AssumedChip'
import { Btn } from '../../components/PageKit'
import { siteTypeLabel } from '../../components/reliabilityGoal/SiteTypeSelect'
import { useIntegratedDesign } from '../../hooks/useIntegratedDesign'
import { useProjectFlow } from '../../hooks/useProjectFlow'
import { invalidateReliabilityGoal } from '../../hooks/useReliabilityGoal'
import { openCfeTarget, openSectionInExpert, withReturnFrom } from '../../layout/flowNavigation'
import { NO_EDITS, noEdits as none, typedIn, useDesignGoalStore } from '../../store/designGoalStore'
import { useUIStore } from '../../store/uiStore'
import { openSection } from '../results/IntegratedDesignTab'
import { AssumptionsCard, assumedItems } from './AssumptionsCard'

export const GOAL_BACK = 'Goal'
export const GOAL_READ_FAILED = 'The goal could not be read.'
export const GOAL_CHECK_FAILED = 'The change could not be checked, so it cannot be saved yet.'
export const GOAL_CHECKING = 'Checking what you typed…'
export const GOAL_PROPOSED = 'Nothing new to save: the proposed goal counts as it stands.'
export const GOAL_OWN = 'Nothing new to save: your goal counts as it stands.'
export const GOAL_SAVE_FAILED = 'The goal was not saved. Try again.'
/** The page was left with changes that are not saved. */
export const GOAL_KEPT = 'The goal of the integrated design has changes that are not saved. They stay there until you save or undo them.'
/** How long the page waits after a key before it asks the backend. */
export const CHECK_AFTER_MS = 250

type Part = 'minimise' | GoalPart | 'missing'
const PARTS: { id: Part; short: string; title: string; intro: string }[] = [
  { id: 'minimise', short: 'Cost', title: 'What should be as low as possible?', intro: 'The design is the cheapest one that meets every goal you set next.' },
  { id: 'reliability', short: 'Reliability', title: 'How reliable must the site be?', intro: 'Tick one or more. The design has to meet all of them.' },
  { id: 'sustainability', short: 'Sustainability', title: 'Is there a sustainability goal?', intro: 'Leave it off if the site has none.' },
  { id: 'limits', short: 'Limits', title: 'Are there other limits?', intro: 'The design stays within them, even if the reliability goal is then out of reach.' },
  { id: 'missing', short: 'Assumed values', title: 'Which values are still assumed?', intro: 'Values your project does not state itself. Keep them or type your own. The result still names a kept value as assumed.' },
]

const link = 'text-[11px] text-link underline underline-offset-2'
const note = 'text-[11.5px] leading-snug text-muted'

/** The part that shows the row or the days with this id. */
const partOf = (page: GoalPage, id: string | null) =>
  page.groups.find(g => g.make_up?.id === id || g.rows.some(r => r.id === id))?.part
const wrongIn = (page: GoalPage, part: Part) =>
  page.groups.some(g => g.part === part && (!!g.make_up?.problem || g.rows.some(r => r.on && r.problem)))

/** Only the settings themselves have a CO₂ price, a renewable share or a budget, and those are in Expert. */
const OPEN: Record<GoalPlaceId, () => void> = {
  solver: () => withReturnFrom(() => openSectionInExpert('scenarios'), GOAL_BACK),
  cfe: openCfeTarget,
  connection: () => openSection('connection', GOAL_BACK),
}

/** A button that goes away when it is used hands the focus to a heading, so that the keyboard stays on the page. */
const focusOn = (part: string) => document.getElementById(`integrated-goal-${part}`)?.focus()

type Edit = (change: DesignGoalEdits) => void

/** Nothing can be changed: a read-only project, or a save on its way. Links stay usable. */
const Locked = createContext(false)

export function IntegratedGoal() {
  const project = useUIStore(s => s.currentProject)
  // What was typed for one project is never shown or saved in another.
  return project ? <GoalOf key={project} project={project} /> : null
}

/** The backend's own reason, where it refuses to answer for now (409); anything else has the page's own sentence. */
const refusal = (error: unknown): string | null => {
  const r = (error as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
  return r?.status === 409 ? formatApiDetail(r.data?.detail, GOAL_READ_FAILED) : null
}

function GoalOf({ project }: { project: string }) {
  const mode = useUIStore(s => s.uiMode)
  const readOnly = useUIStore(s => s.readOnly)
  const qc = useQueryClient()
  const edits = useDesignGoalStore(s => typedIn(s, project) ?? NO_EDITS)
  const change = useDesignGoalStore(s => s.setEdits)
  const setEdits = useCallback((to: (old: DesignGoalEdits) => DesignGoalEdits) => change(project, to), [change, project])
  const [asked, setAsked] = useState(edits)
  useEffect(() => {
    const t = setTimeout(() => setAsked(edits), none(edits) ? 0 : CHECK_AFTER_MS)
    return () => clearTimeout(t)
  }, [edits])
  // Counts how often the changes were saved or undone: an answer about earlier ones is not shown for new ones.
  const [round, setRound] = useState(0)
  const clear = () => { setEdits(() => NO_EDITS); setAsked(NO_EDITS); setRound(n => n + 1) }

  const key = designGoalKey(project)
  const stored = useQuery({ queryKey: key, queryFn: () => integratedDesignApi.goal(project), retry: false })
  const clean = none(edits)
  const checked = useQuery({
    queryKey: [...key, 'check', asked, round], queryFn: () => integratedDesignApi.checkGoal(project, asked),
    enabled: !none(asked), retry: false, gcTime: 0,
    // While the next answer is on its way the last one stays, so that nothing jumps at each key.
    placeholderData: (last, of) => (of?.queryKey.at(-1) === round ? last : undefined),
  })
  const page = clean ? stored.data : checked.data ?? stored.data
  // The answer on screen is about exactly what is typed now.
  const settled = clean || (asked === edits && checked.isSuccess && !checked.isPlaceholderData)
  const hasResult = !!useIntegratedDesign().data?.answer

  const save = useMutation({
    mutationFn: (patch: Record<string, unknown>) => simulationApi.updateSolverConfig(patch as Partial<SolverConfig>),
    onSuccess: () => {
      // The page as it was saved, until it is read again.
      qc.setQueryData(key, (old: GoalPage | undefined) => (page ? { ...page, stored: true, changed: false, patch: null } : old))
      clear()
      invalidateReliabilityGoal(qc, project)
    },
  })
  const saving = useRef(false)
  useEffect(() => { saving.current = save.isPending })
  useEffect(() => () => {
    if (!saving.current && typedIn(useDesignGoalStore.getState(), project)) toast(GOAL_KEPT, { icon: 'ℹ️' })
  }, [project])
  // A goal that cannot be read shows no target: the link that asked for one is not kept for a later visit.
  const unread = !page && stored.isError
  useEffect(() => { if (unread) useDesignGoalStore.getState().ask(null) }, [unread])
  const edit: Edit = change => {
    save.reset()
    setEdits(old => ({
      ...old, ...change,
      rows: { ...old.rows, ...Object.fromEntries(Object.entries(change.rows ?? {}).map(([id, x]) => [id, { ...old.rows?.[id], ...x }])) },
      make_up: { ...old.make_up, ...change.make_up && Object.fromEntries(Object.entries(change.make_up).map(([id, x]) => [id, { ...old.make_up?.[id], ...x }])) },
    }))
  }

  if (!page) {
    if (!stored.isError) return <p role="status" className="text-[12px] text-muted">Reading the goal…</p>
    return (
      <p role="status" className="flex flex-wrap items-center gap-2 text-[12px] text-warn">
        {refusal(stored.error) ?? GOAL_READ_FAILED} <Btn onClick={() => void stored.refetch()}>Read it again</Btn>
      </p>
    )
  }
  const failed = !clean && asked === edits && checked.isError
  const wrong = settled && !readOnly && !save.isError && page.problem
  const ticked = page.groups.flatMap(g => g.rows.filter(r => r.on))
  const own = ticked.every(r => r.source?.typed || r.source?.confirmed)
  const why = readOnly ? 'This project is read-only.'
    : save.isError ? GOAL_SAVE_FAILED
      : failed ? [refusal(checked.error), GOAL_CHECK_FAILED].filter(Boolean).join(' ')
        : !settled ? GOAL_CHECKING : page.problem ? `Cannot be saved: ${page.problem.text}`
          : !page.changed ? (save.isSuccess ? 'Saved.' : page.stored || !ticked.length ? 'Nothing new to save.' : own ? GOAL_OWN : GOAL_PROPOSED)
            : `Not saved yet.${hasResult ? ' Saving makes the last result out of date.' : ''}`
  return (
    <IntegratedGoalView page={page} mode={mode} edits={edits} edit={edit} disabled={readOnly || save.isPending}
      foot={show => {
        const part = wrong && partOf(page, wrong.id)
        return <div className="flex flex-wrap items-center gap-3">
          <Btn variant="primary" aria-describedby="integrated-goal-why"
            disabled={readOnly || !settled || !page.patch || save.isPending} onClick={() => page.patch && save.mutate(page.patch)}>
            {save.isPending ? 'Saving…' : 'Save goal'}
          </Btn>
          {!clean && !readOnly && <Btn disabled={save.isPending} onClick={() => { save.reset(); clear(); focusOn('sentence') }}>Undo changes</Btn>}
          <span role="status" id="integrated-goal-why" className={`min-w-0 flex-1 text-[12px] ${(settled && page.problem) || failed || save.isError ? 'text-warn' : 'text-muted'}`}>
            {part ? <button type="button" className="text-left underline underline-offset-2" onClick={() => show(part)}>{why}</button> : why}
          </span>
          {failed && <Btn onClick={() => void checked.refetch()}>Check again</Btn>}
          <button type="button" className={link} onClick={() => openSection('readiness', GOAL_BACK)}>Go to Readiness and run ›</button>
        </div>
      }} />
  )
}

export function IntegratedGoalView({ page, mode, edits = {}, edit = () => {}, disabled = false, foot }: {
  page: GoalPage
  mode: 'guided' | 'expert'
  /** What was typed: an input shows it at once, the rest of the page follows the backend. */
  edits?: DesignGoalEdits
  edit?: Edit
  disabled?: boolean
  /** What stands below, with a way to bring a part on screen. */
  foot?: (show: (part: Part) => void) => ReactNode
}) {
  const [at, setAt] = useState(0)
  const moved = useRef(false)
  const go = (to: number) => { moved.current = true; setAt(to) }
  useEffect(() => { if (moved.current) focusOn(PARTS[at].id) }, [at])
  const show = (part: Part) => {
    const to = PARTS.findIndex(p => p.id === part)
    if (mode === 'guided' && to !== at) go(to)
    else focusOn(part)
  }
  // A link from elsewhere asks for one target: its part first, then the row itself.
  const asked = useDesignGoalStore(s => s.request)
  useEffect(() => {
    if (asked == null) return
    const to = PARTS.findIndex(p => p.id === partOf(page, asked))
    if (mode === 'guided' && to >= 0 && to !== at) { setAt(to); return }
    const row = document.getElementById(`integrated-goal-row-${asked}`)
    const el = row?.querySelector<HTMLElement>('input[type=number]:not(:disabled)') ?? row?.querySelector<HTMLElement>('input:not(:disabled)') ?? row ?? document.getElementById('integrated-goal-sentence')
    el?.scrollIntoView?.({ block: 'center' })
    el?.focus()
    useDesignGoalStore.getState().ask(null)
  }, [asked, at, mode, page])
  const body = (part: Part) => (part === 'minimise' ? <Minimise page={page} edits={edits} edit={edit} />
    : part === 'missing' ? <Assumed /> : <Targets part={part} page={page} edits={edits} edit={edit} guided={mode === 'guided'} />)
  const sentence = (
    <div className="rounded-card border border-border-2 bg-panel px-4 py-3">
      <h3 id="integrated-goal-sentence" tabIndex={-1} className="text-[11px] font-normal text-muted focus:outline-none">Your goal in one sentence</h3>
      <p aria-live="polite" data-testid="integrated-goal-sentence" className="mt-0.5 text-[14px] font-semibold leading-snug text-text">{page.sentence}</p>
      {page.notes.map(x => <p key={x} className={`mt-1 ${note}`}>{x}</p>)}
    </div>
  )
  if (mode === 'expert') {
    const [cost, reliability, sustainability, limits, missing] = PARTS.map(p => <Section key={p.id} part={p}>{body(p.id)}</Section>)
    return (
      <Locked.Provider value={disabled}><div className="flex min-w-0 flex-col gap-3" data-testid="integrated-goal">
        {sentence}
        <div className="grid items-start gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,20rem),1fr))]">
          <div className="flex min-w-0 flex-col gap-3">{cost}{reliability}</div>
          <div className="flex min-w-0 flex-col gap-3">{sustainability}{limits}</div>
        </div>
        {missing}
        {foot?.(show)}
      </div></Locked.Provider>
    )
  }
  const part = PARTS[at]
  const next = PARTS[at + 1]
  return (
    <Locked.Provider value={disabled}><div className="flex min-w-0 flex-col gap-3" data-testid="integrated-goal">
      <ol className="flex flex-wrap gap-1.5" aria-label="Parts of the goal">
        {PARTS.map((p, i) => (
          <li key={p.id}>
            <button type="button" aria-current={i === at ? 'step' : undefined} onClick={() => setAt(i)}
              className={`rounded-control border px-2.5 py-1 text-[12px] ${i === at ? 'border-accent font-semibold text-text' : 'border-border text-muted hover:border-border-3'}`}>
              <span className="mr-1.5 font-mono text-[11px]">{i + 1}</span>{p.short}
              {wrongIn(page, p.id) && <><span aria-hidden className="ml-1.5 font-semibold text-warn">!</span><span className="sr-only">, has an error</span></>}
            </button>
          </li>
        ))}
      </ol>
      <Section part={part}>
        {body(part.id)}
        <div className="mt-3 flex items-center justify-between border-t border-border/60 pt-3">
          <Btn disabled={at === 0} onClick={() => go(at - 1)}>Back</Btn>
          {next && <Btn onClick={() => go(at + 1)}>Next: {next.short.toLowerCase()}</Btn>}
        </div>
      </Section>
      {sentence}
      {foot?.(show)}
    </div></Locked.Provider>
  )
}

function Section({ part, children }: { part: typeof PARTS[number]; children: ReactNode }) {
  const id = `integrated-goal-${part.id}`
  return (
    <section aria-labelledby={id} data-part={part.id} className="min-w-0 rounded-card border border-border bg-bg-2 px-4 py-3">
      <h3 id={id} tabIndex={-1} className="focus:outline-none text-h3 font-semibold text-text">{part.title}</h3>
      <p className={`mb-2 mt-0.5 ${note}`}>{part.intro}</p>
      {children}
    </section>
  )
}

function Targets({ part, page, edits, edit, guided }: { part: GoalPart; page: GoalPage; edits: DesignGoalEdits; edit: Edit; guided: boolean }) {
  const groups = page.groups.filter(g => g.part === part)
  const locked = useContext(Locked)
  const open = groups.flatMap(g => g.rows).filter(r => r.can_confirm)
  const days = groups.flatMap(g => g.make_up ?? []).filter(m => m.can_confirm)
  const bySiteType = groups.flatMap(g => g.rows).find(r => r.on && r.source?.site_type)?.source
  const yes = (all: { id: string }[]) => Object.fromEntries(all.map(x => [x.id, { confirmed: true }]))
  return (
    <div className="flex flex-col gap-3">
      {part === 'reliability' && page.every_period && <p className="text-[12px] text-text">{page.every_period}</p>}
      {groups.map(g => <Group key={g.id} group={g} titled={part === 'reliability' && groups.length > 1} edits={edits} edit={edit} />)}
      {page.elsewhere.filter(x => x.part === part).length > 0 && (
        <ul className="flex flex-col gap-2">
          {page.elsewhere.filter(x => x.part === part).map(x => (
            <li key={x.name} className="rounded-control border border-border bg-bg px-3 py-2 text-[12px]">
              <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <span className="font-semibold text-text">{x.name}</span>
                {x.value && <span className="text-muted">{x.value}</span>}
                <button type="button" className={link} onClick={OPEN[x.place.id]}>
                  Set in {guided && x.place.id === 'solver' ? `Expert, ${x.place.name}` : x.place.name} ›
                </button>
              </p>
              <p className={`mt-0.5 ${note}`}>{x.hint}</p>
            </li>
          ))}
        </ul>
      )}
      {part === 'reliability' && page.not_yet.length > 0 && (
        <div className="rounded-control border border-dashed border-border-2 px-3 py-2">
          <p className="text-[12px] font-semibold text-text">Not yet available</p>
          <ul className={`mt-1 ${note}`}>{page.not_yet.map(x => <li key={x.name}><span className="text-text">{x.name}.</span> {x.why}</li>)}</ul>
        </div>
      )}
      {part === 'reliability' && page.no_reliability && <p role="status" className="text-[12px] text-warn">{page.no_reliability}</p>}
      {open.length + days.length > 1 && (
        <p><Btn disabled={locked} onClick={() => { edit({ rows: yes(open), make_up: yes(days) }); focusOn(part) }}>Confirm all proposed values</Btn></p>
      )}
      {bySiteType && (
        <p className={note}>The site type “{siteTypeLabel(page.site_type)}” decides the value marked “{bySiteType.text}”. <button type="button" className={link} onClick={OPEN.connection}>Site type ›</button></p>
      )}
      {groups.some(g => g.make_up || g.rows.some(r => r.on && r.source)) && <div className="text-[10.5px]"><AssumedKey /></div>}
    </div>
  )
}

function Minimise({ page, edits, edit }: { page: GoalPage; edits: DesignGoalEdits; edit: Edit }) {
  const locked = useContext(Locked)
  const value = edits.minimise ?? page.minimise.value
  return (
    <div role="radiogroup" aria-label="What is minimised" className="flex flex-col gap-2">
      {page.minimise.options.map(o => (
        <label key={o.id} className={`flex gap-3 rounded-control border bg-bg px-3 py-2 text-[12px] ${value === o.id ? 'border-text' : 'border-border'}`}>
          <input type="radio" name="integrated-goal-minimise" checked={value === o.id} disabled={locked || (!!o.not_yet && value !== o.id)}
            onChange={() => edit({ minimise: o.id })} className="mt-0.5 accent-[var(--color-accent)]" />
          <span><span className="font-semibold text-text">{o.name}</span>
            <span className="block text-muted">{o.text}</span>
            {o.not_yet && <span className="block text-muted">{o.not_yet}</span>}</span>
        </label>
      ))}
    </div>
  )
}

function Group({ group: g, titled, edits, edit }: { group: GoalGroup; titled: boolean; edits: DesignGoalEdits; edit: Edit }) {
  const m = g.make_up
  return (
    <div role="group" aria-label={g.title} className="flex flex-col gap-2">
      {titled && <h4 className="text-[12px] font-semibold text-text">{g.title}</h4>}
      {g.reference && <p className={note}>{g.reference}</p>}
      <ul className="flex flex-col gap-2">
        {g.rows.map(r => <Target key={r.id} row={r} edit={edit} typed={edits.rows?.[r.id]} />)}
        {m && (
          <li className="rounded-control border border-border bg-bg px-3 py-2 text-[12px]">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              <span className="min-w-[10rem] flex-1 font-semibold text-text">{m.name}</span>
              <Value name={m.name} unit={m.unit} value={edits.make_up?.[m.id]?.value ?? m.value} problem={m.problem}
                onChange={v => edit({ make_up: { [m.id]: { value: v } } })} />
            </div>
            <p className={`mt-0.5 ${note}`}>{m.hint}</p>
            <Source source={m.source} name={m.name} confirm={m.can_confirm ? () => edit({ make_up: { [m.id]: { confirmed: true } } }) : undefined} />
          </li>
        )}
      </ul>
    </div>
  )
}

function Target({ row: r, typed, edit }: { row: GoalTarget; typed?: { on?: boolean; value?: string }; edit: Edit }) {
  const locked = useContext(Locked)
  const on = typed?.on ?? r.on
  const set = (x: { on?: boolean; value?: string; confirmed?: boolean }) => edit({ rows: { [r.id]: x } })
  return (
    <li id={`integrated-goal-row-${r.id}`} tabIndex={-1} className={`focus:outline-none rounded-control border bg-bg px-3 py-2 text-[12px] ${on ? 'border-text' : 'border-border'}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <label className="flex min-w-[10rem] flex-1 items-center gap-2.5 font-semibold text-text">
          <input type="checkbox" checked={on} disabled={locked} onChange={e => set({ on: e.target.checked })} className="accent-[var(--color-accent)]" />{r.name}
        </label>
        {on && <Value name={r.name} word={r.word} unit={r.unit} value={typed?.value ?? r.value} problem={r.problem} onChange={value => set({ value })} />}
      </div>
      <div className="pl-[23px]">
        {r.hint && <p className={`mt-0.5 ${note}`}>{r.hint}</p>}
        {r.off_note && !on && <p className={`mt-0.5 ${note}`}>{r.off_note}</p>}
        {r.within && <p className="mt-0.5 text-[11.5px] leading-snug text-text">{r.within}</p>}
        {on && r.source && <Source source={r.source} name={r.name} confirm={r.can_confirm ? () => set({ confirmed: true }) : undefined} />}
      </div>
    </li>
  )
}

function Value({ name, word, unit, value, problem, onChange }: {
  name: string; word?: string; unit: string; value: string; problem: string; onChange: (v: string) => void
}) {
  const locked = useContext(Locked)
  const why = useId()
  return (<>
    <span className="flex items-center gap-1.5 text-[11px] text-muted">
      <span className="whitespace-nowrap">{word}</span>
      <input type="number" min={0} step="any" aria-label={`${name}, ${unit}`} aria-invalid={!!problem || undefined} aria-describedby={problem ? why : undefined} value={value} disabled={locked}
        onChange={e => onChange(e.target.value)}
        className="w-24 rounded-control border border-border-2 bg-bg px-2 py-1 text-right font-mono text-[12px] text-text focus:border-accent" />
      <span className="w-[116px]">{unit}</span>
    </span>
    {problem && <p id={why} className="basis-full pl-[23px] text-[11.5px] text-warn">{problem}</p>}
  </>)
}

/** Where a value comes from, with the button that confirms this one. The button goes away, so the focus stays in the row. */
function Source({ source: s, name, confirm }: { source: GoalSource; name: string; confirm?: () => void }) {
  const locked = useContext(Locked)
  return (
    <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px]">
      <AssumedChip source={s.text} typed={s.typed} confirmed={s.confirmed} />
      {confirm && (
        <button type="button" className={`${link} disabled:cursor-not-allowed disabled:opacity-40`} disabled={locked} aria-label={`Confirm: ${name}`}
          onClick={e => { confirm(); e.currentTarget.closest('li')?.querySelector('input')?.focus() }}>Confirm</button>
      )}
    </p>
  )
}

/** The defaults the project still assumes: the list and the "Keep" of the other sections, for all of them at once. */
function Assumed() {
  const { flow } = useProjectFlow()
  const items = useMemo(() => assumedItems((flow?.sections ?? []).flatMap(s => s.items)), [flow])
  if (!flow) return <p role="status" className={note}>Reading the project’s values…</p>
  return items.length ? <><p className={`mb-2 ${note}`}>Kept at once, without “Save goal”.</p><AssumptionsCard items={items} /></> : <p className="text-[12px] text-text">No assumed value is left to confirm.</p>
}
