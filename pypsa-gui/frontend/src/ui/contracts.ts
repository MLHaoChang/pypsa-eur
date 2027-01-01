// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
//
// The props of every shared part of the new design (tasks 13, 14 and 15).
// Types only: no value, no colour, no size. A part lives in the file named
// above its props and imports them from here; a page imports the part.
//
// Rules for every part
// - A part computes nothing. Values arrive as text, already rounded and with
//   the unit apart; verdicts, counts and "assumed" come from the server's shapes.
// - Guided or Expert size and the light or dark theme come from an attribute on
//   the frame. No part has a prop for size, density, theme, colour or class.
// - What cannot be used says why: `disabled` is the reason, never `true`.
// - `ui/`, `frame/` and `texts/` never import from `pages/` or `layout/`.
// - A missing value is `null` and is shown as "not calculated", never as 0.
import type { ReactNode } from 'react'
import type { FlowSectionId } from '../api/flow'
import type { ReadOnlyReason } from '../utils/lockState'

// ── Shared words ────────────────────────────────────────────────────────────

/** Why a control cannot be used, in one sentence the user can act on. Absent = usable. */
export type DisabledReason = string

export type Mode = 'guided' | 'expert'

/** Where a value comes from. `yours` is an entry of the user. */
export type SourceKind = 'yours' | 'source' | 'template' | 'gridCode' | 'assumed' | 'calculated'

/** `neutral` carries words that judge nothing: "Sourced", "Example data", "ready". */
export type StatusKind = 'passed' | 'attention' | 'failed' | 'new' | 'outOfDate' | 'neutral'

export interface Status {
  kind: StatusKind
  /** Always present: colour never carries the meaning alone. */
  word: string
}

/** One thing the user can start. The same shape for a button, a link and a menu row. */
export interface Action {
  label: string
  onClick: () => void
  disabled?: DisabledReason
}

export interface Option<Id extends string = string> {
  id: Id
  label: string
  /** Second, smaller text: "78 MW" under a year or beside a tab. */
  detail?: string
  /** What it does, in one sentence: shown on hover and read out, not in view. */
  about?: string
  disabled?: DisabledReason
}

/** A value ready to show. `text` null = there is none, and the page says which kind is missing. */
export interface ShownValue {
  text: string | null
  unit?: string
  /** What a missing value is: a result (the default) or something the user has to enter. */
  missing?: 'notCalculated' | 'notEntered'
}

export interface SourceRef {
  kind: SourceKind
  /** Opens the page of this value. Absent only where the reader cannot open it (phone, report). */
  onOpen?: () => void
}

// ── ui/Button.tsx: Button, MainButton, TextLink, IconButton ─────────────────

export interface ButtonProps extends Action {
  /** Said by a screen reader when the label alone is not clear ("Change" of which row). */
  ariaLabel?: string
  /** Set for a button that opens and closes something. */
  expanded?: boolean
  /** Id of what it opens. */
  controls?: string
  type?: 'button' | 'submit'
}

/** The one red button of a screen. Each page's test asserts at most one with `mainButtons.ts`. */
export type MainButtonProps = ButtonProps

/** Underlined text. With `href` it is a link, else a button. */
export type TextLinkProps = Omit<ButtonProps, 'type' | 'onClick'> &
  ({ href: string; onClick?: () => void } | { href?: undefined; onClick: () => void })

/** A button that shows a sign only (close, plus); the label is spoken and shown as a tip. */
export interface IconButtonProps extends ButtonProps {
  icon: 'close' | 'plus' | 'minus' | 'back' | 'more'
}

// ── ui/Choice.tsx: Switch, Chips, Tabs, CheckBox, SelectBox ─────────────────

/** One of a few, always visible: Guided or Expert, Diagram or Map, a stage year. */
export interface SwitchProps<Id extends string = string> {
  /** Names the group for a screen reader. */
  label: string
  options: readonly Option<Id>[]
  value: Id
  onChange: (id: Id) => void
  /** The one in use was picked again. */
  onAgain?: () => void
  disabled?: DisabledReason
}

