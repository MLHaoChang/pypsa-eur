import client from './client'
import type { LoadPfUnused, LoadReactiveBasis } from './types'

// S1 (plan 2026-10-13-s1-expert-asset-cards.md): one descriptor per field,
// served by `GET /api/network/asset_schema/{component}`
// (services/asset_schema/fields.py). `display = stored × scale`.

/**
 * The classes `GET /network/asset_schema/{component}` describes (the backend's
 * `fields.known_components()`; pinned against the fixture by a test). A view
 * that shows several classes asks only for these, so a Bus or Carrier tab
 * makes no request the route would refuse.
 */
export const SCHEMA_CLASSES: ReadonlySet<string> = new Set([
  'Generator', 'Line', 'Link', 'Load', 'Store', 'StorageUnit', 'Transformer',
  // M5: the non-asset components.
  'Bus', 'Carrier', 'GlobalConstraint', 'ShuntImpedance',
])

export type AssetFieldKind = 'number' | 'int' | 'bool' | 'enum' | 'text' | 'bus' | 'carrier'
export type AssetGroupId =
  | 'identity' | 'size' | 'investment' | 'fom' | 'variable' | 'performance' | 'replacement' | 'provenance'

export interface AssetFieldSpec {
  key: string
  technical_name: string
  group: AssetGroupId
  label: string
  help: string
  unit_display: string
  unit_storage: string
  scale: number
  /** Set on a tonne-bus cost field: says in words that the number is stored as entered, not rescaled. */
  unit_note?: string
  kind: AssetFieldKind
  options: string[]
  required: boolean
  key_param: boolean
  derived: boolean
  reveal_when: Record<string, unknown> | null
  part: string | null
  /** What an emptied input saves: null, 0, "" (a text column typed `str`), or the current value. */
  blank: 'clear' | 'zero' | 'empty' | 'keep'
}

export interface AssetSchemaGroup {
  id: AssetGroupId
  label: string
  fields: AssetFieldSpec[]
}

/**
 * What a new unit of the class starts from when nothing is entered, in the stored unit. The backend holds it
 * (`services/asset_schema/new_unit_defaults.py`, `GET /network/new_unit_defaults`); no view keeps a value of its
 * own. Read it with `useNewUnitDefaults`.
 */
export interface NewUnitDefaults {
  /** The class's default, whatever the way of adding. */
  defaults: Record<string, number | boolean | string>
  /** Palette item of the creation form -> its starting values that are not the class's. */
  form: Record<string, Record<string, number | boolean>>
  /** Another way of adding (`quick_add`, `connect`) -> its fallbacks that are not the class's. */
  ways: Record<string, Record<string, number | boolean>>
  /**
   * StorageUnit only: what the backend writes in place of `defaults` when the new unit is a battery, and the
   * carriers by which a view can tell without the backend's rule (the bus's electricity carriers).
   */
  battery?: { carriers: string[]; values: Record<string, number> }
}

export interface AssetSchema {
  component: string
  groups: AssetSchemaGroup[]
}

/** The starting value of `key` for a palette item of the creation form: the item's own, else the class's. */
export function newUnitStart(nu: NewUnitDefaults | undefined, itemId: string | undefined, key: string) {
  return (itemId ? nu?.form[itemId]?.[key] : undefined) ?? nu?.defaults[key]
}

/** The fallback of `key` for another way of adding (`quick_add`, `connect`): the way's own, else the class's. */
export function newUnitFallback(nu: NewUnitDefaults | undefined, way: string, key: string) {
  return nu?.ways[way]?.[key] ?? nu?.defaults[key]
}

export interface ProvenanceEntry {
  status: 'default' | 'customised' | 'measured'
  source: string | null
  source_year: number | null
  currency_year: number | null
  range: [number, number] | null
  illustrative: boolean
  /** Present on a value the user applied from a Library cost reference. */
  currency?: string
  approved_by?: string
  approved_at?: string
  /** The source the applied reference replaced (e.g. the defaults pack). */
  replaces?: string
  /** The cost was priced through a scale input (DC/AC ratio, Link efficiency) that has since changed,
   *  was never recorded or is unreadable (TCU-05). Absent: nothing to say. */
  stale?: StaleVerdict
}

