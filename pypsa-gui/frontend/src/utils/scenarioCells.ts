import { guardCell, parseTsv, resolvePasteShape, unguardCell } from './clipboardTsv'
import { coerceForColumn } from './coerce'

type Value = number | string | boolean

export type Cell =
  | { kind: 'same' }
  | { kind: 'value'; value: Value }
  | { kind: 'percent'; percent: number }
  | { kind: 'amount'; amount: number }

export type Column = { type: 'number' | 'text' | 'boolean'; unit?: string }

export const MESSAGES = {
  percentSign: 'Write +20 % or -20 %.',
  commaReadings: (whole: string, fraction: string) => `Write ${whole} or ${fraction}.`,
  decimalPoint: (example: string) => `Use a decimal point. For example, write ${example}.`,
  unit: (unit?: string) => unit
    ? `Use ${unit} for this column.`
    : 'Enter a number without a unit.',
  finite: 'Enter a finite number.',
  number: 'Enter a number.',
  boolean: 'Enter true or false.',
  adjustmentType: 'Percent and amount changes require a number column.',
  percentMinimum: 'A percent change must be at least -100 %.',
  pasteTarget: 'There is no column at the paste target.',
}

type Failure = { ok: false; why: string }
type ParseResult = { ok: true; cell: Cell } | Failure

const same = /^(?:=|base|same)?$/i
const decimal = String.raw`(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?`
const signedDecimal = new RegExp(`^[+-]?${decimal}$`, 'i')
const numericPrefix = new RegExp(String.raw`^([+-]?${decimal})(?:\s+|(?=[^\d\s.,]))(\S.*)$`, 'i')
const decimalComma = /^[+-]?\s*\d+,\d+(?:e[+-]?\d+)?/i
const radixNumber = /^[+-]?0(?:x[0-9a-f]+|b[01]+|o[0-7]+)$/i
const nonFinite = /^[+-]?\s*(?:nan|infinity)$/i

function accept(cell: Cell): ParseResult {
  return { ok: true, cell }
}

function refuse(why: string): Failure {
  return { ok: false, why }
}

function relativeNumber(text: string): string {
  return text.replace(/^([+-])\s+/, '$1')
}

function looksLikeAdjustment(text: string): boolean {
  if (text.endsWith('%')) {
    const operand = text.slice(0, -1).trimEnd()
    return signedDecimal.test(relativeNumber(operand)) || decimalComma.test(operand) || nonFinite.test(operand)
  }
  return /^[+-]/.test(text) && (signedDecimal.test(text) || decimalComma.test(text))
}

function parseText(text: string): string {
  // A quoted string preserves whitespace and values such as "base" or "+5".
  if (text.startsWith('"') && text.endsWith('"')) {
    try {
      const literal: unknown = JSON.parse(text)
      if (typeof literal === 'string') return literal
    } catch {
      // Text with unmatched or unescaped quotes is ordinary literal text.
    }
  }
  return text
}

