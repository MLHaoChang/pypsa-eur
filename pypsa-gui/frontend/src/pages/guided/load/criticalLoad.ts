/** Pure helpers for describing and ordering critical portions of a load. */
export type CriticalLoadAtYear =
  | { state: 'unknown' }
  | { state: 'known'; mw: number; percent: number }
export type LoadSplit = { mustStayOnMw: number; canWaitMw: number; canSwitchOffMw: number }
export type CriticalLoadYear = { year: number; loadMw: number; criticalMw: number }

export function criticalShareFromMw(_loadMw: number, _criticalMw: number): { mw: number; percent: number } {
  return { mw: 0, percent: 0 }
}

export function criticalShareFromPercent(_loadMw: number, _percent: number): { mw: number; percent: number } {
  return { mw: 0, percent: 0 }
}

export function criticalLoadAtYear(_loadMw: number, _share: number | undefined): CriticalLoadAtYear {
  return { state: 'unknown' }
}

export function firstCriticalLoadViolation(_years: readonly CriticalLoadYear[]): number | null {
  return null
}

export function splitLoad(_loadMw: number, _criticalMw: number): LoadSplit {
  return { mustStayOnMw: 0, canWaitMw: 0, canSwitchOffMw: 0 }
}

export function moveLoad<T>(_loads: readonly T[], _index: number, _direction: -1 | 1): T[] {
  return []
}
