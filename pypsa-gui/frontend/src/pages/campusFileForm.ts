// The Campus file as a form (template-e2e 53). The file is one YAML mapping under
// `campus`; every number in it is `{value, source}` (gridspine/ingest/campus.py).
// These helpers walk the parsed tree so the form can show plain labels and write
// the same tree back; the YAML text itself is read and written by the caller.
import { isMap, isScalar, type Document } from 'yaml'
import { sentenceCase } from '../plainNames'

export type Tree = unknown
export type Path = (string | number)[]
/** What the form asks of the file: set a value, or remove a list row. */
export interface FormEdits { onSet: (path: Path, value: unknown) => void; onRemove: (path: Path) => void }


/** Plain names for the keys the Campus file uses most; any other key reads as sentence case. */
const LABELS: Record<string, string> = {
  pf: 'Power factor',
  pcc: 'Point of common coupling',
  bus: 'Bus',
  vn_kv: 'Nominal voltage (kV)',
  vm_pu: 'Voltage set-point (per unit)',
  sk_max_mva: 'Maximum short-circuit power (MVA)',
  sk_min_mva: 'Minimum short-circuit power (MVA)',
  sk_normal_mva: 'Normal short-circuit power (MVA)',
  rx_max: 'Resistance to reactance, maximum',
  rx_min: 'Resistance to reactance, minimum',
  rx_normal: 'Resistance to reactance, normal',
  p_connection_mw: 'Contracted connection capacity (MW)',
  tie_normally_open: 'Connection is a normally open tie',
  pypsa_name: 'Name in the project',
  pypsa_names: 'Links of this connection',
  from_bus: 'From bus',
  to_bus: 'To bus',
  f_hz: 'Frequency (Hz)',
  fault_bus: 'Fault bus',
  i_pickup_ka: 'Pickup, phase current (kA)',
  i_pickup_e_ka: 'Pickup, earth current (kA)',
  t_min_s: 'Shortest operating time (s)',
}

/** The side of a transformer a relay measures on, as the file writes it, in words. */
export const RELAY_SIDE_WORDS: Record<string, string> = { hv: 'High voltage', lv: 'Low voltage' }

/** One row of a list in words ("Bus 1"): the singular of the list's key, else "Item 1". */
const SINGULAR: Record<string, string> = {
  buses: 'Bus', cables: 'Cable', lines: 'Line', transformers: 'Transformer', units: 'Unit', loads: 'Load',
  compensation: 'Compensation device', series_capacitors: 'Series capacitor', params: 'Parameter',
  relays: 'Relay',
}
export const itemLabel = (listKey: string, index: number): string => `${SINGULAR[listKey] ?? 'Item'} ${index + 1}`

export const campusLabel = (key: string): string => LABELS[key] ?? sentenceCase(key)

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

/** Whether this is a relay that needs a side: one on a transformer of the file, or one that has a side already. */
export function relayNeedsSide(campus: unknown, path: Path, item: unknown): boolean {
  if (path.length !== 3 || path[1] !== 'relays' || !isObj(item)) return false
  const transformers = isObj(campus) ? campus.transformers : undefined
  return 'side' in item || (isObj(transformers) && String(item.branch) in transformers)
}

/** What the form says below a relay's side. The file is refused with a side it does not know, or with any side on a cable. */
export function relaySideHint(campus: unknown, branch: unknown, side: unknown): string {
  if (side == null) return 'Not stated: the relay is not judged.'
  const cables = isObj(campus) ? campus.cables : undefined
  if (isObj(cables) && String(branch) in cables) return 'This relay is on a cable, which has no sides. Choose “Not stated” to remove it.'
  if (!(String(side) in RELAY_SIDE_WORDS)) return 'Choose high voltage or low voltage: the file cannot be saved with this side.'
  return 'The pickup is the current on this side.'
}

/** A `{value, source}` number. */
export const isTagged = (v: unknown): v is { value: unknown; source: unknown } =>
  isObj(v) && 'value' in v && 'source' in v

/** Set a value of the YAML document key by key, so that a comment on a line stays when its number and source change. */
export function setInDocument(doc: Document, path: Path, value: unknown): void {
  const node = doc.getIn(path, true)
  if (!isMap(node) || !isObj(value)) { doc.setIn(path, value); return }
  for (const key of node.items.map(i => String(isScalar(i.key) ? i.key.value : i.key))) {
    if (!(key in value)) doc.deleteIn([...path, key])
  }
  for (const [k, v] of Object.entries(value)) setInDocument(doc, [...path, k], v)
}

/** A typed value from the text of an input: a number when the field held one, else the text. */
export function parseEdit(text: string, previous: unknown): unknown {
  if (typeof previous === 'number') {
    const n = Number(text)
    return text.trim() !== '' && Number.isFinite(n) ? n : previous
  }
  if (typeof previous === 'boolean') return text === 'true'
  return text
}
