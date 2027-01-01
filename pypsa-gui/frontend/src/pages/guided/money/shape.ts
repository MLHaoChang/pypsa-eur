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

export interface GuidedMoneyData {
  keepLow: 'investment' | 'lifetime'
  years: readonly number[]
  /** Amounts in the project currency, at the stated money year; no yearly multipliers. */
  investmentLimit: Readonly<Partial<Record<number, number | null>>>
  main: readonly Value[]
  more: readonly { id: string; label: string; summary: string; assumed: number; values: readonly Value[] }[]
  expertCount: number
  needed: readonly string[]
  currency: string
  moneyYear: number
  viewOnly?: string
}

export interface GuidedMoneyProps {
  data: GuidedMoneyData
  onKeepLow: (choice: GuidedMoneyData['keepLow']) => void
  onChange: (id: string, value: string | null) => void
  onInvestmentLimit: (year: number, value: number | null) => void
  onUseDefaults: () => void
  onBack: () => void
  onNext: () => void
  onAsk: (question: string) => void
}
