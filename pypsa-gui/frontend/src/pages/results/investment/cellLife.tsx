import type { BatteryWear, OutOfRange } from '../../../api/results'
import type { ShortLivedCells } from '../../../api/types'
import { fmtPower, fmtPrice } from '../../../utils/format'
import { money } from '../../../utils/money'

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
  // A new solve only helps a battery whose wear the sizing can count.
  const uncounted = shown.filter(c => c.sizing_can_count === false)
  const advice = uncounted.length > 0
    ? ` The sizing cannot count the wear of ${uncounted.length === shown.length ? 'these cells'
      : uncounted.slice(0, LISTED).map(c => `“${c.asset}”`).join(', ')
        + (uncounted.length > LISTED ? ` and ${uncounted.length - LISTED} more` : '')}; see ${uncounted.length > 1 ? 'their sizes' : many ? 'its size' : "the battery's size"} in Results.`
    : shown.every(c => c.part === 'energy') ? ' The sizing now counts the wear of the cells. Solve again to use it.' : ''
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

export interface WearWords {
  /** How long the cells last and what the sizing counted; null where it counted nothing. */
  line: string | null
  warnings: string[]
  details: string[]
}

/** Under a battery's size: what the sizing counted for the wear of its cells. */
export function wearWords(name: string, wear: BatteryWear[] | undefined, notCharged: string[] | undefined, store = false, built = true,
  outOfRange?: Record<string, OutOfRange>): WearWords | null {
  if (notCharged?.includes(name) && store) {
    return { line: null, details: [], warnings: ["The sizing does not count the wear of this battery's cells: it counts wear only for storage units. To count it, model the battery as a storage unit."] }
  }
  const bad = outOfRange?.[name]
  if (notCharged?.includes(name) && bad) {
    return { line: null, details: [], warnings: [`The sizing does not count the wear of this battery's cells: ${bad.rule}. `
      + `Correct ${bad.what === 'lifetime' ? '“Energy part: lifetime” on the battery' : 'the discount rate'} and solve again.`] }
  }
  if (notCharged?.includes(name)) {
    return { line: null, details: [], warnings: ["The sizing does not count the wear of this battery's cells, because the cells have no "
      + 'cost and lifetime of their own. Enter “Energy part: overnight cost” and “Energy part: lifetime” on the battery to count it.'] }
  }
  const mine = (wear ?? []).filter(w => w.asset === name)
  if (mine.length === 0) return null
  // The period or purchase stage with the shortest life.
  const w = mine.reduce((a, b) => (b.life_years ?? Infinity) < (a.life_years ?? Infinity) ? b : a)
  const out: WearWords = { line: null, warnings: [], details: [] }
  if (w.life_years != null && w.life_years < w.stated_years && w.eur_per_year > 0) {
    const when = mine.length > 1 && w.period != null ? ` in ${w.period}` : ''
    out.line = `With this use${when} the cells last ${yearsText(w.life_years)} years, not ${yearsText(w.stated_years)}. `
      + `The sizing counts ${money(w.eur_per_year, 'EUR')} a year for this wear. `
      + 'It does not count that worn cells store less, so it expects too much from the battery in later years.'
    out.details.push('This wear cost is not a payment. The investment case uses whole years, and counts that worn cells store less.')
    if (w.life_years < 3) out.warnings.push("The cells last less than 3 years, so the wear cost is less exact. Check the battery's size and use.")
  }
  if (mine.some(x => x.may_be_too_small)) {
    out.warnings.push('The battery runs in shallow cycles. The wear cost is then too high, and the battery may be sized too small.')
  }
  if (w.own_cost > 0) {
    out.warnings.push(`${built ? 'The battery also' : 'It'} has a running cost of ${fmtPrice(w.own_cost)}. If that stands for wear, wear is counted twice: set it to 0 ${built ? '' : 'in Issues '}and solve again.`)
  }
  if (w.before_mw != null) {
    out.details.push(`Before this solve the size was ${fmtPower(w.before_mw, 1)}. This is the first solve that counts wear; other changes since then also play a part.`)
  }
  return out.line || out.warnings.length || out.details.length ? out : null
}

/** Under a battery's own size row in Results. The wear the sizing counted, else (a result from before it did)
 *  the two cell lives; never both. */
export function BatteryCellRows({ name, cells, wear, notCharged, outOfRange, columns, store }:
  { name: string; cells: ShortLivedCells[] | null | undefined; wear?: BatteryWear[]; notCharged?: string[]
    outOfRange?: Record<string, OutOfRange>; columns: number; store?: boolean }) {
  const words = wearWords(name, wear, notCharged, store, true, outOfRange)
  return (
    <>
      {!words?.line && <CellLifeRow name={name} cells={cells} columns={columns} />}
      {words && (
        <tr>
          <td colSpan={columns} className="px-2 pb-1 text-[11px] text-muted" data-testid={`cell-wear-${name}`}>
            {words.line && <p>{words.line}</p>}
            {words.warnings.map(t => <p key={t} className="text-warn">{t}</p>)}
            {words.details.length > 0 && (
              <details>
                <summary className="cursor-pointer">Details</summary>
                {words.details.map(t => <p key={t}>{t}</p>)}
              </details>
            )}
          </td>
        </tr>
      )}
    </>
  )
}

/** Batteries the solve did not build have no row of their own: the size before, and a running cost that may be wear. */
export function UnbuiltBatteryNotes({ wear }: { wear: BatteryWear[] | undefined }) {
  const names = [...new Set((wear ?? []).map(w => w.asset))].filter(name => wear!.every(w => w.asset !== name || w.mwh < 1e-6))
  const notes = names.flatMap(name => {
    const words = wearWords(name, wear, undefined, false, false)
    return words ? [{ name, words }] : []
  })
  return (
    <>
      {notes.map(({ name, words }) => (
        <p key={name} className="text-[11px] text-muted" data-testid={`battery-not-built-${name}`}>
          <span className="font-mono text-text">{name}</span>: the solve builds none of this battery. {words.details.join(' ')}
          {words.warnings.map(t => <span key={t} className="text-warn"> {t}</span>)}
        </p>
      ))}
    </>
  )
}
