import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { ShortLivedCells } from '../../../api/types'
import type { BatteryWear } from '../../../api/results'
import { CellLifeNote, UnbuiltBatteryNotes, BatteryCellRows, CellLifeRow, shortLivedCells, wearWords } from './cellLife'

const cells = (asset: string, over: Partial<ShortLivedCells> = {}): ShortLivedCells =>
  ({ asset, part: 'energy', sizing_years: 25, finance_years: 7, ...over })

afterEach(cleanup)

describe('the cell life note', () => {
  it('names one battery with both lives and what to do', () => {
    render(<CellLifeNote cells={[cells('bess')]} />)
    expect(screen.getByTestId('ic-cell-life').textContent).toBe(
      '“bess”: the sizing assumes that the cells last 25 years. With this use they last 7 years. '
      + 'The battery may be too large, and the NPV pays for new cells that the sizing did not count. '
      + 'The sizing now counts the wear of the cells. Solve again to use it.')
  })

  it('names at most five batteries and says the outcome once', () => {
    render(<CellLifeNote cells={['a', 'b', 'c', 'd', 'e', 'f'].map(n => cells(n))} />)
    const text = screen.getByTestId('ic-cell-life').textContent!
    expect(text.match(/the sizing assumes/g)).toHaveLength(5)
    expect(text).toContain('and 1 more')
    expect(text.match(/These batteries may be too large/g)).toHaveLength(1)
  })

  it('leaves the advice out where the cells have no lifetime field of their own', () => {
    render(<CellLifeNote cells={[cells('bess', { part: 'investment' })]} />)
    expect(screen.getByTestId('ic-cell-life').textContent).not.toContain('Solve again')
  })

  it('does not say to solve again where the sizing cannot count the wear', () => {
    render(<CellLifeNote cells={[cells('bess', { sizing_can_count: false })]} />)
    const text = screen.getByTestId('ic-cell-life').textContent
    expect(text).not.toContain('Solve again')
    expect(text).toContain("The sizing cannot count the wear of these cells; see the battery's size in Results.")
    cleanup()
    render(<CellLifeNote cells={[cells('bess'), cells('bess_2', { sizing_can_count: false })]} />)
    expect(screen.getByTestId('ic-cell-life').textContent).toContain('cannot count the wear of “bess_2”; see its size in Results.')
  })

  it('shows nothing without a case, or when both lives are the same whole year', () => {
    expect(shortLivedCells(undefined)).toEqual([])
    expect(shortLivedCells([cells('bess', { sizing_years: 7.4 })])).toEqual([])
    render(<CellLifeNote cells={[]} />)
    expect(screen.queryByTestId('ic-cell-life')).toBeNull()
  })

  it('sits in the battery\'s own row under its size, with one decimal below 10 years', () => {
    render(<table><tbody>
      <CellLifeRow name="bess" cells={[cells('bess', { sizing_years: 9.55 })]} columns={9} />
      <CellLifeRow name="other" cells={[cells('bess')]} columns={9} />
    </tbody></table>)
    expect(screen.getByTestId('cell-life-bess').textContent).toBe(
      'Sized with cells that last 9.6 years. With this use they last 7 years, so the battery may be too large.')
    expect(screen.queryByTestId('cell-life-other')).toBeNull()
  })
})

