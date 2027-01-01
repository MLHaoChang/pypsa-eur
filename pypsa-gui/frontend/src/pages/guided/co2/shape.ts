// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { GuidedLimitsData, StepActions } from '../limits/shape'

export type Goal = 'none' | 'share' | 'tonnes'

export interface GuidedCo2Data extends GuidedLimitsData {
  goal: Goal
  years: readonly number[]
  byYear: Readonly<Partial<Record<number, string | null>>>
}

export interface GuidedCo2Props extends StepActions {
  data: GuidedCo2Data
  onGoal: (goal: Goal, preset?: number) => void
  /** Null denotes an annual value with no planning year selected. */
  onYear: (year: number | null, value: string | null) => void
}
