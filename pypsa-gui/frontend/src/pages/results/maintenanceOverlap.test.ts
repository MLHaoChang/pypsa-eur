// DC chain 72 PR 2d: the pure overlap functions behind the editor's "Overlap" key.
import { describe, expect, it } from 'vitest'
import { crossOverlap, sameElementOverlaps } from './maintenanceOverlap'

const w = (component: string, start_h: number, end_h: number) => ({ component, start_h, end_h })

describe('crossOverlap', () => {
  it('finds none for adjacent days of two elements', () => {
    expect(crossOverlap([w('a', 0, 24), w('b', 24, 48)])).toEqual({ pairs: [], totalHours: 0 })
  })
  it('gives the hours two elements are out together, by pair', () => {
    const r = crossOverlap([w('a', 0, 72), w('b', 24, 96)])
    expect(r.totalHours).toBe(48)
    expect(r.pairs).toEqual([{ a: 'a', b: 'b', spans: [[24, 72]] }])
  })
  it('counts an hour once when three elements are out', () => {
    const r = crossOverlap([w('a', 0, 48), w('b', 0, 48), w('c', 0, 24)])
    expect(r.totalHours).toBe(48)
    expect(r.pairs).toHaveLength(3)
  })
  it('does not count one element against itself, and merges its own windows', () => {
    expect(crossOverlap([w('a', 0, 48), w('a', 24, 72)])).toEqual({ pairs: [], totalHours: 0 })
    expect(crossOverlap([w('a', 0, 48), w('a', 48, 72), w('b', 0, 72)]).pairs[0].spans).toEqual([[0, 72]])
  })
  it('skips an unreadable window until it is valid', () => {
    expect(crossOverlap([w('a', -1, 24), w('b', 0, 24)]).pairs).toEqual([])
  })
})

describe('sameElementOverlaps', () => {
  it('names the rows of one element that overlap', () => {
    expect(sameElementOverlaps([w('a', 0, 48), w('b', 0, 48), w('a', 24, 72)]))
      .toEqual([{ component: 'a', first: 1, second: 3 }])
  })
  it('lets adjacent windows of one element stand', () => {
    expect(sameElementOverlaps([w('a', 0, 24), w('a', 24, 48)])).toEqual([])
  })
})
