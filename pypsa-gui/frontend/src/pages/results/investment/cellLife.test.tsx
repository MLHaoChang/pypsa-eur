import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import type { ShortLivedCells } from '../../../api/types'
import { CellLifeNote, CellLifeRow, shortLivedCells } from './cellLife'

const cells = (asset: string, over: Partial<ShortLivedCells> = {}): ShortLivedCells =>
  ({ asset, part: 'energy', sizing_years: 25, finance_years: 7, ...over })

afterEach(cleanup)

describe('the cell life note', () => {
  it('names one battery with both lives and what to do', () => {
    render(<CellLifeNote cells={[cells('bess')]} />)
    expect(screen.getByTestId('ic-cell-life').textContent).toBe(
      '“bess”: the sizing assumes that the cells last 25 years. With this use they wear out after 7 years. '
      + 'The battery may be too large, and the NPV pays for new cells that the sizing did not count. '
      + 'To size with a shorter life, enter it as the battery\'s “Energy part: lifetime” and solve again.')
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
    expect(screen.getByTestId('ic-cell-life').textContent).not.toContain('Energy part: lifetime')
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
      'Sized with cells that last 9.6 years. With this use they wear out after 7 years, so the battery may be too large.')
    expect(screen.queryByTestId('cell-life-other')).toBeNull()
  })
})
