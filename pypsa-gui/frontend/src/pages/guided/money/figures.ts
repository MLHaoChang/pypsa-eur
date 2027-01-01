// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { guidedMoney as words } from '../../../texts/pages/guidedMoney'
import type { GuidedMoneyData } from './shape'

export const MILLION = 1_000_000

function decimal(text: string): number {
  return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) ? Number(text) : NaN
}

export function valueFault(id: string, value: string | null, numeric: boolean): string | undefined {
  if (value === null) return
  const amount = decimal(value)
  switch (id) {
    case 'interest': return amount > -100 && amount <= 100 ? undefined : words.interestBounds
    case 'inflation': return Number.isFinite(amount) && amount > -100 ? undefined : words.inflationBounds
    case 'tax': return amount >= 0 && amount <= 100 ? undefined : words.taxBounds
    case 'grants':
    case 'yearlyCostLimit':
    case 'investmentLimit':
      return amount >= 0 && Number.isFinite(amount * MILLION) ? undefined : words.nonnegative
    default: return numeric && !Number.isFinite(amount) ? words.number : undefined
  }
}

export function readOnlyMoney(interest: string | null, inflation: string | null) {
  const r = interest === null || valueFault('interest', interest, true) ? null : decimal(interest) / 100
  const i = inflation === null || valueFault('inflation', inflation, true) ? null : decimal(inflation) / 100
  return {
    real: r === null || i === null ? null : ((1 + r) / (1 + i) - 1) * 100,
    annual: r === null ? null : r === 0 ? MILLION / 20 : MILLION * r / -Math.expm1(-20 * Math.log1p(r)),
  }
}

export function givenLimit(data: GuidedMoneyData, year: number): number | null {
  const value = data.investmentLimit[year]
  return value != null && Number.isFinite(value) && value >= 0 ? value : null
}

export function limitSummary(data: GuidedMoneyData, unit: string): string {
  const limits = data.years.map(year => givenLimit(data, year)).filter(value => value !== null)
  if (!limits.length) return words.noLimits
  const total = limits.reduce((sum, value) => sum + value, 0) / MILLION
  const figure = Number.isFinite(total)
    ? words.total(`${total.toLocaleString('en', { maximumSignificantDigits: 8 })} ${unit}`)
    : words.totalUnavailable
  return `${words.limitedYears(limits.length, data.years.length)}, ${figure}`
}
