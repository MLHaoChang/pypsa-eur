// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { FieldInput, SourceKind } from '../../../ui/contracts'

export interface Value {
  id: string
  label: string
  value: string | null
  unit?: string
  input: FieldInput
  source: SourceKind
  why?: string
  fault?: string
}

export interface MoreValues {
  id: string
  label: string
  summary: string
  values: readonly Value[]
}

export interface GuidedLimitsData {
  main: readonly Value[]
  more: readonly MoreValues[]
  expertCount: number
  needed: readonly string[]
  viewOnly?: string
}

export interface StepActions {
  onChange: (id: string, value: string | null) => void
  onUseDefaults: () => void
  onBack: () => void
  onNext: () => void
  onAsk: (question: string) => void
}
