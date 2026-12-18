// DC chain 72 PR 2d: the maintenance editor's "Overlap" key. Pure functions over the windows'
// hours, so the key is recomputed on every edit with no server call.
import type { MaintenanceWindow } from '../../api/simulation'

export type Span = [number, number]
export interface PairOverlap { a: string; b: string; spans: Span[] }
export interface SameElement { component: string; first: number; second: number }

const usable = (w: MaintenanceWindow) => Number.isFinite(w.start_h) && Number.isFinite(w.end_h) && w.start_h >= 0 && w.end_h > w.start_h

/** One element's windows merged into disjoint spans (end excluded). */
function union(spans: Span[]): Span[] {
  const out: Span[] = []
  for (const [s, e] of [...spans].sort((x, y) => x[0] - y[0])) {
    const last = out[out.length - 1]
    if (last && s <= last[1]) last[1] = Math.max(last[1], e)
    else out.push([s, e])
  }
  return out
}

/** Hours in which two different elements are out, by pair, and the hours in which two or more are out in all. */
export function crossOverlap(windows: MaintenanceWindow[]): { pairs: PairOverlap[]; totalHours: number } {
  const by = new Map<string, Span[]>()
  for (const w of windows.filter(usable)) by.set(w.component, [...(by.get(w.component) ?? []), [w.start_h, w.end_h]])
  const merged = [...by].map(([c, sp]) => [c, union(sp)] as const)
  const pairs: PairOverlap[] = []
  for (let i = 0; i < merged.length; i++) {
    for (let j = i + 1; j < merged.length; j++) {
      const spans: Span[] = []
      for (const [s1, e1] of merged[i][1]) for (const [s2, e2] of merged[j][1]) {
        const s = Math.max(s1, s2), e = Math.min(e1, e2)
        if (e > s) spans.push([s, e])
      }
      if (spans.length) pairs.push({ a: merged[i][0], b: merged[j][0], spans: union(spans) })
    }
  }
  // Hours with 2 or more distinct elements out: a sweep over the element-merged spans.
  const edges: [number, number][] = merged.flatMap(([, sp]) => sp.flatMap(([s, e]) => [[s, 1], [e, -1]] as [number, number][]))
  edges.sort((x, y) => x[0] - y[0] || x[1] - y[1])
  let depth = 0, at = 0, totalHours = 0
  for (const [h, d] of edges) {
    if (depth >= 2) totalHours += h - at
    depth += d; at = h
  }
  return { pairs, totalHours }
}

/** Windows of one element that overlap each other (1-based row numbers); the engine refuses these. */
export function sameElementOverlaps(windows: MaintenanceWindow[]): SameElement[] {
  const out: SameElement[] = []
  windows.forEach((a, i) => {
    if (!usable(a)) return
    for (let j = i + 1; j < windows.length; j++) {
      const b = windows[j]
      if (usable(b) && a.component === b.component && Math.max(a.start_h, b.start_h) < Math.min(a.end_h, b.end_h)) {
        out.push({ component: a.component, first: i + 1, second: j + 1 }); return
      }
    }
  })
  return out
}
