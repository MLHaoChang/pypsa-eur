import type { FoundRow } from './foundTypes'
const LOOK_STATES = new Set(['replaces_typed', 'not_confirmed', 'quote_not_found', 'conflict'])
export function initialIds(rows: readonly FoundRow[]): string[] { return rows.filter(row => row.state === 'new' || row.state === 'replaces').map(row => row.id) }
export function isSelectable(row: FoundRow): boolean { return row.state !== 'same' }
export function reconcileIds(selected: readonly string[], nextIds: readonly string[]) {
  const next = new Set(nextIds); const ids = selected.filter(id => next.has(id)); return { ids, dropped: selected.length - ids.length }
}
export function visibleSelection(selected: readonly string[], rows: readonly FoundRow[], visibleIds: readonly string[]) {
  const available = new Set(rows.map(row => row.id)); const visible = new Set(visibleIds)
  const ids = selected.filter(id => available.has(id)); return { ids, hidden: ids.filter(id => !visible.has(id)).length }
}
export function needsLook(row: FoundRow): boolean { return LOOK_STATES.has(row.state) }
