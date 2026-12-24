// Bus-carrier families: which carriers count as hydrogen, heat, gas or
// electricity. One definition for the creation form's bus pickers and the
// 3D asset library (a manifold vs a switchyard, an electrolyser vs a fuel
// cell). Lower-case semantics; the patterns are case-insensitive. Pure.

/** Hydrogen buses: H2, hydrogen, H2 pipeline. */
export const H2_BUS_RE = /^(h2|hydrogen|h2[ _]pipeline)$/i
/** Heat buses: anything naming heat (urban central heat, heat-low, …). */
export const HEAT_BUS_RE = /heat/i
/** Steam buses: anything naming steam (grid-to-process issue 15). */
export const STEAM_BUS_RE = /steam/i
/** Gas / fuel buses: anything naming gas or biomass, and oil, fuel. */
export const GAS_BUS_RE = /gas|biomass|^(oil|fuel)$/i
/** Electrical buses: AC, DC, electricity, or no carrier (defaults to AC). */
export const ELEC_BUS_RE = /^(ac|dc|electricity|)$/i

/** A component's H₂ carrier: H2 / hydrogen / H₂, alone or followed by ' …' or '_…' (H2 Store, h2_store). */
export const H2_CARRIER_RE = /^(h2|hydrogen|h₂)([ _].*)?$/i
export const isH2Carrier = (carrier: string): boolean => H2_CARRIER_RE.test(carrier ?? '')

/** What a carrier's name says it carries: the same patterns, in the same order, as `carrier_kind.py`. */
const KINDS: [string, RegExp][] = [
  ['hydrogen', /(h2|h₂)(?!o|s\b)|hydrogen/],
  ['ammonia', /ammonia|nh3|nh₃/],
  ['heat', /(?<![a-z])((district)?heat(ing)?|steam|thermal|hot water|water tanks?)(?![a-z])/],
  ['cooling', /(?<![a-z])(cool(ing|th|ant)?|chill(ed|er)?|cold)(?![a-z])/],
  ['battery', /batter|\bbess\b|\bli ion\b/],
  ['electricity', /^(ac|dc|el|elec|power|([a-z]+ )*electric(al|ity)?( (grid|network|distribution))*|[elmh]?hv|[lm]v|(low|medium|high) voltage)?$/],
  ['co2', /co2|co₂/],
  ['water', /(?<![a-z])((waste|sea|fresh)?water)(?![a-z])|h2o|h₂o/],
  ['fuel', /methan|ch4|biomass|diesel|lignite|kerosene|naphtha|uranium|gasoline|(?<![a-z])((bio|syn|nat|erd)?gas|lng|lpg|waste|wood|oil|(bio|syn|e)?fuels?|(char)?coal)(?![a-z])/],
  ['material', /\bore\b|slurry|concentrate/],
]
const ELECTROLYSIS_RE = /electroly/i

/** `carrier_kind.py::carrier_kind`: case and blanks don't count, an empty name is electricity, undefined is unknown. */
export function carrierKind(name: string | null | undefined): string | undefined {
  const text = (name ?? '').replace(/[\s_-]+/g, ' ').trim().toLowerCase()
  return KINDS.find(([, pattern]) => pattern.test(text === 'nan' ? '' : text))?.[0]
}

/** A link that makes hydrogen from electricity, by the buses it joins and not by its name: a fuel cell, a hydrogen
 *  turbine and a pipeline often carry "H2" too. A feed the app doesn't know is not enough, unless the link's carrier
 *  names electrolysis. That name also decides where the outlet bus is not named as hydrogen, unless it is a known
 *  other product. The same rule as
 *  `lcoh.py::electrolyser_links`. */
export function isElectrolyser(linkCarrier: string | null | undefined, bus0: string | undefined, bus1: string | undefined): boolean {
  const feed = carrierKind(bus0)
  const out = carrierKind(bus1)
  if (feed === 'hydrogen') return false
  return ELECTROLYSIS_RE.test(linkCarrier ?? '') ? [undefined, 'hydrogen', 'electricity', 'battery'].includes(out)
    : out === 'hydrogen' && (feed === 'electricity' || feed === 'battery')
}

export type BusFilter = 'h2' | 'non-h2' | 'electricity' | 'heat' | 'gas'
export type BusFamily = 'h2' | 'heat' | 'gas' | 'electricity' | 'other'

export function carrierMatches(busCarrier: string, want: BusFilter): boolean {
  const c = busCarrier ?? ''
  switch (want) {
    case 'h2':           return H2_BUS_RE.test(c)
    case 'non-h2':       return !H2_BUS_RE.test(c)
    case 'electricity':  return ELEC_BUS_RE.test(c)
    case 'heat':         return HEAT_BUS_RE.test(c)
    case 'gas':          return GAS_BUS_RE.test(c)
  }
}

export function busCarrierFamily(busCarrier: string): BusFamily {
  const c = busCarrier ?? ''
  if (H2_BUS_RE.test(c)) return 'h2'
  if (HEAT_BUS_RE.test(c)) return 'heat'
  if (GAS_BUS_RE.test(c)) return 'gas'
  if (ELEC_BUS_RE.test(c)) return 'electricity'
  return 'other'
}

/** A form value that holds nothing: empty, or a missing number read back as text. */
const isBlank = (v: string | undefined): boolean => v === undefined || ['', 'nan', 'null', 'undefined'].includes(v.trim().toLowerCase())

/**
 * The heat and steam level rows a card hides (grid-to-process issue 15). The heat row (`heatKey`) shows when one
 * of `busCarriers` names heat (the heat pickers' rule, `HEAT_BUS_RE`), the steam row (`steamKey`) when one names
 * steam. A row that holds a value always shows, so a level set on another carrier is never hidden. The Bus card
 * passes its own carrier; the Link card the carriers of the buses it connects.
 */
export function hiddenLevelFields(busCarriers: string[], fs: Record<string, string | undefined>,
  heatKey: string, steamKey: string): Set<string> {
  const hidden = new Set<string>()
  if (!busCarriers.some(c => HEAT_BUS_RE.test(c ?? '')) && isBlank(fs[heatKey])) hidden.add(heatKey)
  if (!busCarriers.some(c => STEAM_BUS_RE.test(c ?? '')) && isBlank(fs[steamKey])) hidden.add(steamKey)
  return hidden
}
