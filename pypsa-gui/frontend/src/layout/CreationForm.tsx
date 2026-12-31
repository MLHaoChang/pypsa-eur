import { useState, useMemo } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { X, AlertTriangle } from 'lucide-react'
import { networkApi, type CostBasis } from '../api/network'
import { useUIStore, type CreationRequest } from '../store/uiStore'
import { isRevealed } from '../utils/attributeCatalog'
import { extrasPatch, useSolveMode } from './properties/cardKit'
import { useCatalog } from '../hooks/useCatalog'
import { useAssetSchema } from '../hooks/useAssetSchema'
import FieldsPending from './properties/FieldsPending'
import { SCHEMA_CLASSES, newUnitStart, type AssetSchema, type NewUnitDefaults } from '../api/assetSchema'
import { NEW_UNIT_DEFAULTS_FAILED, useNewUnitDefaultsState } from '../hooks/useNewUnitDefaults'
import { costBasisOf, tidy, unitLabel } from '../utils/assetForm'
import { creationScope, loadExtras, saveExtras } from '../utils/extrasStore'
import { nk } from '../utils/queryKeys'
import { blockerMessage } from '../utils/blockerMessage'
import BusAutocomplete from '../components/BusAutocomplete'
import { useSitesStore } from '../site3d/sitesStore'
import { primaryBus } from '../site3d/siteModel'
import { fromLocal } from '../site3d/geo'
import { PLACEABLE_CLASSES } from '../site3d/types'
import { openTimeSeriesFor } from './flowNavigation'
import toast from 'react-hot-toast'
import type { Bus, Line, Link, Generator, Load, StorageUnit, Store, Transformer } from '../api/types'
import { PALETTE_COMPONENT_TYPE } from './paletteData'
import { processUnitLink } from '../utils/processUnit'
import { carrierMatches, type BusFilter } from '../utils/busCarriers'
import { busLatLng, haversineKm } from '../utils/geo'

// Carrier classification used by the bus-picker filters lives in
// utils/busCarriers.ts (shared with the 3D asset library).
type BusCarrier = BusFilter

// ── Field definitions ─────────────────────────────────────────────────────────

interface FieldSpec {
  key: string
  label: string
  type: 'text' | 'number' | 'checkbox' | 'bus' | 'select'
  // In the STORED unit (S1d): `withDescriptor` converts it for display. A number or a tick is written here only
  // when it is the engine's own default (or zero for an input that is not a column). Every other starting value
  // is the backend's (`services/asset_schema/new_unit_defaults.py`), which `withDescriptor` takes from
  // `useNewUnitDefaults`; a second copy here fails `tests/test_new_unit_defaults.py`.
  defaultValue?: string
  options?: string[]
  unit?: string
  required?: boolean
  half?: boolean
  // S1d: the asset schema supplies a described field's label, unit and scale
  // (display = stored × scale). `keepLabel` keeps a variant's own label where
  // it says more ("Capacity (electricity in)"); `like` borrows another key's
  // descriptor for a column the schema does not list (a CHP's efficiency2).
  scale?: number
  keepLabel?: boolean
  /** Process unit: the unit label follows this bus field's chosen bus (tonnes or MWh per tonne). */
  rateBus?: string
  hint?: string
  like?: string
}

// S1d: investment is typed as the overnight cost (or a line's cost per km) and
// the lifetime, never as an annuity (plan rule: no typed `capital_cost`
// anywhere). Both may stay blank: an unpriced asset, and the solver's default
// lifetime. A storage unit prices its two parts on its card after it is added
// (STORAGE_PRICING_NOTE). The entries are written out, not spread from a
// helper: the control-matrix reader (smoke/assistant_control_matrix.py)
// parses each `{ key, label, type, ... }` literally.

