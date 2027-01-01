// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export type EnteredNumber =
  | { kind: 'number'; value: number; readAs?: string }
  | { kind: 'empty' }
  | { kind: 'invalid' }
  | { kind: 'ambiguous'; text: string; whole: string; decimal: string }

const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i
const COMMA_CHOICE = /^[+-]?[1-9]\d{0,2},\d{3}$/
const DOT_TRIPLET = /^[+-]?[1-9]\d{0,2}\.\d{3}$/
const COMMA_GROUPS = /^[+-]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?$/
const DOT_GROUPS = /^[+-]?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?$/
const SPACE_GROUPS = /^[+-]?[1-9]\d{0,2}(?:[ \u00a0\u202f]\d{3})+$/

export const normaliseNumberMinus = (text: string) => text.replace(/^(\s*)−/, '$1-')

/** Read a finite decimal number without guessing at a single grouping comma. */
export function parseEnteredNumber(text: string): EnteredNumber {
  const trimmed = text.trim()
  if (!trimmed) return { kind: 'empty' }

  const signed = normaliseNumberMinus(trimmed)
  let decimal = signed.replace(',', '.')
  if (COMMA_CHOICE.test(signed)) {
    return { kind: 'ambiguous', text: trimmed, whole: signed.replace(',', ''), decimal }
  }

  if (COMMA_GROUPS.test(signed)) decimal = signed.replace(/,/g, '')
  // A single decimal point remains a decimal, even with exactly three fractional digits.
  else if (!DECIMAL.test(decimal) && DOT_GROUPS.test(signed)) decimal = signed.replace(/\./g, '').replace(',', '.')
  else if (SPACE_GROUPS.test(signed)) decimal = signed.replace(/[ \u00a0\u202f]/g, '')

  if (!DECIMAL.test(decimal)) return { kind: 'invalid' }
  const value = Number(decimal)
  if (!Number.isFinite(value)) return { kind: 'invalid' }
  if (decimal !== signed || DOT_TRIPLET.test(signed)) return { kind: 'number', value, readAs: String(value) }
  return { kind: 'number', value }
}
