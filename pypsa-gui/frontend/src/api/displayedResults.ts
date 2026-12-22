// Assistant-assurance 06 (A5.2): a results tab's payload with its displayed-data
// binding, from /api/results/displayed/<tab>. The tab renders `data` and marks its
// root with `binding`, so a chat navigation ACK proves the numbers shown.
import { client } from './client'
import { resultsApi, type ResultSource, type TSRange } from './simulation'
import type { GridRiskProduction } from './types'
import type { campusApi } from './campusElectrical'
import type { PartState, ResultsSourceBinding } from '../utils/resultsSource'

export interface Displayed<T> {
  status: 'ok'
  data: T
  binding: ResultsSourceBinding
}

export type EmissionsPayload = NonNullable<Awaited<ReturnType<typeof resultsApi.getEmissions>>>

export interface CurtailmentParts {
  curtailment: Awaited<ReturnType<typeof resultsApi.getCurtailment>>
  /** null when the generators route had nothing (the tab then shows curtailment alone). */
  generators: Awaited<ReturnType<typeof resultsApi.getGeneratorResults>> | null
}

export interface PricesParts {
  prices: NonNullable<Awaited<ReturnType<typeof resultsApi.getPrices>>>
  /** null when the drivers route had nothing (the tab then shows the prices alone). */
  price_drivers: Awaited<ReturnType<typeof resultsApi.getPriceDrivers>> | null
}

export interface CapexParts {
  cost_breakdown: NonNullable<Awaited<ReturnType<typeof resultsApi.getCostBreakdown>>>
  economics_by_carrier: Awaited<ReturnType<typeof resultsApi.getEconomicsByCarrier>>
}

type Part<F extends (...a: never[]) => Promise<unknown>> = Awaited<ReturnType<F>>

/** Dispatch's eleven parts; each is null where its route had nothing (204), as the tab reads it. */
export interface DispatchParts {
  cost_breakdown: Part<typeof resultsApi.getCostBreakdown>
  generators: Part<typeof resultsApi.getGeneratorResults>
  curtailment: Part<typeof resultsApi.getCurtailment>
  storage: Part<typeof resultsApi.getStorageResults>
  storage_dispatch: Part<typeof resultsApi.getStorageDispatchResults>
  store_dispatch: Part<typeof resultsApi.getStoreDispatchResults>
  store_energy: Part<typeof resultsApi.getStoreEnergyResults>
  loads: Part<typeof resultsApi.getLoadResults>
  links: Part<typeof resultsApi.getLinkResults>
  lost_load: Part<typeof resultsApi.getLostLoad>
  economics_by_carrier: Part<typeof resultsApi.getEconomicsByCarrier>
}

/** The multi-period Overview's six whole-horizon parts (null where a route had nothing). */
export type OverviewParts = Pick<DispatchParts,
  'generators' | 'storage_dispatch' | 'loads' | 'curtailment' | 'lost_load' | 'cost_breakdown'>

/** The Summary's six parts at their route defaults (A5.2 S6a); null where a route answered 204 or its
 *  source could not be read: the binding's `<part>_state` says which (GK B S1). */
export interface SummaryParts {
  statistics: Part<typeof resultsApi.getStatistics>
  cost_breakdown: Part<typeof resultsApi.getCostBreakdown>
  emissions: EmissionsPayload | null
  lost_load: Part<typeof resultsApi.getLostLoad>
  /** The raw route payload: `{configured: false}` is kept (the tab maps it to "none", as the old query did). */
  reserve_margin: unknown
  adequacy: unknown
}

/** Lost load over one window and the whole-horizon adequacy report its empty-table words read (A5.2 S6a). */
export interface LostLoadParts {
  lost_load: NonNullable<Part<typeof resultsApi.getLostLoad>>
  adequacy: unknown
}

/** The computed FMEA modes (null: none) and the project worksheet the tab merges them with (A5.2 S6a). */
export interface FmeaParts {
  fmea_modes: unknown
  worksheet: Part<typeof resultsApi.getWorksheet> | null
}

/** Economics' asset economics and its LCOH section, at their route defaults (A5.2 S6b); null where a route
 *  answered 204 or its source could not be read: the binding's `<part>_state` says which. */
export interface EconomicsParts {
  asset_economics: Part<typeof resultsApi.getAssetEconomics> | null
  lcoh: Part<typeof resultsApi.getLcoh> | null
}

/** Products' process view, hydrogen cost and cost of ammonia (A5.2 S6b); null as for EconomicsParts. */
export interface ProductsParts {
  process_view: Part<typeof resultsApi.getProcessView> | null
  lcoh: Part<typeof resultsApi.getLcoh> | null
  lcoa: Part<typeof resultsApi.getLcoa> | null
}

/** Island's island study, report and cuts of the open hub project (A5.2 S6c). A part not run is its route's own
 *  "nothing yet" payload, kept; null only where its source could not be read: the binding's `<part>_state` says
 *  which, and the binding also carries `study_at` and `freshness` (the Out of date pill). */
