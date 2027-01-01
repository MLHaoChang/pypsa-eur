// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { SourceKind } from '../../../ui/contracts'

export interface EnergyRow {
  id: string
  label: string
  unit: string
  isNew: boolean
  today: number | null
  byYear: Record<number, number | null>
  source: SourceKind
}

export interface EnergyFlow {
  id: string
  label: string
  gwh: number
  carbonFree: boolean
  carrier?: string
}

export interface EnergyYear {
  sources: EnergyFlow[]
  uses: EnergyFlow[]
}

export interface ResultEnergyData {
  years: number[]
  today: boolean
  loads: EnergyRow[]
  equipment: EnergyRow[]
  /** Annual investment in million euros, as in the result table. */
  investment: Record<number, number | null>
  energy: Record<number, EnergyYear>
  outOfDate?: string
  viewOnly?: string
}