/** Short choices with an outline: one (`value`) or several (`values`). */
export type ChipsProps<Id extends string = string> = {
  label: string
  options: readonly (Option<Id> & { icon?: ReactNode })[]
  disabled?: DisabledReason
} & (
  | { several?: false; value: Id | null; onChange: (id: Id) => void }
  | { several: true; values: readonly Id[]; onChange: (ids: Id[]) => void }
)

/** Tabs over one panel; arrow keys move, the panel is `children`. */
export interface TabsProps<Id extends string = string> extends SwitchProps<Id> {
  children: ReactNode
}

export interface CheckBoxProps {
  label: string
  detail?: string
  checked: boolean
  onChange: (checked: boolean) => void
  disabled?: DisabledReason
}

/** A list box without a row around it (a filter). Inside a list of values use `Field`. */
export type SelectBoxProps<Id extends string = string> = Omit<SwitchProps<Id>, 'value'> & { value: Id | null }

// ── ui/SourceMark.tsx, ui/StatusWord.tsx, ui/Why.tsx ────────────────────────

export interface SourceMarkProps extends SourceRef {
  /** Which value it belongs to; spoken, because "Template" repeats on every row. */
  of: string
}

export type StatusWordProps = Status

/** "Why?" beside a label or heading; opens a blue box. Escape closes it and returns the focus. */
export interface WhyProps {
  /** What it explains; spoken with "Why?". */
  of: string
  /** What the value changes in the result. */
  text: string
  /** What happens when it is left as it is. */
  leftAsIs?: string
  onAsk?: () => void
}

// ── ui/Field.tsx: Field, and ui/ValueList.tsx: ValueList ────────────────────

/** How the value is entered. The text the user typed is handed on unchanged. */
export type FieldInput =
  | { type: 'number' }
  | { type: 'text'; placeholder?: string }
  | { type: 'select'; options: readonly Option[] }
  | { type: 'yesNo' }
  | { type: 'date' }

export interface FieldProps {
  /** Id of the setting; also the anchor a fix link jumps to. */
  id: string
  label: string
  /** What is in the input now. For `yesNo`: "yes" or "no". Null = empty. */
  value: string | null
  unit?: string
  input: FieldInput
  source?: SourceRef
  /** One line under the label. */
  help?: string
  why?: Omit<WhyProps, 'of'>
  /** The fault in one sentence, tied to the input for a screen reader. */
  fault?: string
  /** Must be filled before a calculation. */
  needed?: boolean
  /** Read-only, with the reason in view. */
  readOnly?: DisabledReason
  onChange: (value: string) => void
  /**
   * The moment to store, with the value to store: at once for a choice; for typed
   * text on leaving the field or Enter, and only when something was typed since.
   */
  onCommit?: (value: string) => void
  /** Present only while the value is the user's own and can go back ("Yours, undo"). */
  onReset?: () => void
}

/** A value that is read, not entered here. `onChange` turns the row's link on ("Change"). */
export interface ValueRow {
  id: string
  label: string
  value: ShownValue
  /** How many values behind this row are assumed; 0 or absent shows nothing. */
  assumed?: number
  source?: SourceRef
  status?: Status
  why?: Omit<WhyProps, 'of'>
  /** Leads to where the value is entered. */
  onChange?: () => void
}

export interface ValueListProps {
  /** Names the list for a screen reader. */
  label: string
  rows: readonly (({ kind: 'field' } & FieldProps) | ({ kind: 'value' } & ValueRow))[]
}

// ── ui/ClosedRow.tsx ────────────────────────────────────────────────────────

export interface ClosedRowProps {
  title: string
  /** The main value on the right: "169 million €", or a status word. */
  summary?: string | Status
  /** How many values inside are assumed; 0 or absent shows nothing. */
  assumed?: number
  /** A fault inside, said on the closed row too. */
  fault?: string
  /** A plain title, for a row of less weight than the others. */
  quiet?: boolean
  open: boolean
  onToggle: () => void
  disabled?: DisabledReason
  /** Rendered only while open. */
  children: ReactNode
}

// ── ui/ChoiceCard.tsx: ChoiceCard, ChoiceCards ──────────────────────────────