function parseNumber(text: string, unit?: string): ParseResult {
  const absolute = /^value\s+/i.test(text)
  const operand = absolute ? text.replace(/^value\s+/i, '') : text
  const isPercent = !absolute && operand.endsWith('%')
  const numericText = isPercent ? operand.slice(0, -1).trimEnd() : operand

  if (decimalComma.test(numericText)) {
    // Only offer corrections that this column can actually parse.
    if (text.indexOf(',') !== text.lastIndexOf(',')) return refuse(MESSAGES.number)
    const fraction = text.replace(',', '.')
    if (!parseNumber(fraction, unit).ok) return refuse(MESSAGES.number)
    const grouped = /,(\d{3})(?!\d)/.exec(text)
    if (grouped) {
      const whole = text.replace(',', '')
      if (!parseNumber(whole, unit).ok) return refuse(MESSAGES.number)
      const digits = grouped[1].replace(/0+$/, '')
      const short = text.replace(grouped[0], digits ? `.${digits}` : '')
      return refuse(MESSAGES.commaReadings(whole, short))
    }
    return refuse(MESSAGES.decimalPoint(fraction))
  }
  if (isPercent && !/^[+-]/.test(numericText) && signedDecimal.test(numericText)) {
    return refuse(MESSAGES.percentSign)
  }

  let digits = isPercent ? relativeNumber(numericText) : numericText
  if (radixNumber.test(digits)) return refuse(MESSAGES.number)
  if (!signedDecimal.test(digits) && !nonFinite.test(digits)) {
    const withUnit = isPercent ? null : numericPrefix.exec(digits)
    if (!withUnit) return refuse(MESSAGES.number)
    if (withUnit[2] !== unit) return refuse(MESSAGES.unit(unit))
    digits = withUnit[1]
  }

  const number = coerceForColumn(digits, 0)
  if (typeof number !== 'number') return refuse(MESSAGES.finite)
  if (isPercent) {
    if (number < -100) return refuse(MESSAGES.percentMinimum)
    return accept({ kind: 'percent', percent: number })
  }
  return !absolute && /^[+-]/.test(digits)
    ? accept({ kind: 'amount', amount: number })
    : accept({ kind: 'value', value: number })
}

export function parseCell(input: string, column: Column): ParseResult {
  const text = input.trim()
  if (same.test(text)) return accept({ kind: 'same' })
  if (column.type === 'number') return parseNumber(text, column.unit)
  if (looksLikeAdjustment(text)) return refuse(MESSAGES.adjustmentType)
  if (column.type === 'text') {
    return accept({ kind: 'value', value: parseText(text) })
  }
  const value = coerceForColumn(text.toLowerCase(), false)
  return typeof value === 'boolean' ? accept({ kind: 'value', value }) : refuse(MESSAGES.boolean)
}

function numericText(number: number): string {
  return Object.is(number, -0) ? '-0' : String(number)
}

function signedText(number: number): string {
  const text = numericText(number)
  return text.startsWith('-') ? text : `+${text}`
}

/** Canonical editor text for a valid cell in its column. */
export function formatCell(cell: Cell, column: Column): string {
  switch (cell.kind) {
    case 'same': return '='
    case 'percent': return `${signedText(cell.percent)} %`
    case 'amount': return signedText(cell.amount)
    case 'value': {
      const { value } = cell
      if (typeof value === 'number') {
        const text = numericText(value)
        // A leading sign alone would make a negative absolute value an amount.
        return text.startsWith('-') ? `value ${text}` : text
      }
      if (typeof value === 'boolean') return String(value)
      if (column.type === 'text' && (
        value.trim() !== value || same.test(value) || looksLikeAdjustment(value)
        || value.startsWith('"') || value.startsWith("'")
        || /[\r\n\t]/.test(value) || guardCell(value, true) !== value
      )) {
        return JSON.stringify(value)
      }
      return value
    }
  }
}

export function resolve(cell: Cell, parentValue: Value | null | undefined): Value | null {
  if (cell.kind === 'same') return parentValue ?? null
  if (cell.kind === 'value') return cell.value
  if (typeof parentValue !== 'number' || !Number.isFinite(parentValue)) return null

  // Match the server's operation order exactly at inclusive numeric limits.
  const result = cell.kind === 'percent'
    ? parentValue * ((100 + cell.percent) / 100)
    : parentValue + cell.amount
  return Number.isFinite(result) ? result : null
}

type FillResult = { ok: true; cells: Cell[] } | (Failure & { at: number })

/** If a step includes tabs, use the spreadsheet delimiter for that step. */
export function fillRow(base: Cell, steps: string[], column?: Column): FillResult {
  let type: Column['type'] = 'number'
  if (base.kind === 'value') {
    if (typeof base.value === 'string') type = 'text'
    if (typeof base.value === 'boolean') type = 'boolean'
  }
  const target = column ?? { type }
  const cells: Cell[] = []
  for (const step of steps.flatMap(step => {
    if (step.includes('\t')) return step.split('\t')
    // Keep a digit-to-digit comma in a numeric token so it receives the
    // decimal-point message. A space after the comma makes it a separator.
    return step.split(target.type === 'number' ? /(?<!\d),|,(?!\d)/ : ',')
  })) {
    if (step.trim().toLowerCase() === 'base') {
      cells.push(base)
      continue
    }
    const result = parseCell(step, target)
    if (!result.ok) return { ...result, at: cells.length }
    cells.push(result.cell)
  }
  return { ok: true, cells }
}

