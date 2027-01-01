import type { FoundList, FoundOverride, FoundRow, OwnNumberRange, FoundState } from './foundTypes'

const LOOK_STATES = new Set<FoundState>(['replaces_typed', 'not_confirmed', 'quote_not_found', 'conflict'])
const STATES = new Set<FoundState>(['new', 'same', 'replaces', 'replaces_typed', 'not_confirmed', 'quote_not_found', 'conflict'])
export const FOUND_ROW_LIMIT = 2000

export function initialIds(rows: readonly FoundRow[]): string[] {
  return rows.filter(row => row.selectable !== false && row.value !== null && (row.state === 'new' || row.state === 'replaces')).map(row => row.id)
}
export function bulkIds(rows: readonly FoundRow[]): string[] {
  return initialIds(rows)
}
export function isSelectable(row: FoundRow): boolean { return row.selectable !== false && row.state !== 'same' }
export function reconcileIds(selected: readonly string[], nextIds: readonly string[]) {
  const next = new Set(nextIds)
  const ids = selected.filter(id => next.has(id))
  return { ids, dropped: selected.length - ids.length }
}
export function visibleSelection(selected: readonly string[], rows: readonly FoundRow[], visibleIds: readonly string[]) {
  const available = new Set(rows.map(row => row.id))
  const visible = new Set(visibleIds)
  const ids = selected.filter(id => available.has(id))
  return { ids, hidden: ids.filter(id => !visible.has(id)).length }
}
export function needsLook(row: FoundRow): boolean { return LOOK_STATES.has(row.state) }
export function targetKey(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(targetKey).join(',')}]`
  if (value && typeof value === 'object') {
    const entries = Object.entries(value).sort(([left], [right]) => left.localeCompare(right))
    return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${targetKey(item)}`).join(',')}}`
  }
  try { return JSON.stringify(value) ?? 'null' } catch { return 'null' }
}

const object = (value: unknown): Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const string = (value: unknown, fallback = ''): string => typeof value === 'string' ? value : fallback
const boundedText = (value: string, limit: number) => Array.from(value).slice(0, limit).join('')
const normalizeRow = (value: unknown, index: number): FoundRow => {
  const row = object(value)
  const candidateState = string(row.state) as FoundState
  const label = boundedText(string(row.label, ''), 200) || 'Unnamed value'
  return {
    id: string(row.id) || `row-${index + 1}`,
    group: string(row.group), target: row.target ?? `row-${index + 1}`, label,
    value: row.value ?? null, unit: typeof row.unit === 'string' ? row.unit : null,
    currency: typeof row.currency === 'string' ? row.currency : null,
    money_year: typeof row.money_year === 'number' && Number.isFinite(row.money_year) ? row.money_year : null,
    now: row.now ?? null, now_known: row.now_known === true, place: object(row.place),
    quote: typeof row.quote === 'string' ? boundedText(row.quote, 600) : null,
    state: STATES.has(candidateState) ? candidateState : 'not_confirmed',
    ticked: row.ticked === true,
    project_unit: typeof row.project_unit === 'string' ? row.project_unit : null,
    suggestion: row.suggestion && typeof row.suggestion === 'object' ? {
      value: (row.suggestion as Record<string, unknown>).value ?? null,
      unit: typeof (row.suggestion as Record<string, unknown>).unit === 'string' ? (row.suggestion as Record<string, unknown>).unit as string : null,
      reason: boundedText(string((row.suggestion as Record<string, unknown>).reason, ''), 600),
    } : null,
    allowed: row.allowed && typeof row.allowed === 'object' ? (() => {
      const range = row.allowed as Record<string, unknown>
      const min = range.min === null ? null : typeof range.min === 'number' && Number.isFinite(range.min) ? range.min : null
      const max = range.max === null ? null : typeof range.max === 'number' && Number.isFinite(range.max) ? range.max : null
      return (range.min === null || min !== null) && (range.max === null || max !== null)
        ? { min, max, unit: typeof range.unit === 'string' ? range.unit : null }
        : null
    })() : null,
    notes: Array.isArray(row.notes) ? row.notes.filter((note): note is string => typeof note === 'string').slice(0, 20) : [],
  }
}
export function normalizeFoundList(value: unknown): FoundList & { overflow: number; inputCount: number } {
  const list = object(value)
  const rows = Array.isArray(list.values) ? list.values : []
  const seenIds = new Set<string>()
  const reservedIds = new Set<string>()
  for (const raw of rows.slice(0, FOUND_ROW_LIMIT)) {
    const id = object(raw).id
    if (typeof id === 'string' && id.length > 0 && !reservedIds.has(id)) reservedIds.add(id)
  }
  const values = rows.slice(0, FOUND_ROW_LIMIT).map((raw, index) => {
    const row = normalizeRow(raw, index)
    const original = object(raw)
    const hasId = typeof original.id === 'string' && original.id.length > 0
    const unique = hasId && !seenIds.has(row.id)
    if (unique) seenIds.add(row.id)
    let normalizedId = row.id
    if (!unique) {
      const base = `invalid-row-${index + 1}`
      normalizedId = base
      let suffix = 2
      while (seenIds.has(normalizedId) || reservedIds.has(normalizedId)) normalizedId = `${base}-${suffix++}`
      seenIds.add(normalizedId)
    }
    return { ...row, id: normalizedId, selectable: unique }
  })
  const leftOut = Array.isArray(list.left_out) ? list.left_out.map(item => object(item)) : []
  const rawCounts = object(list.counts)
  return {
    values, left_out: leftOut,
    counts: Object.fromEntries(Object.entries(rawCounts).map(([group, bucket]) => [group, Object.fromEntries(Object.entries(object(bucket)).filter((entry): entry is [string, number] => typeof entry[1] === 'number' && Number.isFinite(entry[1])))])),
    overflow: Math.max(0, rows.length - FOUND_ROW_LIMIT), inputCount: rows.length,
  }
}

export type OwnNumberFault = 'notAllowed' | 'empty' | 'tooLong' | 'ambiguous' | 'invalid' | 'belowMin' | 'aboveMax'
export function ownNumberFault(text: string, allowed: FoundRow['allowed']): OwnNumberFault | null {
  if (!allowed || !Number.isFinite(allowed.min ?? 0) || !Number.isFinite(allowed.max ?? 0) || (allowed.min === null && allowed.max === null) || (allowed.min !== null && allowed.max !== null && allowed.min > allowed.max)) return 'notAllowed'
  if (!text.trim()) return 'empty'
  if (text.length > 30) return 'tooLong'
  if (text.includes(',')) return 'ambiguous'
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(text)) return 'invalid'
  const value = Number(text)
  if (!Number.isFinite(value)) return 'invalid'
  if (allowed.min !== null && value < allowed.min) return 'belowMin'
  if (allowed.max !== null && value > allowed.max) return 'aboveMax'
  return null
}


export function overrideIsCurrent(row: FoundRow | undefined, choice: FoundOverride): boolean {
  if (!row) return false
  if (choice.kind === 'suggestion') {
    const current = row.suggestion
    return !!current && current.unit === choice.unit && current.reason === choice.reason && targetKey(current.value) === targetKey(choice.value) && ((row.allowed === null || row.allowed === undefined) ? choice.range === null : !!choice.range && sameRange(row.allowed, choice.range))
  }
  const range = row.allowed
  const sameSuggestion = targetKey(row.suggestion ?? null) === targetKey(choice.suggestion)
  return !!range && sameRange(range, choice.range) && sameSuggestion && ownNumberFault(choice.value, range) === null
}

export function sameRange(left: OwnNumberRange, right: OwnNumberRange): boolean {
  return left.min === right.min && left.max === right.max && left.unit === right.unit
}