export interface ChoiceCardProps {
  title: string
  text?: string
  /** A `Picture` or a `SmallCurve`. */
  picture?: ReactNode
  /** Bold last line: "about 25 min, 32 GB". */
  detail?: string
  status?: Status
  /** Absent = the card starts something (a template, an upload) instead of being chosen. */
  selected?: boolean
  onSelect: () => void
  disabled?: DisabledReason
  /** Controls below the text, outside the click area: the price link, "Not before". */
  children?: ReactNode
}

/** The group around the cards; it gives the arrow keys and the spoken name. */
export interface ChoiceCardsProps {
  label: string
  /** True: any number of cards may be selected. */
  several?: boolean
  /** True: the cards start something and none is chosen (each without `selected`). */
  starts?: boolean
  /** True: cards of words only, up to six in a row ("Or start another way"). */
  small?: boolean
  /** `ChoiceCard`s only. */
  children: ReactNode
}

// ── ui/FigureRow.tsx ────────────────────────────────────────────────────────

export interface Figure {
  id: string
  label: string
  value: ShownValue
  /** The period or context below: "2027 to 2050". */
  period?: string
  source?: SourceRef
  outOfDate?: boolean
  /** Opens the matching row or page; the label becomes a link. */
  onOpen?: () => void
}

export interface FigureRowProps {
  /** At most three. */
  figures: readonly [Figure] | readonly [Figure, Figure] | readonly [Figure, Figure, Figure]
}

// ── ui/Heading.tsx, ui/Picture.tsx, ui/Band.tsx, ui/Dialog.tsx, ui/ListRow.tsx ──

export interface HeadingProps {
  /** A question where the page asks one. */
  text: string
  /** 1 only once per page, for its title. */
  level: 1 | 2 | 3
  /** One line below. */
  subtitle?: string
  status?: Status
  why?: Omit<WhyProps, 'of'>
  /** On the right of the heading: a `Button`, `Switch` or `TextLink`. */
  aside?: ReactNode
  /** To name a region with `aria-labelledby`. */
  id?: string
}

export interface PictureProps {
  /** Name in the picture folder, without path and ending. */
  name: string
  /** What it shows. Empty text only for a picture that repeats the words beside it. */
  alt: string
  /** Corner badge: the stage year. */
  badge?: string
  caption?: string
  /** Used when the picture cannot be loaded; absent = the `alt` text. */
  fallback?: ReactNode
}

/** Put a band inside a `role="status"` that is always on the page (the frame has one). outOfDate: orange. viewOnly: grey. openedFrom: blue, opened from a unit. */
export type BandKind = 'outOfDate' | 'viewOnly' | 'openedFrom'

export interface BandProps {
  kind: BandKind
  text: string
  /** The red one, only where the page itself then has none ("Calculate again"). */
  main?: Action
  /** Neutral: "Ask for permission", "Back to the unit". */
  action?: Action
}

/** Keeps the focus inside, Escape and the cross close, the focus returns to the opener. */
export interface DialogProps {
  title: string
  open: boolean
  onClose: () => void
  children: ReactNode
  main?: Action
  actions?: readonly Action[]
  /** A click beside it closes it too: only where nothing that was typed can be lost. */
  closeBeside?: boolean
}

/** A row that leads somewhere: project, unit, series. */
export interface ListRowProps {
  title: string
  detail?: string
  value?: ShownValue
  status?: Status
  /** A `SmallCurve` or a `Picture`. */
  picture?: ReactNode
  current?: boolean
  onOpen: () => void
  disabled?: DisabledReason
}

// ── ui/StepParts.tsx: NeededLine, ExpertValues, StepEnd, AskLinks ───────────

/** "2 values needed from you: ... The rest has defaults." For an empty list: "Nothing is needed from you here." */
export interface NeededLineProps {
  /** Names of the values still needed. */
  needed: readonly string[]
  onGo?: (name: string) => void
  /** "Use the defaults and go on". Absent where a value has no default. */
  onUseDefaults?: () => void
}

/** "14 expert values, set for you / See them +". A `ClosedRow` with fixed words. */
export interface ExpertValuesProps {
  count: number
  /** How many of them are assumed; 0 or absent shows nothing. */
  assumed?: number
  /** A fault inside, said while the row is closed too: "1 value needs a correction." */
  fault?: string
  open: boolean
  onToggle: () => void
  children: ReactNode
}

