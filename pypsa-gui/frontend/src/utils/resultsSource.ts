import BINDING_TABLE from './displayedBindingKeys.json'

/** A bound part's state: its route answered, answered 204, or its source could not be read. */
export type PartState = 'shown' | 'not_run' | 'unreadable'

export interface ResultsSourceBinding {
  version: 1
  project_id: string
  project_name?: string | null
  scope: 'current' | 'historical'
  data_sha256: string
  input_sha256?: string
  source?: 'lopf' | 'ac_pf'
  /** null: the route's default window (A5.2 S3 views record the call they made). */
  window_from?: number | null
  window_to?: number | null
  /** A5.2 S3: the period and week a bound view was read for (null: the route's default). */
  period?: number | null
  week?: number | null
  /** A5.2 S3: a multi-payload view's hash of the part the chat read names. */
  read_sha256?: string
  /** A5.2 S3b: the Prices drivers' threshold and row cap, and why its prices are withheld (null: they are not). */
  threshold?: number
  limit?: number
  price_limit?: string | null
  /** A5.2 S3b: Capacity expansion's hash of each part a chat read can name. */
  cost_breakdown_sha256?: string
  economics_by_carrier_sha256?: string
  /** A5.2 S3b-2: Dispatch's hash of each other part a chat read can name. */
  generators_sha256?: string
  curtailment_sha256?: string
  storage_sha256?: string
  storage_dispatch_sha256?: string
  store_dispatch_sha256?: string
  store_energy_sha256?: string
  loads_sha256?: string
  links_sha256?: string
  lost_load_sha256?: string
  /** A5.2 S6a: Summary, Lost load and FMEA part hashes, and each Summary part's state (GK B S1). */
  statistics_sha256?: string
  emissions_sha256?: string
  reserve_margin_sha256?: string
  adequacy_sha256?: string
  fmea_modes_sha256?: string
  worksheet_sha256?: string
  statistics_state?: PartState
  cost_breakdown_state?: PartState
  emissions_state?: PartState
  lost_load_state?: PartState
  reserve_margin_state?: PartState
  adequacy_state?: PartState
  /** A5.2 S6b: Economics and Products part hashes and states. */
  asset_economics_sha256?: string
  lcoh_sha256?: string
  process_view_sha256?: string
  lcoa_sha256?: string
  asset_economics_state?: PartState
  lcoh_state?: PartState
  process_view_state?: PartState
  lcoa_state?: PartState
  /** A5.2 S6c: Island and Grid-forming part states, the island study's date and the campus freshness. */
  study_state?: PartState
  report_state?: PartState
  cuts_state?: PartState
  gfm_state?: PartState
  control_strategy_state?: PartState
  study_at?: string | null
  freshness?: 'current' | 'stale' | 'unreadable'
  /** A5.2 S6d: Electrical design's part states, the campus state and the equipment schedule. */
  state_state?: PartState
  equipment_schedule_state?: PartState
  run_id?: string
  section?: string | null
  baseline_run_id?: string | null
  /** A results tab's bound view (A5.2): which tab's payload `data_sha256` hashes. */
  view?: string
}

export function sameResultsSource(a: ResultsSourceBinding, b: ResultsSourceBinding): boolean {
  const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()
  return keys.every(k => a[k as keyof ResultsSourceBinding] === b[k as keyof ResultsSourceBinding])
}

/** Every key a displayed-data tab binds (GK B S6): one table the backend tests pin to its adapters,
 *  plus the historical load-flow keys no adapter binds. Never a hand-kept list. */
const BINDING_KEYS = [...new Set([...Object.values(BINDING_TABLE.tabs).flat(),
  'run_id', 'section', 'baseline_run_id'])]

/** Read the adapter's fetched-and-rendered evidence marker, never a tab mount. */
export function displayedResultsSource(tab: string, root: Document | HTMLElement = document): ResultsSourceBinding | null {
  for (const element of root.querySelectorAll<HTMLElement>('[data-result-binding]')) {
    if (element.dataset.resultTab !== tab || element.closest('[hidden], [aria-hidden="true"]')) continue
    let visible = true
    for (let p: HTMLElement | null = element; p; p = p.parentElement) {
      const style = getComputedStyle(p)
      if (style.display === 'none' || style.visibility === 'hidden') visible = false
    }
    if (!visible) continue
    try {
      const value = JSON.parse(element.dataset.resultBinding ?? '') as ResultsSourceBinding
      if (value.version === 1 && typeof value.project_id === 'string'
        && /^(?:current|historical)$/.test(value.scope) && /^[a-f0-9]{64}$/.test(value.data_sha256)) {
        return Object.fromEntries(BINDING_KEYS.filter(k => Object.prototype.hasOwnProperty.call(value, k)
          && (value[k as keyof ResultsSourceBinding] === null || typeof value[k as keyof ResultsSourceBinding] === 'string'
            || typeof value[k as keyof ResultsSourceBinding] === 'number' && Number.isFinite(value[k as keyof ResultsSourceBinding])))
          .map(k => [k, value[k as keyof ResultsSourceBinding]])) as unknown as ResultsSourceBinding
      }
    } catch { /* A malformed or unavailable view remains unacknowledged. */ }
  }
  return null
}
