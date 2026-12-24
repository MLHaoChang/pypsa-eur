// The stored integrated design in words, `GET /projects/{name}/integrated-design`
// (`backend/services/integrated_design/words.py`). Every sentence is made there, for the page,
// the report and the assistant alike: the page prints them and never compares a figure with a limit.
import client from './client'
import { nk } from '../utils/queryKeys'

export type DesignState = 'none' | 'current' | 'out_of_date' | 'unknown' | 'unreadable' | 'other_version'
export type GoalState = 'reached' | 'not_reached' | 'not_decided'
export type MarkId = GoalState | 'no_goal' | 'check_fails' | 'validated' | 'not_validated'
/** Where in the app a line can be put right. */
export type PlaceId = 'assets' | 'goal' | 'solver'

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
  changed: Rows<{ name: string; before: string; now: string }>
  answer: DesignAnswer | null
}

export const integratedDesignApi = {
  get: (project: string): Promise<IntegratedDesign> =>
    client.get(`/projects/${encodeURIComponent(project)}/integrated-design`, { skipErrorToast: true } as never)
      .then(r => r.data),
}

/** Under `results`, so that every edit and run that refreshes the results asks again whether this one still fits. */
export const integratedDesignKey = (project: string | null) => nk(project, 'results', 'integrated_design')