/** Back on the left, the red "Next: ..." on the right. */
export interface StepEndProps {
  back?: Action
  next: Action
}

/** Questions for the assistant beside its sign; each opens the panel with that question. */
export interface AskLinksProps {
  questions: readonly string[]
  onAsk: (question: string) => void
  /** Why the assistant cannot answer (no key). */
  disabled?: DisabledReason
}

// ── ui/DataTable.tsx (slice 3) ──────────────────────────────────────────────

export type Cell = string | number | boolean | null

export interface Column<Row> {
  id: string
  label: string
  unit?: string
  /** The raw value: sorting, copying and editing use it. */
  value: (row: Row) => Cell
  /** How it is shown; absent = the value as text. A null value is shown as "not calculated". */
  show?: (row: Row) => ReactNode
  /** Why a cell is missing: visible beside "–" or on hover and focus, and read out. Absent or undefined leaves just the missing value. */
  missingReason?: (row: Row) => string | undefined
  align?: 'start' | 'end'
  sortable?: boolean
  /** The label in the table head is a link that calls this, such as a year that opens its stage. Sorting keeps its own button. */
  onOpen?: () => void
  /** The stage or scenario in view: a tinted column. */
  current?: boolean
  /** Editable when given. False or a reason closes a single cell. */
  edit?: {
    input: FieldInput
    can?: (row: Row) => true | DisabledReason
    fault?: (row: Row) => string | undefined
  }
}

export interface CellEdit {
  rowId: string
  columnId: string
  /** As typed or pasted; the page parses and stores it. */
  text: string
}

export type SortBy = { columnId: string; down: boolean } | null

/** total: bold. different: tinted, and the row says "different" in words. */
export type RowKind = 'total' | 'different'

export interface DataTableProps<Row> {
  /** Names the table for a screen reader. */
  label: string
  columns: readonly Column<Row>[]
  rows: readonly Row[]
  rowId: (row: Row) => string
  /** Absent or undefined = a plain row. */
  rowKind?: (row: Row) => RowKind | undefined
  /** Absent = the table sorts by itself. */
  sort?: { by: SortBy; onSort: (by: SortBy) => void }
  select?: { ids: readonly string[]; onSelect: (ids: string[]) => void; several?: boolean }
  /** One call for one edit or one paste, so that one undo takes it back. */
  onEdit?: (edits: CellEdit[]) => void
  /** Whole table read-only, with the reason. */
  readOnly?: DisabledReason
  onOpenRow?: (id: string) => void
  /** Rows shown at most; absent = 1,000. The notice names both counts. */
  cap?: number
  /** Number of rows on the server, when `rows` is only a part of them. */
  total?: number
  loading?: boolean
  /** Said instead of an empty table. */
  empty: EmptyProps
  /** Explains why the list could not be read and takes precedence over empty; absent leaves empty in use. */
  error?: string
  /** Shows "Try again" beside `error`; without `error` it does nothing. */
  onRetry?: () => void
  /** Shows Out of date with this reason, visible to everyone and read out with the title; absent omits the status. Figures stay visible. */
  outOfDate?: string
}

// ── Charts (slice 4): ui/charts/*.tsx ───────────────────────────────────────
// A colour is never passed: a series names its carrier or its role.

export type SeriesRole = 'key' | 'plain' | 'low' | 'high' | 'before' | 'after'

export interface BarValue {
  id: string
  label: string
  /** Length of the bar; null draws no bar and says "not calculated". */
  value: number | null
  shown: ShownValue
  carrier?: string
  role?: SeriesRole
  /** Parts of a stacked bar; their sum is `value`. */
  parts?: readonly { id: string; label: string; value: number; shown: ShownValue; carrier?: string }[]
  onOpen?: () => void
}

export interface BarsProps {
  label: string
  bars: readonly BarValue[]
  /** A dashed line: the base case, or a limit such as the area that is there. */
  mark?: { value: number; label: string }
  empty: string
}

/** From the server; the bar never compares goal and value itself. */
export type GoalVerdict = 'reached' | 'notReached' | 'notDecided' | 'noGoal'

