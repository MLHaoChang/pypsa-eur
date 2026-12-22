/** E4-01: the outage table's words when the unit sizes were rounded for it, from the ranges in its
 *  metrics. Each place names only the figures it shows, at the digits it shows them with. */
export interface CoptRange {
  lole_hours: [number, number]
  eue_mwh: [number, number]
}

export interface ShownFigure { name: string; unit: string; ends: [number, number]; format: (v: number) => string }

const WHY = 'The unit sizes are rounded for this table, because they add up to too many different totals'

export function roundedSizesText(figures: ShownFigure[] = []): string {
  const shown = figures
    .map(f => ({ ...f, lo: f.format(f.ends[0]), hi: f.format(f.ends[1]) }))
    .filter(f => f.lo !== f.hi)
  if (!shown.length) return `${WHY}; the higher figures are shown.`
  const ranges = shown.map((f, i) =>
    `${i === 0 ? `The ${f.name} is` : `the ${f.name}`} between ${f.lo} and ${f.hi} ${f.unit}`)
  return `${WHY}. ${ranges.join(' and ')}; the higher figures are shown.`
}

/** For a table whose rows show no note of their own. */
export const OPEN_ORDER_TEXT = 'Units with nearly equal values may stand in a different order.'
