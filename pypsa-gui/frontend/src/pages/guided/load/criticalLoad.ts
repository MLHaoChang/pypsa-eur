/** Pure helpers for describing and ordering critical portions of a load. */
export type CriticalLoadAtYear =
  | { state: 'unknown' }
  | { state: 'known'; mw: number; percent: number }
export type LoadDisposition = { kind: 'wait'; waitMinutes: number } | { kind: 'switch-off' }
export type LoadSplit = { state: 'unknown'; mustStayOnMw: number } | { state: 'known'; mustStayOnMw: number; canWaitMw: number; canSwitchOffMw: number; waitMinutes?: number }
export type CriticalLoadYear = { year: number; loadMw: number; criticalMw: number }
export type CriticalShare = { mw: number; percent: number }

const finiteNonnegative = (value: number): boolean => Number.isFinite(value) && value >= 0

/** Convert a critical MW quantity into a fraction-of-load view; invalid or out-of-range data is unavailable. */
export function criticalShareFromMw(loadMw: number, criticalMw: number): CriticalShare | null {
  if (!finiteNonnegative(loadMw) || !finiteNonnegative(criticalMw) || criticalMw > loadMw || loadMw === 0 && criticalMw !== 0) return null
  return { mw: criticalMw, percent: loadMw === 0 ? 0 : criticalMw / loadMw * 100 }
}

/** Convert a percentage view into the same MW quantity. Percent is in 0–100 units. */
export function criticalShareFromPercent(loadMw: number, percent: number): CriticalShare | null {
  if (!finiteNonnegative(loadMw) || !finiteNonnegative(percent) || percent > 100) return null
  // Prefer multiply-then-divide: division first can underflow a representable
  // subnormal percentage to zero. If the product overflows, normalize first.
  const product = loadMw * percent
  const mw = percent === 100 ? loadMw : Number.isFinite(product) ? product / 100 : loadMw * (percent / 100)
  return finiteNonnegative(mw) ? { mw, percent } : null
}

/** Missing or malformed persisted shares stay unknown; numeric zero is a known decision. */
export function criticalLoadAtYear(loadMw: number, share: number | undefined): CriticalLoadAtYear {
  if (!finiteNonnegative(loadMw) || !finiteNonnegative(share as number) || (share as number) > 1) return { state: 'unknown' }
  const mw = loadMw * (share as number)
  if (!Number.isFinite(mw)) return { state: 'unknown' }
  return { state: 'known', mw, percent: loadMw === 0 ? 0 : (share as number) * 100 }
}

/** Return the chronologically first year where known critical MW exceeds load MW. */
export function firstCriticalLoadViolation(years: readonly CriticalLoadYear[]): number | null {
  const ordered = [...years].sort((a, b) => a.year - b.year)
  for (const row of ordered) {
    if (![row.year, row.loadMw, row.criticalMw].every(Number.isFinite) || row.loadMw < 0 || row.criticalMw < 0) continue
    if (row.criticalMw > row.loadMw) return row.year
  }
  return null
}

/** Split a load only after an explicit disposition; waiting requires a positive duration in minutes. */
export function splitLoad(loadMw: number, criticalMw: number, disposition?: LoadDisposition): LoadSplit {
  if (!finiteNonnegative(loadMw) || !finiteNonnegative(criticalMw) || criticalMw > loadMw) {
    throw new RangeError('Load and critical MW must be finite, nonnegative, and critical MW cannot exceed load MW.')
  }
  if (!disposition) return { state: 'unknown', mustStayOnMw: criticalMw }
  if (disposition.kind === 'wait') {
    if (!Number.isFinite(disposition.waitMinutes) || disposition.waitMinutes <= 0) return { state: 'unknown', mustStayOnMw: criticalMw }
    return { state: 'known', mustStayOnMw: criticalMw, canWaitMw: loadMw - criticalMw, canSwitchOffMw: 0, waitMinutes: disposition.waitMinutes }
  }
  return { state: 'known', mustStayOnMw: criticalMw, canWaitMw: 0, canSwitchOffMw: loadMw - criticalMw }
}

/** Move an item one position earlier (-1) or later (+1), preserving the input at boundaries. */
export function moveLoad<T>(loads: readonly T[], index: number, direction: -1 | 1): T[] {
  const result = [...loads]
  const target = index + direction
  if (!Number.isInteger(index) || index < 0 || index >= result.length || target < 0 || target >= result.length) return result
  ;[result[index], result[target]] = [result[target], result[index]]
  return result
}