export interface GoalBarProps {
  label: string
  /** The black line; null with `noGoal`. */
  goal: { value: number; text: string } | null
  /** Without new equipment. */
  before?: {
    label: string
    value: number | null
    shown: ShownValue
    verdict: GoalVerdict
    /** Shows uncertainty between these endpoints; absent shows only the value. */
    range?: readonly [number, number]
  }
  /** With this design. */
  after: {
    label: string
    value: number | null
    shown: ShownValue
    verdict: GoalVerdict
    /** Shows uncertainty between these endpoints; absent shows only the value. */
    range?: readonly [number, number]
  }
  /** Lets the bar flag figures that contradict the caller's verdict; absent omits that notice. */
  better?: 'higher' | 'lower'
  /** Shows Out of date with this reason, visible to everyone and read out with the title, without pass colour; absent keeps verdict styling. */
  outOfDate?: string
}

export interface Axis {
  label: string
  unit?: string
  min?: number
  max?: number
}

export interface ChartSeries {
  id: string
  label: string
  /** x: year, or time in milliseconds. A null y leaves a gap, never a zero. */
  points: readonly { x: number; y: number | null }[]
  carrier?: string
  role?: SeriesRole
  form?: 'line' | 'steps' | 'area' | 'dashed'
}

export interface ChartFrameProps {
  title: string
  /** What the chart says, in one sentence, for a screen reader. */
  summary: string
  period?: string
  x: Axis & { type: 'year' | 'time' | 'number' }
  y: Axis
  /** Second scale on the right, such as % of the highest load. */
  y2?: Axis
  series: readonly ChartSeries[]
  /** A limit or goal line with its words. */
  marks?: readonly { axis: 'x' | 'y'; value: number; label: string }[]
  loading?: boolean
  /** Said when no series has a value. */
  empty: string
  onOpenTable?: () => void
  /** Replaces the frame's drawing while series feeds the table; absent shows the frame's drawing. */
  children?: ReactNode
  /** Shows caller-supplied chart controls; absent leaves those controls out. */
  controls?: ReactNode
  /** Explains why the chart could not be read and takes precedence over empty; absent leaves empty in use. */
  error?: string
  /** Shows "Try again" beside `error`; without `error` it does nothing. */
  onRetry?: () => void
  /** Shows Out of date with this reason, visible to everyone and read out with the title; absent omits the status. Figures stay visible. */
  outOfDate?: string
}

export type YearPointKind = 'measured' | 'published' | 'assumed' | 'between' | 'heldConstant' | 'yours'

export interface YearPoint {
  year: number
  value: number | null
  low?: number | null
  high?: number | null
  kind: YearPointKind
}

/** A value over the years: points, projection, low and high, stage years, table behind. */
export interface ValueOverYearsProps {
  label: string
  unit: string
  points: readonly YearPoint[]
  /** The years that are planned, marked on the axis. */
  stageYears: readonly number[]
  /** The year that divides the measured from the expected. */
  today?: number
  /** Thin lines of single sources. */
  others?: readonly ChartSeries[]
  /** Points can be dragged, and moved with the arrow keys, when given. Called once, on release. */
  onMove?: (year: number, value: number) => void
  /** Reports intermediate values while dragging; absent reports only the committed move. */
  onMoving?: (year: number, value: number) => void
  /** Sets the increment for point editing; absent uses the default increment. */
  step?: number
  /** Bounds edited values; absent leaves them unbounded. */
  limits?: { min?: number; max?: number }
  /** Draws a line or steps; absent draws a line. */
  form?: 'line' | 'steps'
  /** Only these years can be edited; absent allows every year when editing is enabled. */
  editableYears?: readonly number[]
  /** Sets both year-axis ends; absent uses the plotted extent. */
  years?: { from: number; to: number }
  /** Labels held-constant values; absent uses the chart's wording. */
  heldWords?: string
  /** Labels a line without published points; absent uses the chart's wording. */
  pointsOnly?: string
  readOnly?: DisabledReason
  table: { open: boolean; onToggle: () => void }
  loading?: boolean
  empty: string
  /** Explains why the values could not be read and takes precedence over empty; absent leaves empty in use. */
  error?: string
  /** Shows "Try again" beside `error`; without `error` it does nothing. */
  onRetry?: () => void
  /** Shows Out of date with this reason, visible to everyone and read out with the title; absent omits the status. Figures stay visible. */
  outOfDate?: string
}