export function combinations(rowA: Cell[], rowB: Cell[], limit: number): { a: number; b: number }[] | { tooMany: number } {
  const count = rowA.length * rowB.length
  if (count > limit) return { tooMany: count }
  return rowA.flatMap((_, a) => rowB.map((_, b) => ({ a, b })))
}

type Position = { row: number; col: number }
type PasteResult = {
  /** Ask once before applying a block containing signed numeric amounts. */
  cells: (Position & { cell: Cell; ambiguous?: true })[]
  refused: (Position & { why: string })[]
}

function parsePastedCell(raw: string, column: Column): ParseResult {
  const text = raw.trim()
  if (same.test(text) || looksLikeAdjustment(text)) return parseCell(text, column)

  // Text from the clipboard is data. Remove the spreadsheet escape only from
  // text columns and keep formula-prefixed entries literal when decoding them.
  const isText = column.type === 'text'
  const unguarded = unguardCell(text, isText)
  const guarded = guardCell(unguarded, true)
  if (isText && guarded !== unguarded) {
    return accept({ kind: 'value', value: unguardCell(guarded, true) })
  }
  return parseCell(text, column)
}

export function pasteBlock(text: string, at: Position, columns: readonly Column[]): PasteResult {
  const result: PasteResult = { cells: [], refused: [] }
  if (!Number.isSafeInteger(at.row) || at.row < 0
      || !Number.isSafeInteger(at.col) || at.col < 0 || at.col >= columns.length) {
    result.refused.push({ ...at, why: MESSAGES.pasteTarget })
    return result
  }
  const matrix = parseTsv(text)
  const shape = resolvePasteShape(matrix, matrix.length, columns.length - at.col)
  if (shape.kind === 'reject') {
    result.refused.push({ ...at, why: shape.message })
    return result
  }

  for (const [r, entries] of matrix.entries()) {
    for (const [c, raw] of entries.entries()) {
      const position = { row: at.row + r, col: at.col + c }
      const column = columns[position.col]
      if (!column) {
        result.refused.push({ ...position, why: MESSAGES.pasteTarget })
        continue
      }
      const parsed = parsePastedCell(raw, column)
      if (!parsed.ok) result.refused.push({ ...position, why: parsed.why })
      else if (parsed.cell.kind === 'amount') result.cells.push({ ...position, cell: parsed.cell, ambiguous: true })
      else result.cells.push({ ...position, cell: parsed.cell })
    }
  }
  return result
}

export function nextName(existing: string[], wanted: string): string {
  const used = new Set(existing.map(name => name.trim().toLowerCase()))
  const name = wanted.trim() || 'Scenario'
  let candidate = name
  for (let suffix = 2; used.has(candidate.toLowerCase()); suffix++) {
    candidate = `${name} ${suffix}`
  }
  return candidate
}

type ServerCell = { op: 'value'; value: Value } | { op: 'amount' | 'percent'; value: number }

/** One column's scalar edits. The server inherits every omitted row from the parent. */
export function toServerCells(cells: Readonly<Record<string, Cell>>): Record<string, ServerCell> {
  const entries: [string, ServerCell][] = []
  for (const [row, cell] of Object.entries(cells)) {
    switch (cell.kind) {
      case 'same': break
      case 'value': entries.push([row, { op: 'value', value: cell.value }]); break
      case 'amount': entries.push([row, { op: 'amount', value: cell.amount }]); break
      case 'percent': entries.push([row, { op: 'percent', value: cell.percent }]); break
    }
  }
  return Object.fromEntries(entries)
}
