// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { tableText as words } from '../../texts/parts/table'
import { guardCell } from '../../utils/clipboardTsv'
import { validateAndCoerce, type GridEditContext } from '../../utils/gridEdit'
import type { Cell, FieldInput } from '../contracts'

// The shared validator uses an asset catalog. Give it the generic number
// input's type, without imposing any network asset-specific rules.
const numberInput: GridEditContext = {
  componentClass: 'Table',
  busNames: new Set(),
  catalog: new Map([['value', {
    name: 'value', dtype: 'float64', status: '', varying: false,
    type: 'float', unit: null, description: null, default: null, default_text: '',
  }]]),
}

export const yesNoOptions = [
  { id: 'yes', label: words.yes }, { id: 'no', label: words.no },
]

export function editorText(value: Cell, input: FieldInput): string {
  if (input.type === 'yesNo' && typeof value === 'boolean') return value ? 'yes' : 'no'
  return String(value ?? '')
}

export function validateCell(input: FieldInput, text: string): string | undefined {
  if (input.type === 'number') {
    const trimmed = text.trim()
    const decimal = trimmed.replace(',', '.')
    // The same string can be a decimal comma or an English thousands separator.
    if (/^[+-]?[1-9]\d{0,2},\d{3}$/.test(trimmed)) {
      return words.ambiguousNumber(trimmed, trimmed.replace(',', ''), decimal)
    }
    const result = validateAndCoerce('value', decimal, numberInput)
    return result.ok ? undefined : words.invalidNumber
  }
  if (input.type === 'select' && text && !input.options.some(option => option.id === text && !option.disabled)) {
    return words.invalidOption
  }
  if (input.type === 'yesNo' && text && !/^(?:yes|no|true|false|0|1)$/i.test(text.trim())) {
    return words.invalidOption
  }
  if (input.type === 'date' && text) {
    const parsed = new Date(text)
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text) || !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== text) {
      return words.invalidDate
    }
  }
}

export function clipboardText(value: Cell): string {
  // The shared TSV format is unquoted. Keep text in one cell even if a caller
  // supplies a line break or tab, then guard anything a spreadsheet could run.
  const text = String(value ?? '').replace(/[\r\n\t]/g, ' ')
  if (typeof value === 'string' && text.startsWith("'")) return `'${text}`
  return guardCell(text, typeof value === 'string')
}
