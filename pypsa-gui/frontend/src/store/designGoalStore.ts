// What was typed in the goal of the integrated design and is not saved yet, per project: it survives leaving the page and
// changing the project, and the browser asks before the tab is closed. And the target a link asks the goal card to show.
import { create } from 'zustand'
import type { DesignGoalEdits } from '../api/integratedDesign'

interface DesignGoalState {
  edits: Record<string, DesignGoalEdits>
  setEdits: (project: string, change: (old: DesignGoalEdits) => DesignGoalEdits) => void
  /** A renamed project keeps what was typed in it; a deleted one does not hand it to the next of its name. */
  rename: (from: string, to: string) => void
  drop: (projects: readonly string[]) => void
  /** The id of the target to show and focus; '' for the goal as a whole. */
  request: string | null
  ask: (row: string | null) => void
}

/** Nothing typed. One object, so that a page without changes does not render again and again. */
export const NO_EDITS: DesignGoalEdits = {}
export const noEdits = (e: DesignGoalEdits) => !e.minimise && !Object.keys(e.rows ?? {}).length && !Object.keys(e.make_up ?? {}).length

/** What was typed in `project`, undefined for nothing. Own entries only: a project can be called "constructor". */
export const typedIn = (s: Pick<DesignGoalState, 'edits'>, project: string): DesignGoalEdits | undefined =>
  (Object.prototype.hasOwnProperty.call(s.edits, project) ? s.edits[project] : undefined)

export const useDesignGoalStore = create<DesignGoalState>(set => ({
  edits: {},
  setEdits: (project, change) => set(s => {
    const { [project]: _old, ...others } = s.edits
    const next = change(typedIn(s, project) ?? NO_EDITS)
    return { edits: noEdits(next) ? others : { ...others, [project]: next } }
  }),
  rename: (from, to) => set(s => {
    const { [from]: _moved, ...others } = s.edits
    const moved = typedIn(s, from)
    return moved && from !== to ? { edits: { ...others, [to]: moved } } : s
  }),
  drop: projects => set(s => (projects.some(p => typedIn(s, p))
    ? { edits: Object.fromEntries(Object.entries(s.edits).filter(([p]) => !projects.includes(p))) } : s)),
  request: null,
  ask: request => set({ request }),
}))

const askBeforeLeaving = (e: BeforeUnloadEvent) => { e.preventDefault() }
useDesignGoalStore.subscribe((now, before) => {
  const typed = Object.keys(now.edits).length > 0
  if (typed === Object.keys(before.edits).length > 0) return
  if (typed) window.addEventListener('beforeunload', askBeforeLeaving)
  else window.removeEventListener('beforeunload', askBeforeLeaving)
})
