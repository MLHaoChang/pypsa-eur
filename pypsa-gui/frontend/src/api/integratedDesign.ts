// The stored integrated design in words, `GET /projects/{name}/integrated-design`
// (`backend/services/integrated_design/words.py`). Every sentence is made there, for the page,
// the report and the assistant alike: the page prints them and never compares a figure with a limit.
import client from './client'
import type { EhArchetype } from './simulation'
import { nk } from '../utils/queryKeys'

export type DesignState = 'none' | 'current' | 'out_of_date' | 'unknown' | 'unreadable' | 'other_version'
export type GoalState = 'reached' | 'not_reached' | 'not_decided'
export type MarkId = GoalState | 'no_goal' | 'check_fails' | 'validated' | 'not_validated'
/** Where in the app a line can be put right. */
export type PlaceId = 'assets' | 'goal' | 'solver' | 'connection' | 'loads' | 'profiles' | 'finance'

export interface Rows<T> { rows: T[]; more: number }
export interface DesignLine { text: string; places: { id: PlaceId; name: string }[] }
export interface GoalRow {
  name: string
  period: string | null
  limit: string
  before: string | null
  after: string | null
  range: string | null
  state: GoalState
  word: string
  note: string
}
export interface AddedColumn extends Rows<{ text: string; value: string }> {
  goal: string | null
  title: string
  first: { text: string; value: string } | null
  last: { text: string; value: string }
}
export interface AssumedInputs extends Rows<{ kind: string; name: string; value: string; source: string }> {
  kinds: { kind: string; title: string; count: number }[]
  note: string
}
/** One figure: its value, or in `note` why there is none (or why an exact one has no range). */
export interface FigureCell { value: string | null; range: string | null; note: string; beside: Rows<string> }
export interface FigureRow {
  name: string
  of: string
  period: string | null
  unit: string
  before: FigureCell
  after: FigureCell
  /** Null for a figure without a goal. */
  goal: string | null
  state: GoalState | null
  word: string
  source: string
}
export type CheckStatus = 'pass' | 'fail' | 'unknown' | 'not_run'
export interface CheckRow {
  status: CheckStatus
  word: string
  name: string
  value: string
  limit: string
  detail: string
  remedy: string
  assumed: Rows<string>
  engine: string
  period: string | null
}
export interface DesignTables {
  /** Null when the design is the site without upgrades: one column then. */
  before: string | null
  after: string
  baseline: string
  figures: Rows<FigureRow>
  costs: { name: string; before: string; after: string; note: string }[]
  adds: Rows<{ name: string; size: string; stage: string | null; cost: string; without: Rows<string> }> & { total: string; note: string }
  checks: Rows<CheckRow> & {
    summary: string; reason: string; skipped: Rows<string>; grid_code: string; strategy: string; note: string
  }
}
/** One design of the search: its upgrades, their cost, and what of the project's rules it breaks. */
export interface CurveSet {
  name: string
  /** Written on the point: the site without upgrades and the chosen design. */
  tag: string
  chosen: boolean
  /** Null when no part of the cost is known. */
  amount: number | null
  cost: string
  /** A price is missing: it costs more than `amount`. */
  partial: boolean
  breaks: boolean
  /** The project's rules it breaks, and those that were not judged. */
  rules: string
}
/** Its figure for one goal in its worst period. Without one the numbers are null and `value` says why. */
export interface CurvePoint {
  at: number | null
  low: number | null
  high: number | null
  value: string
  range: string
  period: string | null
  state: GoalState
  word: string
  /** It shows the good case only: something it depends on is not counted. */
  open: boolean
  /** The line it stands on; null when another design is better in one of the two and no worse in the other. */
  line: number | null
}
export interface CurveGoal {
  name: string
  axis: string
  unit: string
  limit: string
  /** Where the limit is drawn. */
  at: number
  lower: boolean
  /** One for each of `DesignCurve.sets`. */
  points: CurvePoint[]
  /** A design that breaks a rule of the project beats one that breaks none. */
  beaten_by_broken: boolean
  /** The next clearly better design and what it costs more; empty without one. */
  better: string
  /** How many designs stand only in the table; empty when all are drawn. */
  left_out: string
}
export interface DesignCurve {
  cost: string
  currency: string
  count: string
  sets: CurveSet[]
  goals: Rows<CurveGoal>
  notes: string[]
}
export interface DesignAnswer {
  marks: { id: MarkId; text: string }[]
  goal: string
  headline: string
  /** The units the headline speaks of, in one sentence; empty without upgrades. */
  upgrades: string
  text: string
  why: Rows<DesignLine>
  switchgear: Rows<DesignLine & { decides: boolean }>
  beside: Rows<DesignLine>
  goals: Rows<GoalRow>
  validated: string
  missing: Rows<DesignLine>
  not_covered: Rows<string>
  added: Rows<AddedColumn>
  assumed: AssumedInputs
  tables: DesignTables
  /** Null without a goal or with one design only. */
  curve: DesignCurve | null
}
export interface IntegratedDesign {
  state: DesignState
  text: string
  stored_at: string | null
  because: string[]
  /** Since when the project holds the units of this design, null when it does not. */
  taken_at: string | null
  changed: Rows<{ name: string; before: string; now: string }>
  answer: DesignAnswer | null
}