export type SeriesView = 'year' | 'week' | 'day' | 'sorted'

/** A series over time with the tabs Year, Week, Day and Sorted. */
export interface SeriesOverTimeProps {
  label: string
  unit: string
  /** One or more curves on one time axis; `start` is ISO 8601 with offset. */
  series: readonly {
    id: string
    label: string
    start: string
    stepMinutes: number
    values: readonly (number | null)[]
    /** Shows this series' unit; absent uses the chart unit. */
    unit?: string
    /** Actual step durations in hours, one per value; absent uses stepMinutes for every step. */
    hours?: readonly number[]
    carrier?: string
    role?: SeriesRole
  }[]
  timeZone: string
  view: SeriesView
  onView: (view: SeriesView) => void
  /** First day of the week or the day in view, ISO date. */
  from?: string
  onFrom?: (date: string) => void
  marks?: readonly { value: number; label: string }[]
  loading?: boolean
  empty: string
  /** Explains why the values could not be read and takes precedence over empty; absent leaves empty in use. */
  error?: string
  /** Shows "Try again" beside `error`; without `error` it does nothing. */
  onRetry?: () => void
  /** Shows the sum with this unit; absent omits the sum. */
  sumUnit?: string
  /** Draws a line or steps; absent draws a line. */
  form?: 'line' | 'steps'
  /** Shows Out of date with this reason, visible to everyone and read out with the title; absent omits the status. Figures stay visible. */
  outOfDate?: string
}

/** The usual range beside a library value, with a mark where the value lies. */
export interface RangeBarProps {
  /** Spoken in place of the bar: value, range and unit in words. */
  label: string
  low: number
  high: number
  /** Null = not calculated: the range without a mark. */
  value: number | null
}

/** The same series as a small curve in a list or card: no axis, no tabs, no focus. */
export interface SmallCurveProps {
  /** Spoken in place of the curve. */
  label: string
  values: readonly (number | null)[]
  form?: 'line' | 'steps'
}

/** The years below a picture; arrow keys move. */
export interface YearSliderProps {
  label: string
  years: readonly Option[]
  value: string
  onChange: (id: string) => void
}

// ── frame/steps.ts ──────────────────────────────────────────────────────────

export type StepGroup = 'site' | 'goals' | 'calculate'

/** One entry of the one list of steps and pages. */
export interface Step {
  id: string
  name: string
  /** Null for a page outside the steps (library, settings, result). */
  group: StepGroup | null
  modes: readonly Mode[]
  /** The panel of today it leads to, until its page is rebuilt. */
  oldPanel?: string
  /** The sections of today it shows, the one it opens first. */
  oldSections?: readonly FlowSectionId[]
}

/** What the server says about a step. */
export interface StepState {
  lookedAt: boolean
  assumed: number
  fault?: string
}

// ── frame/*.tsx ─────────────────────────────────────────────────────────────

export interface OpenProject {
  /** Null: a network that was never saved under a name. */
  id: string | null
  name: string
  /** The scenario in view; null on a project without one. */
  scenario: { id: string; name: string } | null
}

/** Sets the size attribute, the skip link and the one main landmark. The page brings its h1. */
export interface FrameProps {
  mode: Mode
  header: ReactNode
  /** A `StepList`; absent = no list and no gap. A folded one stands in the page, above its title. */
  steps?: ReactNode
  /** `Band`s under the header. */
  bands?: ReactNode
  /** Expert only: the row with "Calculate ...". */
  toolbar?: ReactNode
  /** Expert only. */
  statusBar?: ReactNode
  /** An `AssistantPlace`. */
  assistant?: ReactNode
  /** The page fills the window and scrolls inside itself, as today's pages do. */
  fill?: boolean
  children: ReactNode
}

/** The one thing a part counts itself: the rows it was given, for the line on a closed group. */
export interface StepListProps {
  steps: readonly Step[]
  /** By step id. A step without an entry shows no state; it is not "looked at". */
  states: Readonly<Record<string, StepState>>
  groups: Readonly<Record<StepGroup, { name: string; done: boolean; open: boolean }>>
  current: string | null
  onOpen: (stepId: string) => void
  onToggleGroup: (group: StepGroup) => void
  /** One button instead of the list: "All steps", or the current step's name on a small window. */
  folded?: { label: string; open: boolean; onToggle: () => void }
}

