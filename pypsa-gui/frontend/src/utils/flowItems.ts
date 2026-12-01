import type { FlowItem } from '../api/flow'
import { componentLabel } from './componentLabels'
import { sectionMeta } from '../layout/flowSections'
import { fieldWord, type FieldWord } from '../catalogue/fieldWords'

/** An item that counts: not acknowledged, in scope, and a to-do or to-check
 *  (not an info line). The one filter for the rail, the sidebar badge, the
 *  section view and the readiness count, so they show one number. */
export function isOpenItem(i: FlowItem): boolean {
  return !i.acknowledged && (i as { in_scope?: boolean }).in_scope !== false && i.severity !== 'info'
}

export function countOpen(items: FlowItem[]): { todo: number; check: number } {
  const open = items.filter(isOpenItem)
  return {
    todo: open.filter(i => i.severity === 'error').length,
    check: open.filter(i => i.severity === 'warning').length,
  }
}

/** "2 to do · 1 to check" (the rail's words); empty when nothing is open. */
export function countWords({ todo, check }: { todo: number; check: number }): string {
  return [todo > 0 && `${todo} to do`, check > 0 && `${check} to check`].filter(Boolean).join(' · ')
}

const plain = (x: string) => x.trim().replace(/:\s*$/, '').toLowerCase()
const startsWithLabel = (message: string, label: string) => plain(message).startsWith(plain(label))

/** The field an item points at, in words: "Connection & grid › Link 'grid_import' › Efficiency".
 *  The field's catalogue plain name is added only when `words` has one: an unlabelled
 *  field shows the entity alone rather than a made-up name. With `message`,
 *  a label the message already opens with is left out. */
export function fieldWords(
  t: Pick<FlowItem['target'], 'section' | 'component' | 'entity' | 'entityLabel'> & { field?: string | null },
  words: FieldWord = fieldWord,
  message?: string,
): string | null {
  const label = t.field ? words(t.field, t.component) ?? null : null
  // A message that already opens with the label ("Connection ramp limit: 4 …")
  // does not need it said again.
  const field = label && message && startsWithLabel(message, label) ? null : label
  if (!t.component && !t.entity && !field) return null
  // A row with display words (a recipe) names the thing by them, never by its raw id.
  const thing = t.entityLabel
    ?? [t.component ? componentLabel(t.component) : null, t.entity ? `“${t.entity}”` : null].filter(Boolean).join(' ')
  return [sectionMeta(t.section).label, thing || null, field].filter(Boolean).join(' › ')
}
