import { describe, expect, it } from 'vitest'
import { buildSiteLayout, type SiteInput } from './layout'
import { campusBuses } from './boundary'
import { DEFAULT_LIBRARY, matchType } from './assetLibrary'
import type { LngLatTuple } from './types'
import type { Bus, Generator } from '../api/types'

const ring: LngLatTuple[] = [[8.58, 50.094], [8.59, 50.094], [8.59, 50.093], [8.58, 50.093]]
const at = (name: string, x = 8.585, y = 50.0935) => ({ name, x, y, v_nom: 33 })

describe('campusBuses', () => {
  it('takes the placed buses inside the boundary that no other site holds', () => {
    const buses = [at('a'), at('b'), at('far', 9, 51), at('unplaced', 0, 0)]
    expect(campusBuses(buses, ring, [{ id: 's2', buses: ['b'] }])).toEqual(['a'])
    expect(campusBuses(buses, ring, [{ id: 's1', buses: ['b'] }], 's1')).toEqual(['a', 'b'])
  })
})

describe('a filled site', () => {
  const input = (): SiteInput => ({
    buses: ['grid', 'mv', 'it'].map(name => ({ ...(at(name) as unknown as Bus), offset: [0, 0] as [number, number] })),
    generators: [{ name: 'grid_supply', bus: 'grid', carrier: 'grid', p_nom: 500 } as unknown as Generator],
    storageUnits: [], stores: [], loads: [], transformers: [], lines: [], links: [],
  })

  it('stands the yards of buses that share one point apart', () => {
    const yards = buildSiteLayout(input()).objects.filter(o => o.type === 'Bus')
    for (const [i, a] of yards.entries()) {
      for (const b of yards.slice(i + 1)) {
        expect(Math.abs(a.origin[0] - b.origin[0]) >= (a.footprint[0] + b.footprint[0]) / 2
          || Math.abs(a.origin[1] - b.origin[1]) >= (a.footprint[1] + b.footprint[1]) / 2).toBe(true)
      }
    }
  })

  it('draws the grid connection as a substation of one size, whatever its rating', () => {
    const o = buildSiteLayout(input()).objects.find(x => x.name === 'grid_supply')!
    expect(o.kind).toBe('gridConnection')
    expect(o.footprint).toEqual([36, 24])
    expect(o.generic).toBeFalsy()
    expect(DEFAULT_LIBRARY.find(t => t.id === 'gridConnection')!.flags?.infrastructure).toBe(true)
  })

  it('draws solar named as on a roof as rooftop PV', () => {
    const m = matchType('Generator', { name: 'rooftop_pv', carrier: 'solar', bus: 'mv' }, { members: ['mv'], busCarrier: () => 'AC' }, DEFAULT_LIBRARY)
    expect(m?.type.id).toBe('pvRoof')
  })
})