export interface HeaderProps {
  /** Null on the start page and the project list: the header then shows the logo only. */
  project: OpenProject | null
  /** The logo: the project list. */
  onHome: () => void
  /** The name of the project with its scenario: one button. */
  onOpenProject: () => void
  /** A `SavedState`. */
  saved: ReactNode
  onSearch: () => void
  onLibrary: () => void
  /** Absent when this person has no settings to open. */
  onSettings?: () => void
  /** Null while the assistant is open: its button is then absent. */
  assistant: Action | null
  mode: Mode
  onMode: (mode: Mode) => void
  /** The mode in use was clicked: it is now the person's own choice. */
  onModeAgain?: () => void
}

export type SaveState =
  | { state: 'saved' }
  | { state: 'unsaved' }
  | { state: 'saving' }
  /** `sentence` is the server's own. The work is still unsaved. */
  | { state: 'refused'; sentence: string }
  /** No answer came. `again`: the autosave will try again. */
  | { state: 'interrupted'; again: boolean }
  /** The server does not say whether there is unsaved work. `otherProject`: because it has another one open, which has its own line. */
  | { state: 'unknown'; otherProject: boolean }
  | { state: 'viewOnly' }

export interface SavedStateProps {
  /** Null = nothing to say yet. The part stays, so that a fault that comes later is read out. */
  save: SaveState | null
  /** Opens the versions. */
  onOpenVersions: () => void
  /** Present while there is something to save. */
  onSave?: () => void
}

/** What `useSave` gives the header. */
export interface UseSave {
  /** Null = nothing to say: no answer yet, or a network without a name and without edits. */
  save: SaveState | null
  /** Saves, or says why not. An unnamed network is asked for its name. */
  saveNow: () => void
  /** The Save of the header is under way; `save` also tells of the autosave. */
  saving: boolean
  /** True for a moment after a save. */
  justSaved: boolean
  /** Set when saving would remove stored results: nothing is saved before an answer. */
  removesResults: {
    question: { name: string; message: string; results: string[] }
    onSaveAnyway: () => void
    onSaveAs: (name: string) => void
    onCancel: () => void
  } | null
}

/** From the stored undo of task 09. */
export interface UndoButtonProps {
  /** The last step in words; null = nothing to undo. */
  last: { label: string; canUndo: true } | { label: string; canUndo: false; reason: string } | null
  onUndo: () => void
  busy?: boolean
  /** The step just undone, in words; said once in a live region. */
  undone?: string | null
}

/** Said beside a control before it is used, when its step cannot be undone. */
export interface NoUndoNoteProps {
  /** What stays changed, in one sentence. */
  text: string
}

/** Light or dark (H76). It stands in Settings; the approved header has none. */
export interface ThemeSwitchProps {
  theme: 'light' | 'dark'
  onTheme: (theme: 'light' | 'dark') => void
}

export interface EditLockProps {
  /** From `utils/lockState.ts`; 'writable' shows nothing. */
  reason: ReadOnlyReason
  holder: string | null
  /** Who can give a viewer the right to edit. */
  owner: string | null
  onAskPermission?: () => void
}

/** The project in this tab is not the one the server has open. */
export interface OtherProjectProps {
  here: string
  server: string
  onReload: () => void
  onSwitch: () => void
  /** One of the two is under way: neither can be used. */
  busy: boolean
  /** Why the last try failed. */
  reloadFault?: string | null
  switchFault?: string | null
  /** Stops the study that holds up the switch, then switches. */
  abortAndSwitch?: Action
}

export interface SearchHit {
  id: string
  kind: 'command' | 'step' | 'project' | 'value' | 'unit' | 'version' | 'result'
  label: string
  detail?: string
  /** On the right: the value, the key, how long ago. */
  note?: string
  /** Shift and Enter open its explanation. */
  guide?: boolean
  disabled?: DisabledReason
}

