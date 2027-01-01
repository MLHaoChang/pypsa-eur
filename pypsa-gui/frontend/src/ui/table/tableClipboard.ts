// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { enteredNumberMessage } from '../../texts/parts/number'
import { tableText as words } from '../../texts/parts/table'
import { guardCell } from '../../utils/clipboardTsv'
import { parseInfinityToken } from '../../utils/gridEdit'
import { normaliseNumberMinus, parseEnteredNumber } from '../../utils/parseEnteredNumber'
import type { Cell, FieldInput } from '../contracts'

export const yesNoOptions = [
  { id: 'yes', label: words.yes }, { id: 'no', label: words.no },
]

export function editorText(value: Cell, input: FieldInput): string {
  if (input.type === 'yesNo' && typeof value === 'boolean') return value ? 'yes' : 'no'
  return String(value ?? '')
}

export function prepareCell(input: FieldInput, text: string): { text: string; fault?: string; help?: string } {
  if (input.type === 'number') {
    const number = parseEnteredNumber(text)
    if (number.kind === 'number') {
      return { text: number.readAs ?? normaliseNumberMinus(text), help: enteredNumberMessage(number) }
    }
    if (number.kind === 'ambiguous' || (number.kind === 'invalid' && !parseInfinityToken(text))) {
      return { text, fault: enteredNumberMessage(number) }
    }
  }
  if (input.type === 'select' && text && !input.options.some(option => option.id === text && !option.disabled)) {
    return { text, fault: words.invalidOption }
  }
  if (input.type === 'yesNo' && text && !/^(?:yes|no|true|false|0|1)$/i.test(text.trim())) {
    return { text, fault: words.invalidOption }
  }
  if (input.type === 'date' && text) {
    const parsed = new Date(text)
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text) || !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== text) {
      return { text, fault: words.invalidDate }
    }
  }
  return { text }
}

export function clipboardText(value: Cell): string {
  // The shared TSV format is unquoted. Keep text in one cell even if a caller
  // supplies a line break or tab, then guard anything a spreadsheet could run.
  const text = String(value ?? '').replace(/[\r\n\t]/g, ' ')
  if (typeof value === 'string' && text.startsWith("'")) return `'${text}`
  return guardCell(text, typeof value === 'string')
}
