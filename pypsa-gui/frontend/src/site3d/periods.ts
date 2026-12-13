// The staged build-out on the 3D site: which components exist by which period.
// A component's `build_year` (0 = existing) is its period; no three, no React.

export interface BuiltRow { build_year?: number | null }

const yearOf = (r: BuiltRow): number => Number(r.build_year ?? 0) || 0

/** The distinct periods in the rows, ascending; 0 (existing) first when any row has it. Fewer than two = no slider. */
export function periodYears(rows: readonly BuiltRow[]): number[] {
  return [...new Set(rows.map(yearOf))].sort((a, b) => a - b)
}

/** The slider's words: the first stop reads "Existing". */
export const periodLabel = (year: number): string => (year <= 0 ? 'Existing' : String(year))

/** Keys (`Class:name`) of the objects built after `year`; `null` year = every period shown. */
export function hiddenKeys(
  objects: readonly { type: string; name: string }[],
  rowOf: (type: string, name: string) => BuiltRow | undefined,
  year: number | null,
): Set<string> {
  const out = new Set<string>()
  if (year == null) return out
  for (const o of objects) {
    const r = rowOf(o.type, o.name)
    if (r && yearOf(r) > year) out.add(`${o.type}:${o.name}`)
  }
  return out
}
