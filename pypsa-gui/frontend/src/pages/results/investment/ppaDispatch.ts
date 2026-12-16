// Which PPA may change the dispatch, judged on the form before a save (SCU04 K7a).
// A mirror of the model's PpaContract rule (a financial PPA never changes the
// dispatch) and of the LP binding's contract-level refusals, in the binding's
// order (`lp_bindings._ppa_dispatch_spec`). One case table pins both:
// ppaDispatchCases.json, run here by ppaDispatch.test.ts and on the backend by
// test_ppa_dispatch_cases.py (GK B plan condition 1). Two refusals depend on the
// network, not the contract (snapshots that are not dates; investment periods
// that are not years for an indexed price): the form cannot judge them, so an
// eligible PPA is worded "can change the dispatch", never certain to.

/** One asset as the designer route serves it (`site_generator`: lp_bindings.site_generators). */
export interface DispatchAsset { name: string; component: string; site_generator?: boolean }

export type DispatchRefusal =
  | 'financial_settlement' | 'site_not_buyer' | 'not_pay_as_produced' | 'not_fixed_price'
  | 'volume_cap' | 'asset_twice' | 'not_generator' | 'not_on_site' | 'asset_in_two'

/** Python's `str.casefold` for party names: lower case, plus the full folds
 *  `toLowerCase` leaves out (ß → ss, final sigma, long s). */
const casefold = (x: string): string =>
  x.toLowerCase().replace(/ß/g, 'ss').replace(/ς/g, 'σ').replace(/ſ/g, 's')

/** `lp_bindings.same_party`: trimmed and case-insensitive (casefold). */
export const sameParty = (a: unknown, b: unknown): boolean =>
  typeof a === 'string' && typeof b === 'string' && casefold(a.trim()) === casefold(b.trim())

/** The first refusal for `ppa`, or null when it can bind. `earlier` are the
 *  asset ids of the dispatch PPAs before it in the list (the LP binds in order). */
export function dispatchRefusal(ppa: Record<string, unknown>, site: string,
                                assets: DispatchAsset[], earlier: string[] = []): DispatchRefusal | null {
  if (ppa.settlement === 'financial') return 'financial_settlement'
  if (!sameParty(ppa.buyer, site)) return 'site_not_buyer'
  if (ppa.kind !== 'pay_as_produced') return 'not_pay_as_produced'
  if ((ppa.pricing ?? 'fixed') !== 'fixed') return 'not_fixed_price'
  if (ppa.volume_cap_mwh_per_year != null) return 'volume_cap'
  const ids = Array.isArray(ppa.asset_ids) ? ppa.asset_ids.map(String) : []
  if (new Set(ids).size !== ids.length) return 'asset_twice'
  // Names are unique per class only: a Store or Link may share a generator's name.
  const generators = new Map(assets.filter(a => a.component === 'Generator').map(a => [a.name, a]))
  const taken = new Set(earlier)
  for (const id of ids) {
    const a = generators.get(id)
    if (!a) return 'not_generator'
    if (!a.site_generator) return 'not_on_site'
    if (taken.has(id)) return 'asset_in_two'
  }
  return null
}

/** The refusal of each PPA in `contracts` that is a dispatch candidate, in list
 *  order: an earlier PPA that changes the dispatch and can bind takes its assets. */
export function dispatchRefusals(contracts: Record<string, unknown>[], site: string,
                                 assets: DispatchAsset[]): Map<number, DispatchRefusal | null> {
  const out = new Map<number, DispatchRefusal | null>()
  const taken: string[] = []
  contracts.forEach((c, i) => {
    if (c.type !== 'ppa') return
    const why = dispatchRefusal(c, site, assets, taken)
    out.set(i, why)
    if (why === null && c.changes_dispatch === true && Array.isArray(c.asset_ids)) taken.push(...c.asset_ids.map(String))
  })
  return out
}