export interface SearchProps {
  open: boolean
  onClose: () => void
  text: string
  onText: (text: string) => void
  hits: readonly SearchHit[]
  /** There are more hits than these: only the best are handed over. */
  more?: boolean
  onPick: (hit: SearchHit) => void
  onGuide?: (hit: SearchHit) => void
  /** The short way to another project: no other hits, and its own title. */
  only?: 'project'
}

export interface Shortcut {
  /** As shown: ["Ctrl", "Z"]. */
  keys: readonly string[]
  label: string
  group: string
}

export interface ShortcutsProps {
  open: boolean
  onClose: () => void
  shortcuts: readonly Shortcut[]
}

/** A column of its own that never covers a value. */
export interface AssistantPlaceProps {
  open: boolean
  /** Put the focus on the button that opens it again; the place itself is gone from view. */
  onClose: () => void
  /** Why it cannot answer; the place says so and the rest of the app works. */
  unavailable?: string
  children: ReactNode
}

// ── ui/states/*.tsx (task 15) ───────────────────────────────────────────────

export interface EmptyProps {
  /** What is missing: "Nothing here yet". */
  text: string
  action?: Action
  /** The page "Expert, empty" has two: "Add" and "Choose an example". */
  second?: Action
}

export type LoadingProps =
  | {
      state: 'loading'
      what: string
      /** Shows a placeholder for the named layout; absent uses the default loading view. */
      shape?: 'rows' | 'cards' | 'chart' | 'form'
    }
  /** The read failed. This is not "has not run", and never shows 0 or a tick. */
  | { state: 'unreadable'; what: string; onRetry: () => void }
  | { state: 'notRun'; what: string; action?: Action }

export interface Stage {
  id: string
  /** As a question: "How reliable is the site today?". */
  text: string
  state: 'done' | 'running' | 'waiting' | 'stopped' | 'skipped'
  /** Shows a supporting line under the stage; absent shows the stage alone. */
  detail?: string
}

export interface CalculatingProps {
  stages: readonly Stage[]
  /** 0 to 1; null = not known, and no share is shown. */
  progress: number | null
  /** In words: "about 12 min left"; null = not known. */
  timeLeft: string | null
  mayClose: boolean
  /** Shows a stop button whose label says inputs and the last result stay; absent omits the button. */
  onAbort?: () => void
  /** The stop was asked for and is under way. */
  stopping?: boolean
}

export interface PartlyFinishedProps {
  finished: readonly string[]
  open: readonly string[]
  cause: string
  action?: Action
}

export interface FailedProps {
  title: string
  /** The server's sentence, never a raw error text. */
  cause: string
  /** Shows details as text in an initially closed disclosure; absent omits the disclosure. */
  details?: string
  /** Removes the cause: the red button. */
  fix?: Action
  others?: readonly Action[]
  /** "Your inputs are saved. Nothing was changed." Only when the server says so. */
  kept?: string
  stages?: readonly Stage[]
  toInput?: Action
}

export interface OutOfDateProps {
  /** What changed since the calculation. */
  changed: readonly string[]
  /** Absent for a reader who may not calculate. */
  calculate?: Action
}

export interface GoalStateProps {
  /** "at most 4.4 h a year". */
  goal: string
  value: ShownValue
  range?: string
  worstYear?: string
  /** What is still needed, in words. */
  need?: string
  /** Shows the caller's distance from the goal in words; absent omits the distance. */
  distance?: string
  /** Opens the matching row. */
  onOpen?: () => void
}
export type GoalMissedProps = GoalStateProps
export type NotDecidedProps = GoalStateProps & { why: string }

export interface ViewOnlyProps {
  reason: Exclude<ReadOnlyReason, 'writable'>
  /** The person who holds the lock, when known. */
  holder?: string | null
  onAskPermission?: () => void
}

export interface NoMapServiceProps {
  service: string
  onDiagram?: () => void
  onRetry?: () => void
}

export interface SmallWindowProps {
  /** A folded `StepList`. */
  steps: ReactNode
  /** The one main view. */
  children: ReactNode
}

/** Reading only: takes no callback that changes a value. */
export interface PhonePageProps {
  page: 'projects' | 'site' | 'result' | 'assistant'
  title: string
  /** "To change something, open ... on a computer". */
  note: string
  onBack?: () => void
  children: ReactNode
}
