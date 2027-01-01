import { describe, expect, it } from 'vitest'
import { DEFAULT_LIBRARY } from './assetLibrary'
import { landOf } from './landOfUnits'
import { MAX_UNITS, runTemplate, type Geometry } from './templates'

const geometryOf = (id: string) => DEFAULT_LIBRARY.find(entry => entry.id === id)!.geometry
const amountAt = ({ params }: Geometry, n: number): number =>
  n * Number(params.per ?? params.mwPerReceiver ?? 1)

describe.each(DEFAULT_LIBRARY)('$id', ({ geometry }) => {
  it('keeps the drawn land and dimensions from 1 through 120 units', () => {
    for (let n = 1; n <= 120; n++) {
      const input = { amount: amountAt(geometry, n), bays: 3, vNom: 110 }
      const drawn = runTemplate(geometry, input)
      const actual = landOf(geometry, input)
      expect(actual.m2, `area at ${n}`).toBeCloseTo(drawn.areaM2, 2)
      expect(actual.widthM, `width at ${n}`).toBeCloseTo(drawn.footprint[0], 6)
      expect(actual.depthM, `depth at ${n}`).toBeCloseTo(drawn.footprint[1], 6)
      expect(actual.units, `units at ${n}`).toBe(geometry.params.extra === 'receivers' ? n : drawn.count)
    }
  })

  it('does not lose land as the size rises from 1 through 1,001 units', () => {
    let previous = landOf(geometry, { amount: amountAt(geometry, 1) }).m2
    for (let n = 2; n <= 1_001; n++) {
      const { m2 } = landOf(geometry, { amount: amountAt(geometry, n) })
      expect(m2, `land at ${n - 1} to ${n}`).toBeGreaterThanOrEqual(previous)
      previous = m2
    }
  })
})

it('rounds up to 16 rows and includes the PCS for 121 battery units', () => {
  const geometry = geometryOf('bess')
  const input = { amount: 484 }
  const land = landOf(geometry, input)
  expect(land.method).toBe('full grid')
  expect(land.units).toBe(121)
  expect(land.widthM).toBeCloseTo(65.3, 6)
  expect(land.depthM).toBeCloseTo(61.54, 6)
  expect(land.m2).toBeCloseTo(4018.562, 6)
  expect(runTemplate(geometry, input).areaM2).toBeCloseTo(1960.306, 6)
})

it('uses all 121 hydrogen tanks while retaining the six-row rule', () => {
  const land = landOf(geometryOf('h2store'), { amount: 2420 })
  expect(land).toEqual({ m2: 13_390, widthM: 103, depthM: 130, units: 121, method: 'full grid' })
})

it('uses all 121 pressure receivers north of the compressed air hall', () => {
  const hallWidth = Math.sqrt(121_000)
  const hallDepth = 60_500 / hallWidth
  const land = landOf(geometryOf('caes'), { amount: 6050 })
  expect(land.units).toBe(121)
  expect(land.method).toBe('full grid')
  expect(land.widthM).toBeCloseTo(hallWidth, 6)
  expect(land.depthM).toBeCloseTo(hallDepth + 16 * 6 - 2 + 4 + 0.02, 6)
  expect(land.m2).toBeCloseTo(hallWidth * (hallDepth + 98.02), 6)
})

it('keeps the rotor margin but measures the full wind grid beyond the drawing cap', () => {
  const geometry = geometryOf('wind')
  const input = { amount: 605 }
  const land = landOf(geometry, input)
  expect(land).toEqual({
    m2: 30_830_800, widthM: 1820, depthM: 16_940, units: 121, method: 'full grid',
  })
  expect(runTemplate(geometry, input).areaM2).toBe(31_085_600)
})

it('uses the user’s changed battery dimensions, spacing and rating', () => {
  const geometry = geometryOf('bess')
  const edited = { ...geometry, params: { ...geometry.params, per: 2, perRow: 10, unitW: 10, unitD: 5, gap: 2 } }
  expect(landOf(edited, { amount: 242 })).toEqual({
    m2: 11_036, widthM: 124, depthM: 89, units: 121, method: 'full grid',
  })
})

it('uses as-drawn zero land for fitted rooftop PV with its roof dimensions', () => {
  expect(landOf(geometryOf('pvRoof'), { amount: 2, roof: { w: 100, d: 30, h: 12, cy: 1 } })).toEqual({
    m2: 0, widthM: 100, depthM: 30, units: 600, method: 'as drawn',
  })
})

it('preserves the minimum one-unit grid at zero and rounds a partial next unit up', () => {
  const geometry = geometryOf('bess')
  expect(landOf(geometry, { amount: 0 })).toEqual(landOf(geometry, { amount: 4 }))
  expect(landOf(geometry, { amount: 4.01 }).units).toBe(2)
})

it.each([-1, NaN, Infinity, -Infinity])('rejects invalid amount %s with its reason', amount => {
  expect(() => landOf(geometryOf('bess'), { amount })).toThrow(/amount must be finite and non-negative/)
})

it.each(['typo', 'constructor'])('rejects unknown template %s instead of returning zero land', template => {
  expect(() => landOf({ template: template as Geometry['template'], params: {} }, { amount: 1 }))
    .toThrow(`Unknown geometry template "${template}"`)
})

it('names the asset kinds whose land drops at the legacy drawing cap', () => {
  const dips = DEFAULT_LIBRARY.filter(({ geometry }) => {
    const areaAt = (n: number) => runTemplate(geometry, { amount: amountAt(geometry, n) }).areaM2
    return areaAt(MAX_UNITS + 1) < areaAt(MAX_UNITS)
  }).map(({ id }) => id)
  expect(dips.sort()).toEqual([
    'bess', 'caes', 'dcCooling', 'dcUps', 'electrolyser', 'flywheel', 'fuelCell',
    'h2store', 'heatPump', 'offtake', 'thermal', 'thermalStore',
  ])
})

if (process.env.LAND_OF_UNITS_TABLE === '1') {
  const sizes = [1, 60, 120, 121, 240, 241, 600, 1200]
  const table = [
    `| Library entry | ${sizes.join(' | ')} |`,
    `| --- | ${sizes.map(() => '---:').join(' | ')} |`,
    ...DEFAULT_LIBRARY.map(({ id, geometry }) => {
      const cells = sizes.map(n => {
        const input = { amount: amountAt(geometry, n) }
        const before = runTemplate(geometry, input).areaM2
        const after = landOf(geometry, input).m2
        const percent = before === 0 ? '—' : `${((after - before) / before * 100).toFixed(2)}%`
        return `${before.toFixed(2)} → ${after.toFixed(2)} (${percent})`
      })
      return `| ${id} | ${cells.join(' | ')} |`
    }),
  ]
  console.log(table.join('\n'))
}