describe('what the sizing counted for the wear', () => {
  const wear = (o: Partial<BatteryWear> = {}): BatteryWear => ({
    asset: 'bess', stage: null, period: null, mwh: 10, eur_per_year: 120000, life_years: 9.55, stated_years: 25,
    own_cost: 0, may_be_too_small: false, before_mw: null, ...o,
  })

  it('names both lives and the yearly amount in one line, the rest behind Details', () => {
    expect(wearWords('bess', [wear()], undefined)).toEqual({
      line: 'With this use the cells last 9.6 years, not 25. The sizing counts €\u00a0120\u00a0k a year for this wear. '
        + 'It does not count that worn cells store less, so it expects too much from the battery in later years.',
      warnings: [], details: ['This wear cost is not a payment. The investment case uses whole years, and counts that worn cells store less.'],
    })
  })
  it('says nothing where nothing was charged', () => {
    expect(wearWords('bess', [wear({ life_years: 25, eur_per_year: 0 })], undefined)).toBeNull()
    expect(wearWords('other', [wear()], undefined)).toBeNull()
    expect(wearWords('bess', undefined, undefined)).toBeNull()
  })
  it('takes the period with the shortest life', () => {
    const w = wearWords('bess', [wear({ period: 2030, life_years: 12 }), wear({ period: 2035, life_years: 8 })], undefined)!
    expect(w.line).toContain('With this use in 2035 the cells last 8 years')
  })
  it('warns of a very short life, shallow cycles and a running cost of its own, each on its own line', () => {
    const w = wearWords('bess', [wear({ life_years: 2.4, may_be_too_small: true, own_cost: 2 })], undefined)!
    expect(w.warnings).toEqual([
      expect.stringContaining('less than 3 years'), expect.stringContaining('sized too small'), expect.stringContaining('running cost of €\u00a02/MWh')])
  })
  it('gives the size before without blaming the wear for the change', () => {
    const text = wearWords('bess', [wear({ before_mw: 46.8 })], undefined)!.details.join(' ')
    expect(text).toContain('Before this solve the size was 46.8 MW')
    expect(text).toContain('other changes since then also play a part')
  })
  it('names a battery whose wear the sizing could not count, without a life', () => {
    expect(wearWords('bess', [wear()], ['bess'])).toEqual(
      { line: null, details: [], warnings: [expect.stringContaining('Energy part: lifetime')] })
  })
  it('gives the cause Issues gives for a lifetime or rate outside the limits', () => {
    const words = (what: 'lifetime' | 'discount rate', rule: string) =>
      wearWords('bess', undefined, ['bess'], false, true, { bess: { what, rule } })!.warnings
    expect(words('lifetime', 'their lifetime must be 1 to 200 years')).toEqual([
      "The sizing does not count the wear of this battery's cells: their lifetime must be 1 to 200 years. "
      + 'Correct “Energy part: lifetime” on the battery and solve again.'])
    expect(words('discount rate', 'their discount rate must be above -50% and at most 1000% after inflation')).toEqual([
      "The sizing does not count the wear of this battery's cells: their discount rate must be above -50% and at most 1000% after inflation. "
      + 'Correct the discount rate and solve again.'])
  })
  it('gives no advice about fields for a battery that is a store', () => {
    expect(wearWords('bess', undefined, ['bess'], true)!.warnings).toEqual([expect.stringContaining('only for storage units. To count it, model the battery as a storage unit.')])
  })
  it('replaces the older note under the same row', () => {
    render(<table><tbody>
      <BatteryCellRows name="bess" cells={[cells('bess')]} wear={[wear()]} columns={9} />
      <BatteryCellRows name="old" cells={[cells('old')]} columns={9} />
    </tbody></table>)
    expect(screen.queryByTestId('cell-life-bess')).toBeNull()
    expect(screen.getByTestId('cell-wear-bess').textContent).toContain('Details')
    expect(screen.getByTestId('cell-life-old')).toBeTruthy()
    expect(screen.queryByTestId('cell-wear-old')).toBeNull()
  })
  it('gives a battery the solve does not build its size before and its running cost', () => {
    const none = { mwh: 0, life_years: null, eur_per_year: 0, before_mw: 46.8, own_cost: 2 }
    render(<UnbuiltBatteryNotes wear={[wear(none), wear({ asset: 'built' })]} />)
    const text = screen.getByTestId('battery-not-built-bess').textContent
    expect(text).toContain('Before this solve the size was 46.8 MW')
    const cost = screen.getByText(/It has a running cost of € 2\/MWh\..*set it to 0 in Issues and solve again\./)
    expect(cost.className).toContain('text-warn')
    expect(screen.queryByTestId('battery-not-built-built')).toBeNull()
  })
})
