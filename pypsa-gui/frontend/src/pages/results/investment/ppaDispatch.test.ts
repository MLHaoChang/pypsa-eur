// The form's PPA dispatch rule against the case table the backend's binding
// test reads (ppaDispatchCases.json; GK B plan condition 1).
import { describe, expect, it } from 'vitest'
import TABLE from './ppaDispatchCases.json'
import { dispatchRefusal, dispatchRefusals, type DispatchAsset } from './ppaDispatch'
import { DISPATCH_REASON_WORDS } from './contractWords'

type Case = { name: string; ppa: Record<string, unknown>; expected: string | null
              earlier?: string[][]; force_asset_ids?: string[]; site_party?: string
              extra_assets?: DispatchAsset[] }

describe('the PPA dispatch rule, one table with the LP binding', () => {
  it.each((TABLE.cases as Case[]).map(c => [c.name, c] as const))('%s', (_name, c) => {
    const ppa = { ...TABLE.base, ...c.ppa, ...(c.force_asset_ids ? { asset_ids: c.force_asset_ids } : {}) }
    const earlier = (c.earlier ?? []).map((ids, i) => ({ ...TABLE.base, id: `earlier_${i}`, asset_ids: ids }))
    const all = [...earlier, ppa] as Record<string, unknown>[]
    const assets = [...(TABLE.assets as DispatchAsset[]), ...(c.extra_assets ?? [])]
    expect(dispatchRefusals(all, c.site_party ?? TABLE.site_party, assets).get(all.length - 1))
      .toBe(c.expected)
  })

  it('every refusal has its words', () => {
    for (const c of TABLE.cases as Case[]) if (c.expected) expect(DISPATCH_REASON_WORDS).toHaveProperty(c.expected)
  })

  it('an earlier PPA that does not change the dispatch takes no asset', () => {
    const a = { ...TABLE.base, id: 'a', changes_dispatch: false }
    expect(dispatchRefusals([a, { ...TABLE.base }], 'site', TABLE.assets as DispatchAsset[]).get(1)).toBeNull()
  })

  it('a PPA with no assets yet refuses nothing on its assets', () => {
    expect(dispatchRefusal({ ...TABLE.base, asset_ids: [] }, 'site', [])).toBeNull()
  })
})
