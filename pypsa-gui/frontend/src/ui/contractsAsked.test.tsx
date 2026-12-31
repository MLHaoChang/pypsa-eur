// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The compile-time assertions are checked by `npx tsc --noEmit -p .` from the frontend.

import { it } from 'vitest'
import type {
  CalculatingProps, ChartFrameProps, Column, DataTableProps, FailedProps, GoalBarProps,
  GoalStateProps, LoadingProps, SeriesOverTimeProps, Stage, ValueOverYearsProps,
} from './contracts'

const column = { id: 'cost', label: 'Cost', value: (row: number | null) => row } satisfies Column<number | null>
const columnWithReason = {
  ...column,
  missingReason: (row) => row === null ? 'Awaiting the first calculation.' : undefined,
  onOpen: () => {},
} satisfies Column<number | null>

const table = {
  label: 'Costs', columns: [column], rows: [1], rowId: String, empty: { text: 'No costs' },
} satisfies DataTableProps<number | null>
const tableWithMessages = {
  ...table, rowKind: (row) => row === null ? 'different' : 'total',
  error: 'Costs could not be read.', onRetry: () => {}, outOfDate: 'The inputs changed.',
} satisfies DataTableProps<number | null>

const chart = {
  title: 'Cost', summary: 'Costs by year', x: { label: 'Year', type: 'year' },
  y: { label: 'Cost' }, series: [], empty: 'No costs',
} satisfies ChartFrameProps
const chartWithContent = {
  ...chart, children: <svg />, controls: <button>Show costs</button>,
  error: 'Costs could not be read.', onRetry: () => {}, outOfDate: 'The inputs changed.',
} satisfies ChartFrameProps

const result = { label: 'Cost', value: 2, shown: { text: '2' }, verdict: 'reached' } as const
const goalBar = { label: 'Cost goal', goal: null, after: result } satisfies GoalBarProps
const goalBarWithRanges = {
  ...goalBar, better: 'lower', before: { ...result, range: [1, 3] },
  after: { ...result, range: [1, 2] }, outOfDate: 'The inputs changed.',
} satisfies GoalBarProps

const byYear = {
  label: 'Cost by year', unit: 'EUR', points: [], stageYears: [],
  table: { open: false, onToggle: () => {} }, empty: 'No points',
} satisfies ValueOverYearsProps
const byYearWithOptions = {
  ...byYear, step: 0.5, limits: { min: 0, max: 10 }, form: 'steps',
  editableYears: [2030], onMoving: (_year, _value) => {}, years: { from: 2025, to: 2050 },
  heldWords: 'Held constant', pointsOnly: 'No published points',
  error: 'Costs could not be read.', onRetry: () => {}, outOfDate: 'The inputs changed.',
} satisfies ValueOverYearsProps

const series = { id: 'cost', label: 'Cost', start: '2030-01-01T00:00Z', stepMinutes: 60, values: [1] }
const overTime = {
  label: 'Cost', unit: 'EUR/h', series: [series], timeZone: 'UTC',
  view: 'year', onView: () => {}, empty: 'No costs',
} satisfies SeriesOverTimeProps
const overTimeWithOptions = {
  ...overTime, series: [{ ...series, unit: 'EUR/h', hours: [2] }], sumUnit: 'EUR',
  form: 'line', error: 'Costs could not be read.', onRetry: () => {}, outOfDate: 'The inputs changed.',
} satisfies SeriesOverTimeProps

const loading = { state: 'loading', what: 'Costs' } satisfies LoadingProps
const loadingWithShape = { ...loading, shape: 'chart' } satisfies LoadingProps
const stage = { id: 'cost', text: 'What does it cost?', state: 'running' } satisfies Stage
const stageWithDetail = { ...stage, detail: 'Checking annual costs.' } satisfies Stage
const calculating = {
  stages: [stage], progress: null, timeLeft: null, mayClose: true, onAbort: () => {},
} satisfies CalculatingProps
const calculatingWithoutAbort = {
  stages: [stage], progress: null, timeLeft: null, mayClose: true,
} satisfies CalculatingProps

const failed = { title: 'Calculation failed', cause: 'The solver stopped.' } satisfies FailedProps
const failedWithDetails = { ...failed, details: 'The time limit elapsed.' } satisfies FailedProps
const goalState = { goal: 'At most 2 EUR', value: { text: '3' } } satisfies GoalStateProps
const goalStateWithDistance = { ...goalState, distance: '1 EUR above the goal.' } satisfies GoalStateProps

// @ts-expect-error Out-of-date status requires a reason for the reader.
const badOutOfDate = { ...table, outOfDate: true } satisfies DataTableProps<number | null>
// @ts-expect-error A row is a total, different or plain.
const badRowKind = { ...table, rowKind: () => 'bold' } satisfies DataTableProps<number | null>
// @ts-expect-error The direction must be higher or lower.
const badDirection = { ...goalBar, better: 'more' } satisfies GoalBarProps
// @ts-expect-error A range needs both endpoints.
const badRange = { ...goalBar, after: { ...result, range: [1] } } satisfies GoalBarProps
// @ts-expect-error The sum unit is text.
const badSumUnit = { ...overTime, sumUnit: 5 } satisfies SeriesOverTimeProps

it('provides fixtures for the compile-time contract checks', () => {})
