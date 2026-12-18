/**
 * What an Expert Properties panel shows (spec expert-catalogue §4.2, §4.4): the
 * catalogue's plain groups in their fixed order, each split by depth, narrowed by
 * the in-panel filter and the function lens. Pure, so the rules are tested
 * without rendering:
 *
 * - depth: Essentials ⊂ Basic ⊂ Advanced ⊂ Full detail. Entries deeper than the
 *   chosen depth stay one click away behind a per-group fold ("▸ Advanced (6)"),
 *   so "Expert never shows less than Guided" holds by construction.
 * - lens: keeps the entries the function reads, and never removes an Essentials
 *   entry or a Guided blocker (a required entry).
 * - filter: matches plain name, aliases and short help (and the model name, which
 *   is matched but never shown); a match shows whatever its depth.
 */
import type { CatalogueDepth, CatalogueEntry, CatalogueFunction, CatalogueGroup } from './api'

export const DEPTHS: readonly CatalogueDepth[] = ['essentials', 'basic', 'advanced', 'detail']
export const DEPTH_NAMES: Record<CatalogueDepth, string> = {
  essentials: 'Essentials', basic: 'Basic', advanced: 'Advanced', detail: 'Full detail',
}
export const DEFAULT_DEPTH: CatalogueDepth = 'basic'
const RANK: Record<CatalogueDepth, number> = { essentials: 0, basic: 1, advanced: 2, detail: 3 }

export const depthRank = (d: CatalogueDepth | string): number => RANK[d as CatalogueDepth] ?? RANK.detail
/** Whether `entry` shows at `depth` without opening a fold. */
export const shownAtDepth = (entry: Pick<CatalogueEntry, 'depth'>, depth: CatalogueDepth): boolean =>
  depthRank(entry.depth) <= depthRank(depth)

/** The function lens: one per workbench, never saved with the project. `all` filters nothing. */
export type Lens = 'all' | string

/** An entry the lens must never remove: an Essentials entry, or a Guided blocker (a required entry). */
export function lensKeeps(entry: CatalogueEntry): boolean {
  return entry.depth === 'essentials' || entry.required === true
}

/** Whether `entry` stays in view under `lens`. */
export function inLens(entry: CatalogueEntry, lens: Lens): boolean {
  return lens === 'all' || lens in (entry.functions ?? {}) || lensKeeps(entry)
}

/** Whether `entry` matches the in-panel filter (an empty filter matches everything). */
export function matchesFilter(entry: CatalogueEntry, query: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  return [entry.plain_name, entry.short_help, entry.model_name, ...(entry.aliases ?? [])]
    .some(s => (s ?? '').toLowerCase().includes(q))
}

export interface GroupPlan {
  group: CatalogueGroup
  /** Shown at the chosen depth (or matched by the filter). */
  shown: CatalogueEntry[]
  /** Deeper entries, per depth, behind the group's folds. Empty while a filter runs. */
  folded: { depth: CatalogueDepth; entries: CatalogueEntry[] }[]
}

/**
 * The panel's groups for one asset's entries: fixed group order, entries by `order`,
 * groups with no entry left out. `reveal` names entries to show whatever the depth, lens
 * or filter (a jump from search or a "needs" marker), without changing the saved depth.
 */
export function planGroups(
  groups: readonly CatalogueGroup[], entries: readonly CatalogueEntry[],
  { depth, lens = 'all', filter = '', reveal }: {
    depth: CatalogueDepth; lens?: Lens; filter?: string; reveal?: ReadonlySet<string>
  },
): GroupPlan[] {
  const filtering = filter.trim() !== ''
  const ordered = [...groups].sort((a, b) => a.order - b.order)
  const plans: GroupPlan[] = []
  for (const group of ordered) {
    const mine = entries
      .filter(e => e.group === group.id && ((inLens(e, lens) && matchesFilter(e, filter)) || reveal?.has(e.id)))
      .sort((a, b) => a.order - b.order)
    if (!mine.length) continue
    if (filtering) {
      plans.push({ group, shown: mine, folded: [] })
      continue
    }
    const shown = mine.filter(e => shownAtDepth(e, depth) || reveal?.has(e.id))
    const folded = DEPTHS.filter(d => depthRank(d) > depthRank(depth))
      .map(d => ({ depth: d, entries: mine.filter(e => e.depth === d && !shown.includes(e)) }))
      .filter(f => f.entries.length > 0)
    plans.push({ group, shown, folded })
  }
  return plans
}

/** A value that holds nothing (the form's strings). */
export const isBlankValue = (v: string | undefined): boolean =>
  v === undefined || ['', 'nan', 'null', 'undefined'].includes(v.trim().toLowerCase())

/** Whether a blank entry is missing: nothing stands in for it (no built-in or Generic default). */
export function isMissing(entry: CatalogueEntry, value: string | undefined): boolean {
  if (!isBlankValue(value)) return false
  const d = entry.default
  return !d || d.source === 'none' || d.value === null || d.value === undefined
}

/** The entries `lens` needs that this asset leaves missing (§4.4 readiness), in panel order. */
export function lensNeeds(
  entries: readonly CatalogueEntry[], lens: Lens, valueOf: (e: CatalogueEntry) => string | undefined,
  shown: (e: CatalogueEntry) => boolean = () => true,
): CatalogueEntry[] {
  if (lens === 'all') return []
  return entries.filter(e => e.functions?.[lens] === 'needs' && shown(e) && isMissing(e, valueOf(e)))
}

/** "Load flow needs 2 more" / "Load flow needs 1 more". */
export const needsHeadline = (fn: Pick<CatalogueFunction, 'plain_name'>, n: number): string =>
  `${fn.plain_name} needs ${n} more`
