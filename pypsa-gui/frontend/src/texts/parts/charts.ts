// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { GoalVerdict } from '../../ui/contracts'

export const chartWords = {
  notCalculated: 'Not calculated',
  notEntered: 'Not entered',
  loading: 'Loading chart',
  showTable: 'Show data table',
  hideTable: 'Hide data table',
  series: 'Series',
  retry: 'Try again',
  outOfDate: 'Out of date',
  goal: 'Goal',
  outside: 'Outside the chart',
  to: 'to',
  conflict: 'Verdict conflicts with the figures',
}

export const goalWords: Record<GoalVerdict, string> = {
  reached: 'Reached',
  notReached: 'Not reached',
  notDecided: 'Not decided',
  noGoal: 'No goal',
}