export interface IslandParts {
  study: Part<typeof campusApi.island> | null
  report: Part<typeof campusApi.islandReport> | null
  cuts: Part<typeof campusApi.islandCuts> | null
}

/** Grid-forming's settings and control strategy (A5.2 S6c); as IslandParts. */
export interface GridFormingParts {
  gfm: Part<typeof campusApi.gfmSettings> | null
  control_strategy: Part<typeof campusApi.controlStrategy> | null
}

/** Electrical design's campus state and equipment schedule (A5.2 S6d); as IslandParts. */
export interface ElectricalDesignParts {
  state: Part<typeof campusApi.state> | null
  equipment_schedule: Part<typeof campusApi.equipmentSchedule> | null
}

/** One bound part handed to the section that renders it (A5.2 S6c): the section renders `data` and skips its own
 *  fetch; `unreadable` says so under the section, never as "not run". */
export interface ShownPart<T> {
  data: T | null
  state: PartState
}

const windowParams = (range?: TSRange) => (range ? { from: range.from, to: range.to } : {})

const bound = <T>(r: { status: number; data: Displayed<T> }) => (r.status === 204 || !r.data ? null : r.data)

export const displayedResultsApi = {
  // As /results/emissions did: a server error toasts.
  emissions: () => client.get<Displayed<EmissionsPayload>>('/results/displayed/emissions').then(bound),
  gridRisk: () => client.get<Displayed<GridRiskProduction>>('/results/displayed/grid_risk',
    { skipErrorToast: true }).then(bound),
  /** Curtailment and its plants' LP dispatch over one window, read together (A5.2 S3). */
  curtailment: (range?: TSRange) => client.get<Displayed<CurtailmentParts>>('/results/displayed/curtailment',
    range ? { params: { from: range.from, to: range.to } } : undefined).then(bound),
  /** The LP prices over one window and their drivers at one threshold, read together (A5.2 S3b). */
  prices: (threshold: number, limit: number, range?: TSRange) => client.get<Displayed<PricesParts>>(
    '/results/displayed/prices', { params: { source: 'lopf', threshold, limit, ...windowParams(range) } }).then(bound),
  /** The cost breakdown and economics by carrier, read together (A5.2 S3b). */
  capex: () => client.get<Displayed<CapexParts>>('/results/displayed/capex').then(bound),
  /** Dispatch's parts for one source and window, read together (A5.2 S3b-2). */
  dispatch: (source: ResultSource, range?: TSRange) => client.get<Displayed<DispatchParts>>(
    '/results/displayed/dispatch', { params: { source, ...windowParams(range) } }).then(bound),
  /** The multi-period Overview's whole-horizon parts, read together (A5.2 S3b-2). */
  overview: () => client.get<Displayed<OverviewParts>>('/results/displayed/overview').then(bound),
  /** The Summary's six parts, each with its state, read together (A5.2 S6a). */
  summary: () => client.get<Displayed<SummaryParts>>('/results/displayed/summary').then(bound),
  /** Lost load over one window and the adequacy report, read together (A5.2 S6a). */
  lostload: (range?: TSRange) => client.get<Displayed<LostLoadParts>>('/results/displayed/lostload',
    range ? { params: windowParams(range) } : undefined).then(bound),
  /** The FMEA modes and the project worksheet, read together (A5.2 S6a). */
  fmea: () => client.get<Displayed<FmeaParts>>('/results/displayed/fmea').then(bound),
  /** Economics' asset economics and LCOH, each with its state, read together (A5.2 S6b). */
  economics: () => client.get<Displayed<EconomicsParts>>('/results/displayed/economics').then(bound),
  /** Products' process view, LCOH and LCOA, each with its state, read together (A5.2 S6b). */
  products: () => client.get<Displayed<ProductsParts>>('/results/displayed/products').then(bound),
  /** Island's study, report and cuts, each with its state, read together (A5.2 S6c). The tab says a
   *  refusal itself (a project that is not a hub, a campus run that moved), so no toast. */
  island: () => client.get<Displayed<IslandParts>>('/results/displayed/island', { skipErrorToast: true }).then(bound),
  /** Grid-forming's settings and control strategy, each with its state, read together (A5.2 S6c). */
  gridForming: () => client.get<Displayed<GridFormingParts>>('/results/displayed/grid_forming',
    { skipErrorToast: true }).then(bound),
  /** Electrical design's campus state and equipment schedule, each with its state, read together (A5.2 S6d). */
  electricalDesign: () => client.get<Displayed<ElectricalDesignParts>>('/results/displayed/electrical_design',
    { skipErrorToast: true }).then(bound),
  /** The storage units' LP dispatch over one window (A5.2 S3b). */
  storage: (range?: TSRange) => client.get<Displayed<NonNullable<Awaited<ReturnType<typeof resultsApi.getStorageDispatchResults>>>>>(
    '/results/displayed/storage', range ? { params: windowParams(range) } : undefined).then(bound),
}
