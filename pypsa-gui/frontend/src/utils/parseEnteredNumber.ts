// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
type EnteredNumber =
  | { kind: 'number'; value: number }
  | { kind: 'empty' }
  | { kind: 'invalid' }
  | { kind: 'ambiguous'; text: string; whole: string; decimal: string }

/** Parse decimal input without interpreting a possible thousands comma. */
export function parseEnteredNumber(text: string): EnteredNumber {
  const trimmed = text.trim()
  if (!trimmed) return { kind: 'empty' }
  const decimal = trimmed.replace(',', '.')
  if (/^[+-]?[1-9]\d{0,2},\d{3}$/.test(trimmed)) {
    return { kind: 'ambiguous', text: trimmed, whole: trimmed.replace(',', ''), decimal }
  }
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(decimal)) return { kind: 'invalid' }
  const value = Number(decimal)
  return Number.isFinite(value) ? { kind: 'number', value } : { kind: 'invalid' }
}