/** The page where the goal is set (`backend/services/integrated_design/goal_page.py`). Rows, sentence, errors and the
 *  change to store are all made there, for Guided and Expert alike. */
export interface GoalSource {
  text: string
  typed: boolean
  confirmed: boolean
  /** The site type decides it. */
  site_type: boolean
}
export interface GoalTarget {
  id: string
  name: string
  hint: string
  word: string
  value: string
  unit: string
  on: boolean
  source: GoalSource | null
  can_confirm: boolean
  /** For a target that is not ticked: its proposed or typed value. */
  off_note: string
  /** Set when it asks for nothing beyond another target. */
  within: string
  problem: string
}
export interface GoalMakeUp {
  id: string
  name: string
  hint: string
  value: string
  unit: string
  source: GoalSource
  can_confirm: boolean
  problem: string
}
export type GoalPart = 'reliability' | 'sustainability' | 'limits'
export interface GoalGroup {
  id: string
  title: string
  part: GoalPart
  reference: string
  rows: GoalTarget[]
  make_up: GoalMakeUp | null
}
export type GoalPlaceId = 'solver' | 'cfe' | 'connection'
export interface GoalPage {
  sentence: string
  /** False while the proposals count: nobody has saved a goal yet. */
  stored: boolean
  changed: boolean
  /** Why it cannot be saved; null when it can. */
  problem: { id: string | null; text: string } | null
  /** The body for `PUT /simulation/solver_config`; null when there is nothing to store or something is wrong. */
  patch: Record<string, unknown> | null
  minimise: { value: string; options: { id: string; name: string; text: string; not_yet: string }[] }
  site_type: EhArchetype
  every_period: string
  groups: GoalGroup[]
  no_reliability: string
  not_yet: { name: string; why: string }[]
  elsewhere: { part: GoalPart; name: string; value: string; hint: string; place: { id: GoalPlaceId; name: string } }[]
  notes: string[]
}
/** What the user changed since the page was read. */
export interface DesignGoalEdits {
  minimise?: string
  rows?: Record<string, { on?: boolean; value?: string; confirmed?: boolean }>
  make_up?: Record<string, { value?: string; confirmed?: boolean }>
}

export type RunState = 'queued' | 'running' | 'stopped' | 'failed' | 'idle'
export type RunStepId = 'baseline' | 'upgrade' | 'compliance'
/** Where the run is (`backend/services/integrated_design/run.py`). `idle`: nothing runs, and the last run, if there
 *  was one, stored its result. */