/** The provenance graph's verdict on a priced cost (`services/provenance_graph`, a broken `priced_through` edge):
 *  `field`/`recorded` are what the price was made with, `current_field`/`current` what pricing would read now
 *  (null: nothing readable). */
export interface StaleVerdict {
  field: string | null
  recorded: number | null
  current_field: string | null
  current: number | null
  reason: string
}

/** One investment part of an asset (`services/asset_schema/access.py` `upfront_parts`): EUR per unit of the
 *  asset's sizing variable (`AssetCostRow.basis`). */
export interface AssetCostPart {
  name: string
  upfront_per_unit: number | null
  lifetime: number | null           // null: never retires
  fom_share: number | null
  derived_from_capital_cost: boolean
}

/** One investable asset in the Economics panel's Asset costs tab (`GET /network/asset_costs`). */
export interface AssetCostRow {
  component: string
  name: string
  carrier: string
  basis: 'EUR/MW' | 'EUR/MWh' | 'EUR/MVA'
  /** The size is in t/h or t: the money is per tonne, not per kW or kWh. */
  tonne_bus?: boolean
  size_column: string
  size: number | null
  extendable: boolean
  parts: AssetCostPart[]            // empty: not priced
  upfront_per_unit: number | null
  upfront_total: number | null
  /** Why an asset with a yearly cost has no upfront cost: its own rate is below the inflation. */
  upfront_error?: string | null
  capital_cost: number | null       // annual, as stored (derived where priced by parts)
  fom_cost: number | null
  provenance: Record<string, ProvenanceEntry>
}

export interface AssetCostsPayload {
  discount_rate: number
  assets: AssetCostRow[]
}

export interface TableUnits {
  component: string
  rows: Record<string, Record<string, { unit: string; scale: number }>>
  unreadable: string[]
  cost_fields: string[]
}

export const assetSchemaApi = {
  costs: () => client.get<AssetCostsPayload>('/network/asset_costs').then(r => r.data),
  get: (component: string) =>
    client.get<AssetSchema>(`/network/asset_schema/${component}`).then(r => r.data),
  newUnitDefaults: () =>
    client.get<Record<string, NewUnitDefaults>>('/network/new_unit_defaults').then(r => r.data),
  /** The same overrides for an asset not yet created, from the bus it will attach to. */
  unitsForBus: (component: string, bus: string) =>
    client.get<{ component: string; bus: string; units: Record<string, string>;
      costs?: Record<string, { unit: string; scale: number; note?: string }> }>(
      `/network/asset_schema/${component}/units/new`, { params: { bus } }).then(r => r.data),

  /** Size-field units that follow the asset's bus (t/h, t on a tonne bus); empty on an energy bus. */
  units: (component: string, name: string) =>
    client.get<{ component: string; name: string; units: Record<string, string>;
      /** Cost-field unit and scale on a tonne bus (EUR/t, scale 1); empty on an energy bus. */
      costs?: Record<string, { unit: string; scale: number; note?: string }>
      /** A Load only: what counts for it while its power factor is empty; or why it never counts. */
      reactive?: LoadReactiveBasis | LoadPfUnused | null }>(
      `/network/asset_schema/${component}/units/${encodeURIComponent(name)}`).then(r => r.data),
  /** For a table: each asset on a tonne bus with its cost units (the card's unit and scale), the assets whose bus is
   *  unreadable (no per-unit claim) and the class's cost columns that follow the bus. */
  tableUnits: (component: string) =>
    client.get<TableUnits>(`/network/asset_schema/${component}/table_units`).then(r => r.data),
  provenance: (component: string, name: string) =>
    client.get<{ component: string; name: string; fields: Record<string, ProvenanceEntry> }>(
      `/network/asset_schema/${component}/provenance/${encodeURIComponent(name)}`).then(r => r.data),
}
