import type { ShortLivedCells } from '../../../api/types'

const LISTED = 5

/** Whole years as they are; else one decimal below 10 years, none above. */
const yearsText = (v: number) => String(Number.isInteger(v) ? v : v < 10 ? Number(v.toFixed(1)) : Math.round(v))

/** The batteries whose cells the sizing expected to last longer than the finance step does, in whole years. */
export function shortLivedCells(cells: ShortLivedCells[] | null | undefined): ShortLivedCells[] {
  return (cells ?? []).filter(c => Math.round(c.sizing_years) > Math.round(c.finance_years))
}

/** Beside the NPV: the sizing's cell life against the finance step's (issue 05 removes the cause). */
export function CellLifeNote({ cells }: { cells: ShortLivedCells[] | null | undefined }) {
  const shown = shortLivedCells(cells)
  if (shown.length === 0) return null
  const many = shown.length > 1
  const line = (c: ShortLivedCells) =>
    `“${c.asset}”: the sizing assumes that the cells last ${yearsText(c.sizing_years)} years. `
    + `With this use they wear out after ${yearsText(c.finance_years)} years.`
  const outcome = `${many ? 'These batteries' : 'The battery'} may be too large, and the NPV pays for new cells that the sizing did not count.`
  const advice = shown.every(c => c.part === 'energy')
    ? " To size with a shorter life, enter it as the battery's “Energy part: lifetime” and solve again." : ''
  return (
    <div className="space-y-1 text-[11px] text-warn" data-testid="ic-cell-life">
      {many
        ? <>
            {shown.slice(0, LISTED).map(c => <p key={c.asset}>{line(c)}</p>)}
            {shown.length > LISTED && <p>and {shown.length - LISTED} more</p>}
            <p>{outcome}{advice}</p>
          </>
        : <p>{line(shown[0])} {outcome}{advice}</p>}
    </div>
  )
}

/** Under a battery's own size row in Results. */
export function CellLifeRow({ name, cells, columns }:
  { name: string; cells: ShortLivedCells[] | null | undefined; columns: number }) {
  const c = shortLivedCells(cells).find(x => x.asset === name)
  if (!c) return null
  return (
    <tr>
      <td colSpan={columns} className="px-2 pb-1 text-[11px] text-warn" data-testid={`cell-life-${name}`}>
        Sized with cells that last {yearsText(c.sizing_years)} years. With this use they wear out after{' '}
        {yearsText(c.finance_years)} years, so the battery may be too large.
      </td>
    </tr>
  )
}