export interface DesignRun {
  state: RunState
  steps: { id: RunStepId; state: 'waiting' | 'running' | 'done' | 'failed' }[]
  /** How many sets of units were simulated once; both null outside the second step. */
  sets_done: number | null
  sets: number | null
  /** The job of the run under way; null when nothing runs. */
  job_id: string | null
  /** After `stopped` or `failed`: why, as a sentence, in which step, and when. */
  reason: string | null
  ended_in: RunStepId | null
  ended_at: string | null
  /** When the run that goes on left the queue; null while it waits. */
  started_at: string | null
}

/** Whether a run would start, and everything that is missing (`backend/services/integrated_design/run.py`, `can_run`). */
export interface DesignCheck {
  ready: boolean
  /** Whether the open project is as it was saved, which is what the check read. Null: not known now. */
  saved: boolean | null
  /** `blocks` false: the run starts, but the goal may stay undecided. */
  reasons: { input: string; why: string; where: { id: PlaceId; name: string } | null; blocks: boolean }[]
  /** How many more there are than the list holds. */
  more: number
}

/** What “Use this design” changes in the project (`backend/services/integrated_design/take.py`), or why it cannot. */
export type TakeList = { ready: false; reason: string } | {
  ready: true
  headline: string
  adds: Rows<{ name: string; units: number; size: string; together: string; year: string; price: string }>
  /** What becomes of each unit whose size was open. */
  holds: Rows<string>
  /** Empty when the design keeps within the project's budget. */
  budget: string
  notes: string[]
  /** Goes back with the click: only this list is put in. */
  seen: string
}

const runUrl = (project: string) => `/projects/${encodeURIComponent(project)}/integrated-design/run`

export const integratedDesignApi = {
  run: (project: string): Promise<DesignRun> => client.get(runUrl(project), { skipErrorToast: true } as never).then(r => r.data),
  check: (project: string): Promise<DesignCheck> => client.get(`${runUrl(project)}/check`, { skipErrorToast: true } as never).then(r => r.data),
  /** Starts a run of the project as it is saved. */
  startRun: (project: string): Promise<DesignRun> =>
    client.post(runUrl(project), undefined, { skipErrorToast: true } as never).then(r => r.data),
  stopRun: (project: string): Promise<DesignRun> =>
    client.post(`${runUrl(project)}/abort`, undefined, { skipErrorToast: true } as never).then(r => r.data),
  takeList: (project: string): Promise<TakeList> =>
    client.get(`/projects/${encodeURIComponent(project)}/integrated-design/take`, { skipErrorToast: true } as never).then(r => r.data),
  take: (project: string, seen: string): Promise<{ taken: boolean; units: string[] }> =>
    client.post('/network/integrated-design/take', { project, seen }, { skipErrorToast: true } as never).then(r => r.data),
  goal: (project: string): Promise<GoalPage> =>
    client.get(`/projects/${encodeURIComponent(project)}/integrated-design/goal`, { skipErrorToast: true } as never)
      .then(r => r.data),
  /** The page with the edits on it. It stores nothing. */
  checkGoal: (project: string, edits: DesignGoalEdits): Promise<GoalPage> =>
    client.post(`/projects/${encodeURIComponent(project)}/integrated-design/goal/check`, edits, { skipErrorToast: true } as never)
      .then(r => r.data),
  get: (project: string): Promise<IntegratedDesign> =>
    client.get(`/projects/${encodeURIComponent(project)}/integrated-design`, { skipErrorToast: true } as never)
      .then(r => r.data),
}

/** Under `results`, so that every edit and run that refreshes the results asks again whether this one still fits. */
export const integratedDesignKey = (project: string | null) => nk(project, 'results', 'integrated_design')
/** Under the design's own key: a change of the goal or the project reads both again. */
export const designGoalKey = (project: string | null) => [...integratedDesignKey(project), 'goal'] as const
export const designTakeKey = (project: string | null) => [...integratedDesignKey(project), 'take'] as const
export const designCheckKey = (project: string | null) => [...integratedDesignKey(project), 'check'] as const
export const designRunKey = (project: string | null) => [...integratedDesignKey(project), 'run'] as const
