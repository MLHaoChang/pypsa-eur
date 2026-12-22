import type { BatteryWear } from '../../../api/results'
import type { ShortLivedCells } from '../../../api/types'
import { fmtCurrency, fmtPower } from '../../../utils/format'

const LISTED = 5

/** Whole years as they are; else one decimal below 10 years, none above. */
const yearsText = (v: number) => String(Number.isInteger(v) ? v : v < 10 ? Number(v.toFixed(1)) : Math.round(v))

/** The batteries whose cells the sizing expected to last longer than the finance step does, in whole years. */
export function shortLivedCells(cells: ShortLivedCells[] | null | undefined): ShortLivedCells[] {
  return (cells ?? []).filter(c => Math.round(c.sizing_years) > Math.round(c.finance_years))
}

/** Beside the NPV: the sizing's cell life against the finance step's, for a result from before the sizing counted
 *  the wear of the cells. */
export function CellLifeNote({ cells }: { cells: ShortLivedCells[] | null | undefined }) {
  const shown = shortLivedCells(cells)
  if (shown.length === 0) return null
  const many = shown.length > 1
  const line = (c: ShortLivedCells) =>
    `“${c.asset}”: the sizing assumes that the cells last ${yearsText(c.sizing_years)} years. `
    + `With this use they last ${yearsText(c.finance_years)} years.`
  const outcome = `${many ? 'These batteries' : 'The battery'} may be too large, and the NPV pays for new cells that the sizing did not count.`
  const advice = shown.every(c => c.part === 'energy')
    ? ' The sizing now counts the wear of the cells: solve again to use it.' : ''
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
        Sized with cells that last {yearsText(c.sizing_years)} years. With this use they last{' '}
        {yearsText(c.finance_years)} years, so the battery may be too large.
      </td>
    </tr>
  )
}

/** The sentences under a battery's size: what the sizing counted for the wear of its cells. */
export function wearWords(name: string, wear: BatteryWear[] | undefined, notCharged: string[] | undefined): { text: string; warn: boolean } | null {
  if (notCharged?.includes(name)) {
    return { warn: true, text: 'The sizing does not count the wear of its cells, because the cells have no cost and life of their own.' }
  }
  const mine = (wear ?? []).filter(w => w.asset === name)
  if (mine.length === 0) return null
  // The period or purchase stage with the shortest life.
  const w = mine.reduce((a, b) => (b.life_years ?? Infinity) < (a.life_years ?? Infinity) ? b : a)
  const out: string[] = []
  let warn = false
  if (w.life_years != null && w.life_years < w.stated_years && w.eur_per_year > 0) {
    const when = mine.length > 1 && w.period != null ? ` in ${w.period}` : ''
    out.push(`With this use${when} the cells last ${yearsText(w.life_years)} years instead of ${yearsText(w.stated_years)}. `
      + `The sizing counts ${fmtCurrency(w.eur_per_year)} a year for this wear; it is not a payment. The investment case uses whole years.`)
    if (w.life_years < 3) { warn = true; out.push('Below 3 years the counted wear is less exact.') }
  }
  if (mine.some(x => x.may_be_too_small)) {
    warn = true
    out.push('The cycles are shallow, so the counted wear is higher than the real wear and the battery may be too small.')
  }
  if (w.own_cost > 0) {
    warn = true
    out.push(`The battery also has a running cost of ${w.own_cost} €/MWh. If it stands for wear, wear is counted twice: set it to 0 and solve again.`)
  }
  if (w.before_mw != null) {
    out.push(`Before this solve the size was ${fmtPower(w.before_mw, 1)}. This is the first solve that counts wear; other changes since then count too.`)
  }
  return out.length ? { text: out.join(' '), warn } : null
}

/** Under a battery's own size row in Results, for a solve that counted the wear. */
export function CellWearRow({ name, wear, notCharged, columns }:
  { name: string; wear?: BatteryWear[]; notCharged?: string[]; columns: number }) {
  const words = wearWords(name, wear, notCharged)
  if (!words) return null
  return (
    <tr>
      <td colSpan={columns} className={`px-2 pb-1 text-[11px] ${words.warn ? 'text-warn' : 'text-muted'}`} data-testid={`cell-wear-${name}`}>
        {words.text}
      </td>
    </tr>
  )
}