const genFields = (carrier: string): FieldSpec[] => [
  { key: 'name',             label: 'Name',          type: 'text',     required: true },
  { key: 'bus',              label: 'Attach to Bus',  type: 'bus',      required: true },
  { key: 'carrier',          label: 'Carrier',        type: 'text',     defaultValue: carrier },
  { key: 'p_nom',            label: 'P nom',          type: 'number',   defaultValue: '0',    unit: 'MW',     half: true },
  { key: 'p_nom_extendable', label: 'Let the optimiser size it',     type: 'checkbox', defaultValue: 'false',               half: true },
  // Revealed by `p_nom_extendable` (D22 rule 1), so the create and edit forms
  // agree about when a bound is shown — criterion 34. Deliberately NO
  // defaultValue on p_nom_max: blank must reach the backend as "unset" so
  // PyPSA's own `inf` applies. A default of '0' here would cap every
  // extendable generator at zero.
  { key: 'p_nom_min',        label: 'P nom min',      type: 'number',   defaultValue: '0',    unit: 'MW',     half: true },
  { key: 'p_nom_max',        label: 'P nom max',      type: 'number',                         unit: 'MW',     half: true },
  { key: 'marginal_cost',    label: 'Running cost',  type: 'number',   defaultValue: '0',    unit: '€/MWh',  half: true },
  { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
  { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
]

const storFields = (carrier: string): FieldSpec[] => [
  { key: 'name',                label: 'Name',           type: 'text',   required: true },
  { key: 'bus',                 label: 'Attach to Bus',   type: 'bus',    required: true },
  { key: 'carrier',             label: 'Carrier',         type: 'text',   defaultValue: carrier },
  { key: 'p_nom',               label: 'P nom',           type: 'number', defaultValue: '0',    unit: 'MW',    half: true },
  { key: 'max_hours',           label: 'Max hours',       type: 'number',  unit: 'h',     half: true },
  { key: 'efficiency_store',    label: 'η store',         type: 'number',                half: true },
  { key: 'efficiency_dispatch', label: 'η dispatch',      type: 'number',                half: true },
  // Sizing and cost under the edit card's keys (StorageCard), so a battery
  // no longer needs an edit straight after creation. The bounds are revealed
  // by Extendable, and p_nom_max has no default, as for generators above.
  { key: 'p_nom_extendable',    label: 'Let the optimiser size it',      type: 'checkbox', defaultValue: 'false' },
  { key: 'p_nom_min',           label: 'P nom min',       type: 'number', defaultValue: '0',    unit: 'MW',    half: true },
  { key: 'p_nom_max',           label: 'P nom max',       type: 'number',                       unit: 'MW',    half: true },
  { key: 'marginal_cost',       label: 'Running cost',   type: 'number', defaultValue: '0',    unit: '€/MWh', half: true },
]

// Bus-picker fields carry metadata so the renderer can restrict by carrier.
// Used by Power-to-Heat / CHP / Demand variants to ensure (e.g.) a heating
// load only attaches to a heat-carrier bus.
interface BusFieldSpec extends FieldSpec { busCarrierFilter?: BusCarrier }

/** Cut to `n` characters on a word boundary, with an ellipsis when cut. */
function truncate(text: string, n: number): string {
  const flat = text.replace(/\s+/g, ' ').trim()
  if (flat.length <= n) return flat
  const cut = flat.slice(0, n)
  const lastSpace = cut.lastIndexOf(' ')
  return `${(lastSpace > n * 0.6 ? cut.slice(0, lastSpace) : cut).trimEnd()}…`
}

export const FIELD_MAP: Record<string, (FieldSpec | BusFieldSpec)[]> = {
  bus: [
    { key: 'name',    label: 'Name',       type: 'text',   required: true },
    { key: 'v_nom',   label: 'Voltage',    type: 'number', defaultValue: '1',  unit: 'kV',  half: true },
    { key: 'carrier', label: 'Carrier',    type: 'select', defaultValue: 'AC',              half: true, options: ['AC','DC','H2','heat','gas'] },
    { key: 'control', label: 'Control',    type: 'select', defaultValue: 'PQ',              half: true, options: ['PQ','PV','Slack'] },
    // x/y are the bus's geographic coordinates (longitude / latitude).
    // A canvas drop does NOT seed them: React Flow flow-space pixels are not
    // a geographic position, and an in-range pair (e.g. 45, 30) would be
    // accepted as one — a bus silently placed off the coast of Egypt, with
    // the backend then measuring line lengths to it. A dropped bus keeps
    // these '0' defaults, lands as unplaced (utils/geo.ts:44), and is picked
    // up by UnplacedBusesPanel. The drop point still reaches the canvas via
    // setPendingNodePosition below, which is a layout cache, not PyPSA data.
    { key: 'x',       label: 'Longitude',  type: 'number', defaultValue: '0',               half: true },
    { key: 'y',       label: 'Latitude',   type: 'number', defaultValue: '0',               half: true },
  ],
  // Transformer voltage-step presets used by the Type dropdown. Picking a
  // preset snaps v_nom_0 / v_nom_1 (and a sensible s_nom / x default) via
  // the DEPENDENT_DEFAULTS rule below. "Custom" leaves the voltage fields
  // free so the user can enter any pair.
  transformer: [
    { key: 'name',         label: 'Name',           type: 'text',   required: true },
    { key: 'bus0',         label: 'High-voltage bus',type: 'bus',   required: true,
      busCarrierFilter: 'electricity' } as BusFieldSpec,
    { key: 'bus1',         label: 'Low-voltage bus', type: 'bus',   required: true,
      busCarrierFilter: 'electricity' } as BusFieldSpec,
    { key: 'type', label: 'Voltage step',          type: 'select',
      defaultValue: 'Custom',
      options: ['380/220 kV','380/110 kV','380/132 kV','220/110 kV','220/132 kV',
        '132/33 kV','132/20 kV','110/33 kV','110/20 kV','33/11 kV','20/0.4 kV','Custom'] },
    { key: 'v_nom_0',      label: 'Declared HV voltage', type: 'number', defaultValue: '0', unit: 'kV',  half: true },
    { key: 'v_nom_1',      label: 'Declared LV voltage', type: 'number', defaultValue: '0', unit: 'kV',  half: true },
    { key: 's_nom',        label: 'S nom',          type: 'number',  unit: 'MVA', half: true },
    { key: 'r',            label: 'Resistance r',   type: 'number', defaultValue: '0.0', unit: 'pu', half: true },
    { key: 'x',            label: 'Reactance x',    type: 'number', unit: 'pu', half: true },
    { key: 'tap_ratio',    label: 'Tap ratio',      type: 'number', defaultValue: '1.0',              half: true },
    { key: 'phase_shift',  label: 'Phase shift',    type: 'number', defaultValue: '0.0', unit: '°',   half: true },
    { key: 's_nom_extendable', label: 'Let the optimiser size it', type: 'checkbox', defaultValue: 'false' },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
  ],
  line: [
    { key: 'name',             label: 'Name',         type: 'text',     required: true },
    { key: 'bus0',             label: 'From Bus',      type: 'bus',      required: false },
    { key: 'bus1',             label: 'To Bus',        type: 'bus',      required: false },
    { key: 'carrier',          label: 'Carrier',       type: 'select',   defaultValue: 'AC', options: ['AC','DC'], half: true },
    { key: 'length',           label: 'Length',        type: 'number', unit: 'km',    half: true },
    // r/x/b entered per km; SUBMIT_TRANSFORM multiplies by length before
    // sending PyPSA-native absolute Ohm / Siemens values. Defaults reflect
    // typical 380 kV overhead-line per-km values (r ~ 0.03, x ~ 0.3, b ~ 0).
    { key: 'r_per_km',         label: 'r',             type: 'number', unit: 'Ω/km', half: true },
    { key: 'x_per_km',         label: 'x',             type: 'number', unit: 'Ω/km', half: true },
    { key: 'b_per_km',         label: 'b',             type: 'number',   defaultValue: '0',   unit: 'S/km', half: true },
    { key: 's_nom',            label: 'S nom',         type: 'number', unit: 'MVA',  half: true },
    { key: 's_nom_extendable', label: 'S nom extendable', type: 'checkbox', defaultValue: 'false' },
    { key: 'inv_per_km_overnight', label: 'Overnight cost per km', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
  ],
  electrolyzer: [
    { key: 'name',         label: 'Name',                    type: 'text',   required: true },
    { key: 'bus0',         label: 'Electricity bus (input)', type: 'bus',    required: true,  busCarrierFilter: 'non-h2' } as BusFieldSpec,
    { key: 'bus1',         label: 'H₂ bus (output)',         type: 'bus',    required: true,  busCarrierFilter: 'h2' } as BusFieldSpec,
    { key: 'carrier',      label: 'Carrier',                 type: 'text',   defaultValue: 'H2' },
    { key: 'p_nom',        label: 'Capacity (electricity in)',         type: 'number', keepLabel: true, unit: 'MW',    half: true },
    { key: 'efficiency',   label: 'Efficiency',          type: 'number', keepLabel: true,               half: true },
    { key: 'p_min_pu',     label: 'p_min_pu',               type: 'number', defaultValue: '0',                  half: true },
    { key: 'p_nom_extendable', label: 'Let the optimiser size it',         type: 'checkbox', defaultValue: 'false' },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
    { key: 'marginal_cost',label: 'Running cost',          type: 'number', defaultValue: '0', unit: '€/MWh',  half: true },
  ],
  // Process unit (grid-to-process 07): rates per tonne in, efficiencies out. `processUnitLink` derives
  // bus2.. and efficiency, efficiency2.. on submit; the user never types an efficiency.
  process_unit: [
    { key: 'name',         label: 'Name',                      type: 'text',   required: true },
    { key: 'bus0',         label: 'Electricity bus (input)',   type: 'bus',    required: true,  busCarrierFilter: 'non-h2' } as BusFieldSpec,
    { key: 'bus1',         label: 'Product bus (output)',      type: 'bus',    required: true } as BusFieldSpec,
    { key: 'carrier',      label: 'Carrier',                   type: 'text',   defaultValue: 'process' },
    { key: 'p_nom',        label: 'Capacity (electricity in)', type: 'number', keepLabel: true, unit: 'MW', half: true },
    { key: 'product_per_t', label: 'Product per tonne',        type: 'number', rateBus: 'bus1', half: true,
      hint: 'How much the product bus counts for one tonne: 1 for a bus in tonnes, the energy content (MWh/t) for a bus in MWh.' },
    { key: 'el_kwh_per_t', label: 'Electricity per tonne',     type: 'number', unit: 'kWh/t', half: true },
    { key: 'in1_bus',      label: 'Input 1 bus',               type: 'bus',    required: true } as BusFieldSpec,
    { key: 'in1_rate',     label: 'Input 1 per tonne',         type: 'number', rateBus: 'in1_bus', half: true },
    { key: 'in2_bus',      label: 'Input 2 bus (optional)',    type: 'bus' } as BusFieldSpec,
    { key: 'in2_rate',     label: 'Input 2 per tonne',         type: 'number', rateBus: 'in2_bus', half: true },
    { key: 'in3_bus',      label: 'Input 3 bus (optional)',    type: 'bus' } as BusFieldSpec,
    { key: 'in3_rate',     label: 'Input 3 per tonne',         type: 'number', rateBus: 'in3_bus', half: true },
    { key: 'committable',  label: 'Must start and stop (unit commitment)', type: 'checkbox' },
    { key: 'p_min_pu',     label: 'Min load',                  type: 'number', keepLabel: true, half: true },
    { key: 'min_up_time',  label: 'Min up time',               type: 'number', keepLabel: true, unit: 'h', half: true },
    { key: 'min_down_time', label: 'Min down time (restart)',  type: 'number', keepLabel: true, unit: 'h', half: true },
  ],
  fuel_cell: [
    { key: 'name',         label: 'Name',                    type: 'text',   required: true },
    { key: 'bus0',         label: 'H₂ bus (input)',          type: 'bus',    required: true,  busCarrierFilter: 'h2' } as BusFieldSpec,
    { key: 'bus1',         label: 'Electricity bus (output)',type: 'bus',    required: true,  busCarrierFilter: 'non-h2' } as BusFieldSpec,
    { key: 'carrier',      label: 'Carrier',                 type: 'text',   defaultValue: 'H2' },
    { key: 'p_nom',        label: 'Capacity (H₂ in)',          type: 'number', keepLabel: true,  unit: 'MW',   half: true },
    { key: 'efficiency',   label: 'Efficiency',          type: 'number', keepLabel: true,              half: true },
    { key: 'p_nom_extendable', label: 'Let the optimiser size it',         type: 'checkbox', defaultValue: 'false' },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
    { key: 'marginal_cost',label: 'Running cost',          type: 'number', defaultValue: '0', unit: '€/MWh', half: true },
  ],
  // As genFields, plus the efficiency: without one, the unit's CO₂ is counted at 100 % and too low (E5-34).
  thermal: [
    { key: 'name',             label: 'Name',          type: 'text',     required: true },
    { key: 'bus',              label: 'Attach to Bus',  type: 'bus',      required: true },
    { key: 'carrier',          label: 'Carrier',        type: 'text',     defaultValue: 'gas' },
    { key: 'p_nom',            label: 'P nom',          type: 'number',   defaultValue: '0',    unit: 'MW',     half: true },
    { key: 'p_nom_extendable', label: 'Let the optimiser size it',     type: 'checkbox', defaultValue: 'false',               half: true },
    { key: 'p_nom_min',        label: 'P nom min',      type: 'number',   defaultValue: '0',    unit: 'MW',     half: true },
    { key: 'p_nom_max',        label: 'P nom max',      type: 'number',                         unit: 'MW',     half: true },
    { key: 'efficiency',       label: 'Efficiency',     type: 'number',                                         half: true },
    { key: 'marginal_cost',    label: 'Running cost',  type: 'number',   defaultValue: '0',    unit: '€/MWh',  half: true },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
  ],
  renewable: genFields('wind'),
  battery:   storFields('battery'),
  psh:       storFields('hydro'),
  hydrogen:  storFields('H2'),
  caes:      storFields('air'),
  flywheel:  storFields('flywheel'),
  // Power-to-Heat: Link from electricity → heat. The `carrier` field doubles
  // as the device-type discriminator (resistive vs heat-pump-air vs ground);
  // selecting a value also updates the efficiency default via a side-effect
  // in the form's `set` callback below.
  power_to_heat: [
    { key: 'name',         label: 'Name',                    type: 'text',   required: true },
    { key: 'carrier',      label: 'Type',                    type: 'select',
      defaultValue: 'heat-pump-air',
      options: ['resistive-heater', 'heat-pump-air', 'heat-pump-ground'] },
    { key: 'bus0',         label: 'Electricity bus (input)', type: 'bus', required: true,
      busCarrierFilter: 'electricity' } as BusFieldSpec,
    { key: 'bus1',         label: 'Heat bus (output)',       type: 'bus', required: true,
      busCarrierFilter: 'heat' } as BusFieldSpec,
    { key: 'p_nom',        label: 'Capacity (electricity in)',         type: 'number', keepLabel: true,  unit: 'MW',    half: true },
    { key: 'efficiency',   label: 'Efficiency / COP',                 type: 'number', keepLabel: true,                half: true },
    { key: 'p_nom_extendable', label: 'Let the optimiser size it',          type: 'checkbox', defaultValue: 'false' },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
    { key: 'marginal_cost',label: 'Running cost',           type: 'number', defaultValue: '0',   unit: '€/MWh', half: true },
  ],
  // CHP: Link from a fuel bus → electricity (efficiency) + heat (efficiency2).
  // Uses bus2 + the new efficiency2 field on LinkCreate. p_nom is fuel input
  // rate; outputs are fuel × efficiency / efficiency2 respectively.
  chp: [
    { key: 'name',         label: 'Name',                    type: 'text',   required: true },
    { key: 'bus0',         label: 'Fuel bus (input)',        type: 'bus', required: true,
      busCarrierFilter: 'gas' } as BusFieldSpec,
    { key: 'bus1',         label: 'Electricity bus (output)',type: 'bus', required: true,
      busCarrierFilter: 'electricity' } as BusFieldSpec,
    { key: 'bus2',         label: 'Heat bus (output)',       type: 'bus', required: true,
      busCarrierFilter: 'heat' } as BusFieldSpec,
    { key: 'carrier',      label: 'Carrier',                 type: 'text',   defaultValue: 'gas' },
    { key: 'p_nom',        label: 'Capacity (fuel in)',         type: 'number', keepLabel: true, unit: 'MW',    half: true },
    { key: 'efficiency',   label: 'Electrical efficiency',            type: 'number', keepLabel: true,                half: true },
    { key: 'efficiency2',  label: 'Thermal efficiency', type: 'number', keepLabel: true, like: 'efficiency',                half: true },
    { key: 'p_nom_extendable', label: 'Let the optimiser size it',          type: 'checkbox', defaultValue: 'false' },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
    { key: 'marginal_cost',label: 'Running cost',           type: 'number', defaultValue: '0',   unit: '€/MWh', half: true },
  ],
  // Thermal storage: PyPSA Store on a heat bus (e_nom only — power capacity
  // is set by whatever charging Link feeds it, not the Store itself).
  thermal_storage: [
    { key: 'name',             label: 'Name',           type: 'text', required: true },
    { key: 'bus',              label: 'Heat bus',       type: 'bus',  required: true,
      busCarrierFilter: 'heat' } as BusFieldSpec,
    { key: 'carrier',          label: 'Carrier',        type: 'text', defaultValue: 'heat' },
    { key: 'e_nom',            label: 'Energy capacity',type: 'number', unit: 'MWh', half: true },
    { key: 'e_nom_extendable', label: 'Let the optimiser size it',     type: 'checkbox', defaultValue: 'false', half: true },
    { key: 'e_cyclic',         label: 'Cyclic state-of-charge', type: 'checkbox' },
    { key: 'overnight_cost', label: 'Overnight cost', type: 'number', half: true },
    { key: 'lifetime', label: 'Lifetime', type: 'number', half: true },
  ],
  // Carrier-specific demand entries. The bus picker is filtered so the user
  // can't accidentally attach (e.g.) a hydrogen load to an AC bus.
  load_elec: [
    { key: 'name',    label: 'Name',           type: 'text',   required: true },
    { key: 'bus',     label: 'Electricity bus',type: 'bus',    required: true,
      busCarrierFilter: 'electricity' } as BusFieldSpec,
    { key: 'carrier', label: 'Carrier',        type: 'text',   defaultValue: 'AC' },
    { key: 'p_set',   label: 'P set',          type: 'number', defaultValue: '0', unit: 'MW' },
  ],
  load_h2: [
    { key: 'name',    label: 'Name',          type: 'text',   required: true },
    { key: 'bus',     label: 'H₂ bus',        type: 'bus',    required: true,
      busCarrierFilter: 'h2' } as BusFieldSpec,
    { key: 'carrier', label: 'Carrier',       type: 'text',   defaultValue: 'H2' },
    { key: 'p_set',   label: 'P set',         type: 'number', defaultValue: '0', unit: 'MW' },
  ],
  load_heat: [
    { key: 'name',    label: 'Name',          type: 'text',   required: true },
    { key: 'bus',     label: 'Heat bus',      type: 'bus',    required: true,
      busCarrierFilter: 'heat' } as BusFieldSpec,
    { key: 'carrier', label: 'Carrier',       type: 'text',   defaultValue: 'heat' },
    { key: 'p_set',   label: 'P set',         type: 'number', defaultValue: '0', unit: 'MW' },
  ],
}

/**
 * Palette id → the field a drop-on-a-bus prefills (spec D27).
 *
 * 17 of the 18 palette items have a terminal. `bus` is deliberately absent:
 * it IS the terminal, so dropping a bus onto a bus behaves as a plain canvas
 * drop. The six branch types take `bus0`; the eleven single-terminal types
 * take `bus`.
 *
 * The orphan FIELD_MAP keys `link` / `generator` / `load` are not listed —
 * they are unreachable from the live UI and are deleted in the same change as
 * AssetPalette.tsx (spec D29).
 */
/** The placed bus nearest a map point (great circle), or null when none is placed. */
export function nearestPlacedBus(
  at: { lat: number; lng: number },
  buses: ReadonlyArray<{ name: string; x?: number | null; y?: number | null }>,
): string | null {
  let best: string | null = null, bestKm = Infinity
  for (const b of buses) {
    const ll = busLatLng({ x: b.x, y: b.y })
    if (!ll) continue
    const km = haversineKm([at.lat, at.lng], ll)
    if (km < bestKm) { best = b.name; bestKm = km }
  }
  return best
}

export const TERMINAL_FIELD: Record<string, 'bus' | 'bus0'> = {
  line: 'bus0', transformer: 'bus0',
  electrolyzer: 'bus0', fuel_cell: 'bus0', process_unit: 'bus0', power_to_heat: 'bus0', chp: 'bus0',
  thermal: 'bus', renewable: 'bus',
  battery: 'bus', psh: 'bus', caes: 'bus', flywheel: 'bus', hydrogen: 'bus',
  thermal_storage: 'bus',
  load_elec: 'bus', load_h2: 'bus', load_heat: 'bus',
}

const AUTO_PREFIX: Record<string, string> = {
  bus: 'Bus', line: 'Line', transformer: 'Tx',
  thermal: 'Gas', renewable: 'Wind',
  battery: 'Battery', psh: 'PSH', hydrogen: 'H2', caes: 'CAES', flywheel: 'FW',
  electrolyzer: 'Electrolyzer', fuel_cell: 'FuelCell', process_unit: 'Process',
  power_to_heat: 'P2H', chp: 'CHP', thermal_storage: 'TES',
  load_elec: 'Load', load_h2: 'H2Load', load_heat: 'HeatLoad',
}

const QUERY_KEY: Record<string, string> = {
  bus: 'buses', line: 'lines', transformer: 'transformers',
  thermal: 'generators', renewable: 'generators',
  battery: 'storage_units', psh: 'storage_units', hydrogen: 'storage_units',
  caes: 'storage_units', flywheel: 'storage_units',
  electrolyzer: 'links', fuel_cell: 'links', process_unit: 'links',
  power_to_heat: 'links', chp: 'links',
  thermal_storage: 'stores',
  load_elec: 'loads', load_h2: 'loads', load_heat: 'loads',
}

// The class each palette item creates lives with the rest of the palette data.
const COMPONENT_TYPE: Record<string, string> = PALETTE_COMPONENT_TYPE

type CreateFn = (p: Record<string, unknown>, basis?: CostBasis) => Promise<unknown>

const CREATE_FN: Record<string, CreateFn> = {
  bus:           p => networkApi.createBus(p as Partial<Bus>),
  line:          p => networkApi.createLine(p as Partial<Line>),
  transformer:   p => networkApi.createTransformer(p as Partial<Transformer>),
  electrolyzer:  (p, b) => networkApi.createLink(p as Partial<Link>, b),
  fuel_cell:     (p, b) => networkApi.createLink(p as Partial<Link>, b),
  process_unit:  (p, b) => networkApi.createLink(p as Partial<Link>, b),
  power_to_heat: (p, b) => networkApi.createLink(p as Partial<Link>, b),
  chp:           (p, b) => networkApi.createLink(p as Partial<Link>, b),
  thermal:       (p, b) => networkApi.createGenerator(p as Partial<Generator>, b),
  renewable:     (p, b) => networkApi.createGenerator(p as Partial<Generator>, b),
  battery:       (p, b) => networkApi.createStorageUnit(p as Partial<StorageUnit>, b),
  psh:           (p, b) => networkApi.createStorageUnit(p as Partial<StorageUnit>, b),
  hydrogen:      (p, b) => networkApi.createStorageUnit(p as Partial<StorageUnit>, b),
  caes:          (p, b) => networkApi.createStorageUnit(p as Partial<StorageUnit>, b),
  flywheel:      (p, b) => networkApi.createStorageUnit(p as Partial<StorageUnit>, b),
  thermal_storage: (p, b) => networkApi.createStore(p as Partial<Store>, b),
  load_elec:     p => networkApi.createLoad(p as Partial<Load>),
  load_h2:       p => networkApi.createLoad(p as Partial<Load>),
  load_heat:     p => networkApi.createLoad(p as Partial<Load>),
}

// Per-asset payload transformer. Runs AFTER form → payload coercion in
// `createMut` and BEFORE the API call. Keep narrowly scoped: only for fields
// the UI displays differently from PyPSA's storage format. Today: Line r/x/b
// are entered as Ω/km · S/km but PyPSA stores absolute Ω · S.
const SUBMIT_TRANSFORM: Record<string, (p: Record<string, unknown>) => Record<string, unknown>> = {
  process_unit: processUnitLink,
  line: (p) => {
    const L = Number(p.length ?? 0) || 0
    const out = { ...p }
    out.r = (Number(p.r_per_km ?? 0) || 0) * L
    out.x = (Number(p.x_per_km ?? 0) || 0) * L
    out.b = (Number(p.b_per_km ?? 0) || 0) * L
    delete out.r_per_km
    delete out.x_per_km
    delete out.b_per_km
    return out
  },
}

// Power-to-Heat: when the user picks a device type via the carrier dropdown,
// snap efficiency to a sensible default (resistive ≈ 1.0, air-source HP ≈ 3.5,
// ground-source HP ≈ 4.5). Kept as a per-id table so future asset types can
// plug in their own dependent-default rules without growing the `set` body.
const DEPENDENT_DEFAULTS: Record<string, (key: string, value: string) => Partial<Record<string, string>> | null> = {
  power_to_heat: (key, value) => {
    if (key !== 'carrier') return null
    const efficiency = ({
      'resistive-heater':  '1.0',
      'heat-pump-air':     '3.5',
      'heat-pump-ground':  '4.5',
    } as Record<string, string>)[value]
    return efficiency ? { efficiency } : null
  },
  // Transformer: picking a voltage-step preset snaps v_nom_0 / v_nom_1 plus
  // typical s_nom + reactance. Mirrors the backend's _TRANSFORMER_PRESETS
  // table; keep the two in sync if you add or change presets.
  transformer: (key, value) => {
    if (key !== 'type') return null
    const presets: Record<string, { v_nom_0: string; v_nom_1: string; s_nom: string; x: string }> = {
      '380/220 kV': { v_nom_0: '380', v_nom_1: '220', s_nom: '600', x: '0.08' },
      '380/110 kV': { v_nom_0: '380', v_nom_1: '110', s_nom: '600', x: '0.10' },
      '380/132 kV': { v_nom_0: '380', v_nom_1: '132', s_nom: '600', x: '0.10' },
      '220/110 kV': { v_nom_0: '220', v_nom_1: '110', s_nom: '300', x: '0.10' },
      '220/132 kV': { v_nom_0: '220', v_nom_1: '132', s_nom: '300', x: '0.10' },
      '132/33 kV':  { v_nom_0: '132', v_nom_1: '33',  s_nom: '100', x: '0.12' },
      '132/20 kV':  { v_nom_0: '132', v_nom_1: '20',  s_nom: '60',  x: '0.12' },
      '110/33 kV':  { v_nom_0: '110', v_nom_1: '33',  s_nom: '80',  x: '0.12' },
      '110/20 kV':  { v_nom_0: '110', v_nom_1: '20',  s_nom: '60',  x: '0.12' },
      '33/11 kV':   { v_nom_0: '33',  v_nom_1: '11',  s_nom: '25',  x: '0.10' },
      '20/0.4 kV':  { v_nom_0: '20',  v_nom_1: '0.4', s_nom: '1',   x: '0.06' },
    }
    return presets[value] ?? null
  },
}

// ── Fields from the asset schema (S1d) ───────────────────────────────────────

/**
 * A field as the asset schema describes it: the descriptor's label (unless the
 * variant keeps its own), its display unit and scale, and the default turned
 * from the stored unit into the display one (0.95 → 95 %). A field the schema
 * does not describe (a Bus's, r/x/b per km) is returned as it is.
 */
export function withDescriptor(
  f: FieldSpec, schema: AssetSchema | undefined, newUnit?: NewUnitDefaults, itemId?: string,
): FieldSpec {
  if (f.type !== 'number' && f.type !== 'checkbox') return f
  // What a new unit starts from: the palette item's own value, else the class's, else the field's literal.
  const own = newUnitStart(newUnit, itemId, f.key)
  const start = own === undefined ? f : { ...f, defaultValue: String(own) }
  const d = schema?.groups.flatMap(g => g.fields).find(x => x.key === (f.like ?? f.key))
  if (!d) return start
  const label = f.keepLabel ? f.label : d.label
  if (f.type === 'checkbox') return { ...start, label }
  const defaultValue = start.defaultValue === undefined || start.defaultValue === ''
    ? start.defaultValue : tidy(parseFloat(start.defaultValue) * d.scale)
  return { ...start, label, unit: d.unit_display ? unitLabel(d.unit_display) : undefined, scale: d.scale, defaultValue }
}

/** A stored-unit value (a dependent default) in a field's display unit. */
function toDisplay(f: FieldSpec | undefined, stored: string): string {
  return f?.scale && f.scale !== 1 && stored !== '' ? tidy(parseFloat(stored) * f.scale) : stored
}

// A storage unit's investment is its two parts (power and energy), each with
// its own lifetime; the quick-add form leaves them to the asset's card.
const STORAGE_PRICING_NOTE = 'Price the power and energy parts on the asset’s card after adding it.'

// ── Component ─────────────────────────────────────────────────────────────────

/**
 * Waits for the class's asset schema before the form exists: the form's
 * starting values are display units, which only the schema knows (a default
 * of 0.95 shown under "%" would save 0.0095). Waits for the starting values
 * too: they are the backend's, and the form holds none to open on.
 */
export default function CreationForm({ item }: { item: CreationRequest }) {
  const cls = COMPONENT_TYPE[item.id] ?? ''
  const described = SCHEMA_CLASSES.has(cls)
  const { data: schema } = useAssetSchema(described ? cls : null)
  const { data: newUnits, failed, retry } = useNewUnitDefaultsState()
  if (failed) {
    return (
      <p className="p-3 text-xs text-muted" role="alert">
        {NEW_UNIT_DEFAULTS_FAILED}{' '}
        <button type="button" className="underline text-text" onClick={retry}>Try again</button>
      </p>
    )
  }
  if ((described && !schema) || !newUnits) return <p className="p-3 text-xs text-muted">Loading…</p>
  return <CreationFormBody item={item} schema={schema} newUnit={newUnits[cls]} />
}

function CreationFormBody({ item, schema, newUnit }: {
  item: CreationRequest; schema: AssetSchema | undefined; newUnit: NewUnitDefaults | undefined
}) {
  const currentProject = useUIStore(s => s.currentProject)
  // A drop onto the 3D site view (D16): the site restricts the terminal
  // bus to its members (offered AND validated), prefills the primary one,
  // seeds a dropped bus's coordinates from the ground point, and the
  // created asset is placed there. A live subscription: a site deleted
  // mid-form degrades to a plain drop.
  const dropSite = useSitesStore(s => (item.dropSite ? s.siteById(currentProject, item.dropSite.siteId) : null))
  const { setCreationItem, setSelectedComponent, setPendingNodePosition } = useUIStore()
  const qc = useQueryClient()
  const solveMode = useSolveMode()
  // Attributes the user has added to THIS palette type (spec D23). The scope
  // key is the palette id, not the component class: two palette items can map
  // to one class (thermal and renewable are both Generators) and the choice
  // belongs to the item the user clicked.
  const [extraKeys, setExtraKeys] = useState<string[]>(() => loadExtras(creationScope(item.id)))
  const [picking, setPicking] = useState(false)
  const { data: catalog } = useCatalog(COMPONENT_TYPE[item.id] ?? null)

  const baseFields = useMemo(() => (FIELD_MAP[item.id] ?? []).map(f => withDescriptor(f, schema, newUnit, item.id)), [item.id, schema, newUnit])
  const qKey = QUERY_KEY[item.id] ?? ''
  const prefix = AUTO_PREFIX[item.id] ?? 'Asset'

  const allBuses = useMemo(
    () => qc.getQueryData<Array<{ name: string; carrier?: string; unit?: string; x?: number | null; y?: number | null }>>(nk(currentProject, 'buses')) ?? [],
    [qc, currentProject],
  )
  const busNames = useMemo(() => allBuses.map(b => b.name).sort(), [allBuses])

  // The unit a process-unit rate is counted in: the chosen bus's own (tonnes, else MWh).
  const rateUnit = (busName: string | undefined): string => {
    const u = allBuses.find(b => b.name === (busName ?? '').trim())?.unit?.trim()
    return `${u === 't' ? 't' : 'MWh'}/t`
  }

  const filteredBusNames = (filter: BusCarrier | undefined): string[] => {
    if (!filter) return busNames
    return allBuses
      .filter(b => carrierMatches(b.carrier ?? '', filter))
      .map(b => b.name)
      .sort()
  }

  const [form, setForm] = useState<Record<string, string>>(() => {
    const existingCount = (qc.getQueryData<unknown[]>(nk(useUIStore.getState().currentProject, qKey)) ?? []).length
    const init: Record<string, string> = {}
    baseFields.forEach(f => { init[f.key] = f.defaultValue ?? '' })
    init.name = `${prefix} ${existingCount + 1}`
    // Terminal prefill from a drop-on-a-bus (spec D27). Applied only when the
    // target bus passes the field's own carrier filter — otherwise the form
    // opens unprefilled and the existing mismatch line ("No H₂ bus in
    // network…") does the explaining, rather than a hydrogen bus silently
    // landing in an electricity-only terminal.
    //
    // A schematic drop deliberately does NOT seed init.x / init.y (spec D28):
    // React Flow flow-space pixels are not a geographic position. See the
    // comment on FIELD_MAP.bus's x/y fields.
    const terminal = TERMINAL_FIELD[item.id]
    if (item.dropBusName && terminal) {
      const spec = baseFields.find(f => f.key === terminal) as BusFieldSpec | undefined
      if (spec && filteredBusNames(spec.busCarrierFilter).includes(item.dropBusName)) {
        init[terminal] = item.dropBusName
      }
    }
    // A map drop (plan M4): the point under the pointer is a real geographic
    // position. A dropped BUS lands there; any other asset dropped on empty
    // map gets the nearest PLACED bus as its terminal (a drop on a marker
    // already prefilled it above, and wins).
    if (item.dropLatLng && !item.dropSite) {
      if (item.id === 'bus') {
        init.x = String(Math.round(item.dropLatLng.lng * 1e6) / 1e6)
        init.y = String(Math.round(item.dropLatLng.lat * 1e6) / 1e6)
      } else if (terminal && !init[terminal]) {
        const spec = baseFields.find(f => f.key === terminal) as BusFieldSpec | undefined
        const allowed = new Set(filteredBusNames(spec?.busCarrierFilter))
        const nearest = nearestPlacedBus(item.dropLatLng, allBuses.filter(b => allowed.has(b.name)))
        if (nearest) init[terminal] = nearest
      }
    }
    if (dropSite && item.dropSite) {
      // Site drop: the primary bus first, else the first member that passes
      // the field's carrier filter; nothing if none does (the mismatch line
      // explains, as for a bus drop).
      if (terminal) {
        const spec = baseFields.find(f => f.key === terminal) as BusFieldSpec | undefined
        const allowed = spec ? filteredBusNames(spec.busCarrierFilter) : []
        const candidates = [primaryBus(dropSite), ...dropSite.buses].filter((b): b is string => !!b)
        const pick = candidates.find(b => allowed.includes(b))
        if (pick) init[terminal] = pick
      }
      // A dropped BUS is placed on the map where it landed: the ground point
      // is a real geographic position (metres from the site origin), unlike
      // a schematic drop's flow-space pixels (D28).
      if (item.id === 'bus') {
        const ll = fromLocal(dropSite.origin, item.dropSite.ground)
        init.x = String(Math.round(ll.lng * 1e6) / 1e6)
        init.y = String(Math.round(ll.lat * 1e6) / 1e6)
      }
    }
    return init
  })
  // A cost field's unit and scale follow the bus the new asset attaches to (a tonne bus: per tonne, scale 1;
  // 05d), so a value typed per tonne is not stored x1000. The initial values above stay in the class's units.
  const sizeBus = (form.bus ?? form.bus0 ?? '') || null
  const { data: liveSchema, unitsReady, unitsFailed, retryUnits } = useAssetSchema(SCHEMA_CLASSES.has(COMPONENT_TYPE[item.id] ?? '') ? COMPONENT_TYPE[item.id] : null, null, sizeBus)
  const fields = useMemo(() => (FIELD_MAP[item.id] ?? []).map(f => withDescriptor(f, liveSchema ?? schema, newUnit, item.id)), [item.id, liveSchema, schema, newUnit])
  const [errors, setErrors] = useState<Record<string, string>>({})

  const set = (k: string, v: string) => {
    setForm(f => {
      const next = { ...f, [k]: v }
      // Apply dependent-default rules for this asset type. Used by Power-to-Heat
      // to bump efficiency when the device type changes (carrier dropdown).
      // The rules speak stored units (COP 3.5); the form holds display ones.
      const updates = DEPENDENT_DEFAULTS[item.id]?.(k, v)
      if (updates) {
        for (const [key, stored] of Object.entries(updates)) {
          if (stored !== undefined) next[key] = toDisplay(fields.find(x => x.key === key), stored)
        }
      }
      return next
    })
    if (errors[k]) setErrors(e => { const n = { ...e }; delete n[k]; return n })
  }

  const validate = () => {
    const errs: Record<string, string> = {}
    if (!form.name?.trim()) errs.name = 'Name is required'
    fields.forEach(f => {
      if (f.required && f.type === 'bus' && !form[f.key]?.trim()) {
        // bus field not strictly required for line/link (can connect later)
      }
      // A site drop may only attach to the site's own buses (D16): a typed
      // outsider would create the asset off-site and leave an orphan placement.
      if (dropSite && f.type === 'bus' && form[f.key]?.trim() && !dropSite.buses.includes(form[f.key].trim())) {
        errs[f.key] = `Not a bus of ${dropSite.name}`
      }
      if (f.type === 'number' && form[f.key] !== '' && isNaN(parseFloat(form[f.key] ?? ''))) {
        errs[f.key] = 'Must be a number'
      }
    })
    setErrors(errs)
    return Object.keys(errs).length === 0
  }

  /**
   * The fields D22 says to show for the form's current state — the single
   * source for BOTH the render and the submit payload.
   *
   * Keeping them in step is load-bearing, not tidiness: the payload loop used
   * to enumerate every field, so the moment a field became hideable it would
   * post a value the user never saw. With `p_nom_max` in the list that means
   * `p_nom_max: 0` on every non-extendable generator — a silent capacity cap
   * of zero.
   */
  const visibleFields = fields.filter(f => isRevealed(f.key, {
    mode: solveMode,
    extendable: form.p_nom_extendable === 'true'
      || form.e_nom_extendable === 'true'
      || form.s_nom_extendable === 'true',
    committable: form.committable === 'true',
    noSlackBus: false,   // the creation form makes no network-wide claim
  }))

  const createMut = useMutation({
    mutationFn: async () => {
      if (!validate()) throw new Error('validation')
      const payload: Record<string, unknown> = {}
      visibleFields.forEach(f => {
        const v = form[f.key] ?? ''
        if (f.type === 'number') {
          // A blank number falls back to 0 only where the field declares a
          // default — that is the long-standing behaviour and every existing
          // field declares one. A field with NO default (p_nom_max) is omitted
          // instead, so the model's own sentinel applies rather than a zero.
          // Display → stored unit (S1d): €/kW → €/MW, % → a share.
          if (v !== '') payload[f.key] = parseFloat(v) / (f.scale ?? 1)
          else if (f.defaultValue !== undefined) payload[f.key] = 0
        }
        else if (f.type === 'checkbox') payload[f.key] = v === 'true'
        else payload[f.key] = v
      })
      // The loop above enumerates `fields`, so an extras value would be
      // rendered and never sent — the exact lie D20 names. extrasPatch closes
      // it, after the loop so a curated key always wins.
      Object.assign(payload, extrasPatch(form, extraKeys))
      const fn = CREATE_FN[item.id]
      if (!fn) throw new Error(`Unknown asset type: ${item.id}`)
      const transform = SUBMIT_TRANSFORM[item.id]
      return fn(transform ? transform(payload) : payload, costBasisOf(liveSchema ?? schema))
    },
    onSuccess: () => {
      const proj = useUIStore.getState().currentProject
      const invalidateKeys = [qKey, 'buses']
      invalidateKeys.forEach(k => qc.invalidateQueries({ queryKey: nk(proj, k) }))
      const name = form.name.trim()
      // Drop-position handoff. Only Bus drops carry a meaningful position —
      // generators / loads / etc. are positioned on the canvas relative to
      // their parent bus, not as standalone nodes, so a drop coord doesn't
      // map to anything for them. Send it to the canvas via pendingNodePosition
      // which TopologyCanvas reads in a useEffect once the new bus appears.
      if (item.dropPosition && item.id === 'bus') {
        setPendingNodePosition({ name, position: item.dropPosition })
      }
      // Site drop (D16): place the new asset where it landed. An orphan for
      // the instant before the query refetches is harmless (D14). A new bus
      // also joins the site.
      if (item.dropSite) {
        const { siteId, ground } = item.dropSite
        const cls = COMPONENT_TYPE[item.id] ?? item.id
        const store = useSitesStore.getState()
        // Only a placeable class gets a placement; the asset exists either
        // way, so this must never throw after the create succeeded.
        if (PLACEABLE_CLASSES.has(cls)) store.setPlacement(proj, siteId, `${cls}:${name}`, { x: ground.x, y: ground.y, heading: 0 })
        if (item.id === 'bus') {
          const site = store.siteById(proj, siteId)
          if (site && !site.buses.includes(name)) store.setSiteBuses(proj, siteId, [...site.buses, name])
        }
      }
      setCreationItem(null)
      setSelectedComponent({ type: COMPONENT_TYPE[item.id] ?? item.id, name })
      // Next step (UX-flow #24): a Load, Generator or Link takes a time series.
      const cls = COMPONENT_TYPE[item.id] ?? item.id
      if (cls === 'Load' || cls === 'Generator' || cls === 'Link') {
        toast.success((t) => (
          <span className="flex items-center gap-2" data-testid="asset-added-toast">
            <span>{item.label} "{name}" added</span>
            <button type="button" className="underline font-medium" data-testid="asset-give-time-series"
              onClick={() => { toast.dismiss(t.id); openTimeSeriesFor(cls, name, { field: cls === 'Generator' ? 'p_max_pu' : 'p_set', openEditor: true }) }}
            >Next: give it a time series ›</button>
          </span>
        ), { duration: 8000 })
      } else {
        toast.success(`${item.label} "${name}" added`)
      }
    },
    onError: (e: Error) => {
      // blockerMessage: a refused write (e.g. 409 cost_basis_mismatch, quiet in the interceptor) shows the backend's sentence.
      if (e.message !== 'validation') toast.error(blockerMessage(e))
    },
  })

  const inp = 'bg-bg border border-border rounded px-2 py-1.5 text-xs focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20 w-full'
  const lbl = 'block text-[10px] font-medium text-text mb-0.5'
  const errCls = 'text-[9px] text-danger mt-0.5'

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-border shrink-0">
        <div>
          <p className="text-[9px] font-bold text-eyebrow uppercase tracking-widest">ADD</p>
          <p className="text-sm font-semibold text-text">{item.label}</p>
        </div>
        <button
          onClick={() => setCreationItem(null)}
          className="p-1 text-muted hover:text-text transition-colors"
          title="Close"
        >
          <X size={14} />
        </button>
      </div>

      {/* Form body */}
      <div className="flex-1 overflow-y-auto px-3 py-3">
        <div className="grid grid-cols-2 gap-x-2 gap-y-2.5">
          {/* D22 rule 1: p_nom_min / p_nom_max stay hidden until the asset is
              extendable, so the create and edit forms stop disagreeing about
              when they are shown (criterion 34). */}
          {visibleFields.map(f => {
            const colSpan = f.half ? '' : 'col-span-2'
            const error = errors[f.key]

            if (f.type === 'checkbox') {
              return (
                <label key={f.key} className="col-span-2 flex items-center gap-1.5 cursor-pointer py-0.5">
                  <input
                    type="checkbox"
                    checked={form[f.key] === 'true'}
                    onChange={e => set(f.key, e.target.checked ? 'true' : 'false')}
                    className="accent-accent"
                  />
                  <span className="text-xs text-text">{f.label}</span>
                </label>
              )
            }

            if (f.type === 'bus') {
              const bf = f as BusFieldSpec
              // A site drop offers only the site's own buses (D16).
              const inNetwork = filteredBusNames(bf.busCarrierFilter)
              const availBuses = dropSite ? inNetwork.filter(b => dropSite.buses.includes(b)) : inNetwork
              const noMatch = bf.busCarrierFilter !== undefined && inNetwork.length === 0
              // The network has one, the site does not: a different remedy.
              const noMatchInSite = !!dropSite && bf.busCarrierFilter !== undefined && inNetwork.length > 0 && availBuses.length === 0
              const warnLabel = ({
                'h2': 'H₂', 'non-h2': 'non-H₂', 'electricity': 'electricity',
                'heat': 'heat', 'gas': 'gas/biomass',
              } as Record<string, string>)[bf.busCarrierFilter ?? ''] ?? bf.busCarrierFilter
              return (
                <div key={f.key} className="col-span-2">
                  <label className={lbl}>{f.label}{f.required ? ' *' : ''}</label>
                  <BusAutocomplete
                    value={form[f.key] ?? ''}
                    onChange={v => set(f.key, v)}
                    buses={availBuses}
                    allowUnknown={!dropSite}
                    placeholder="Select bus…"
                  />
                  {noMatch && (
                    <p className="flex items-center gap-1 text-[9px] text-warn mt-0.5">
                      <AlertTriangle size={10} />
                      No {warnLabel} bus in network — add one first
                    </p>
                  )}
                  {noMatchInSite && (
                    <p className="flex items-center gap-1 text-[9px] text-warn mt-0.5">
                      <AlertTriangle size={10} />
                      No {warnLabel} bus in site {dropSite!.name} — add one to the site first (Satellite view → Edit buses)
                    </p>
                  )}
                  {error && <p className={errCls}>{error}</p>}
                </div>
              )
            }

            if (f.type === 'select') {
              return (
                <div key={f.key} className={colSpan}>
                  <label className={lbl}>{f.label}</label>
                  <select className={inp} value={form[f.key] ?? ''} onChange={e => set(f.key, e.target.value)}>
                    {(f.options ?? []).map(o => <option key={o} value={o}>{o}</option>)}
                  </select>
                  {error && <p className={errCls}>{error}</p>}
                </div>
              )
            }

            if (f.type === 'number') {
              return (
                <div key={f.key} className={colSpan}>
                  <label className={lbl}>
                    {f.label}{(() => {
                      const u = f.rateBus ? rateUnit(form[f.rateBus]) : f.unit
                      return u ? <span className="text-muted font-normal"> ({u})</span> : null
                    })()}
                  </label>
                  <input
                    type="number" step="any"
                    className={inp}
                    value={form[f.key] ?? ''}
                    onChange={e => set(f.key, e.target.value)}
                  />
                  {f.hint && <p className="text-[9px] text-muted mt-0.5">{f.hint}</p>}
                  {error && <p className={errCls}>{error}</p>}
                </div>
              )
            }

            // text
            return (
              <div key={f.key} className={colSpan}>
                <label className={lbl}>{f.label}{f.required ? ' *' : ''}</label>
                <input
                  type="text"
                  className={inp}
                  value={form[f.key] ?? ''}
                  onChange={e => set(f.key, e.target.value)}
                />
                {error && <p className={errCls}>{error}</p>}
              </div>
            )
          })}

          {COMPONENT_TYPE[item.id] === 'StorageUnit' && (
            <p className="col-span-2 text-[10px] text-muted" data-testid="storage-pricing-note">
              {STORAGE_PRICING_NOTE}
            </p>
          )}

          {/* "+ Add parameter" (spec D23). Lists the component's Input
              attributes the form does not already show; default_text stands in
              whenever `default` is null, so an unbounded attribute reads `inf`
              rather than blank (criterion 30). Adding one never seeds a value —
              the field opens empty and PyPSA's default applies until the user
              types one. */}
          {catalog && (
            <div className="col-span-2 mt-2 pt-2 border-t border-border">
              {extraKeys.map(k => {
                const attr = catalog.attributes.find(a => a.name === k)
                return (
                  <label key={k} className="flex items-center gap-1.5 mb-1">
                    <span className="text-[10px] text-muted w-32 shrink-0 truncate"
                          title={attr?.description ?? k}>
                      {k}{attr?.unit ? ` (${attr.unit})` : ''}
                    </span>
                    <input
                      value={form[k] ?? ''}
                      onChange={e => set(k, e.target.value)}
                      placeholder={attr?.default_text ?? ''}
                      className="flex-1 bg-bg border border-border rounded px-1.5 py-0.5 text-xs"
                    />
                  </label>
                )
              })}
              {picking ? (
                <select
                  autoFocus
                  value=""
                  onChange={e => {
                    const v = e.target.value
                    if (!v) return
                    const next = [...extraKeys, v]
                    setExtraKeys(next)
                    saveExtras(creationScope(item.id), next)
                    setPicking(false)
                  }}
                  onBlur={() => setPicking(false)}
                  className="w-full bg-bg border border-accent rounded px-1.5 py-0.5 text-xs"
                >
                  <option value="">Choose a parameter…</option>
                  {catalog.attributes
                    .filter(a => a.status.startsWith('Input')
                      && !fields.some(f => f.key === a.name)
                      && !extraKeys.includes(a.name))
                    .map(a => (
                      // Criterion 30 wants type, unit, description AND default.
                      // The description is truncated inline because a native
                      // <option> cannot wrap, and carried whole in `title` —
                      // a tooltip alone would not be "shown".
                      <option key={a.name} value={a.name}
                              title={a.description ?? undefined}>
                        {a.name}{a.unit ? ` (${a.unit})` : ''} — {a.type}, default {a.default_text || '—'}
                        {a.description ? ` — ${truncate(a.description, 70)}` : ''}
                      </option>
                    ))}
                </select>
              ) : (
                <button type="button" onClick={() => setPicking(true)}
                        className="text-[10px] text-link underline underline-offset-2">+ Add parameter</button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Footer */}
      {!unitsReady && (
        <div className="px-3 pt-2 shrink-0">
          <FieldsPending variant="line" failed={unitsFailed} onRetry={retryUnits} />
        </div>
      )}
      <div className="flex gap-2 px-3 py-2 border-t border-border shrink-0">
        <button
          onClick={() => setCreationItem(null)}
          className="flex-1 py-1.5 border border-border rounded text-xs text-muted hover:text-text transition-colors"
        >
          Cancel
        </button>
        <button
          onClick={() => createMut.mutate()}
          disabled={createMut.isPending || !unitsReady}
          className="flex-1 py-1.5 bg-accent text-on-accent rounded text-xs font-semibold hover:bg-accent/90 transition-colors disabled:opacity-50"
        >
          {createMut.isPending ? 'Adding…' : 'Add to Network'}
        </button>
      </div>
    </div>
  )
}
