import { describe, expect, it } from 'vitest'
import { fitReport, type FitObject } from './fit'
import type { Site } from './types'

const boundary: Site['boundary'] = [[0, 0], [0.002, 0], [0.002, 0.002], [0, 0.002]]
const site: Site = {
  id: 's', name: 'S', buses: [], boundary, origin: { lng: 0.001, lat: 0.001 }, placements: {},
  away: { units: ['Generator:wind_farm'], boundary },
}
const obj = (key: string, side: number): FitObject => ({ key, origin: [0, 0], footprint: [side, side], heading: 0, areaM2: side * side })
const objects = [obj('Generator:wind_farm', 3000), obj('Generator:rooftop_pv', 500)]

describe('fit check with units counted away from an example plot (SITE-EXAMPLE-1)', () => {
  it('counts only the marked units away; the rest keeps its check', () => {
    const r = fitReport(objects, site)
    expect([r.landM2, r.awayM2]).toEqual([250_000, 9_000_000])
    expect(r.outside).toEqual(['Generator:rooftop_pv'])
  })

  it('applies the normal check once the plot is changed', () => {
    const r = fitReport(objects, { ...site, boundary: [[0, 0], [0.003, 0], [0.003, 0.002], [0, 0.002]] })
    expect([r.landM2, r.awayM2]).toEqual([9_250_000, 0])
    expect(r.outside).toEqual(['Generator:wind_farm', 'Generator:rooftop_pv'])
  })
})
