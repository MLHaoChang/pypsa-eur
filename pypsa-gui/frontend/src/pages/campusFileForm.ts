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
  build_year: 'Build year (0: from the first period)',
  lifetime: 'Lifetime (years)',
}

/** One row of a list in words ("Bus 1"): the singular of the list's key, else "Item 1". */
const SINGULAR: Record<string, string> = {
  buses: 'Bus', cables: 'Cable', lines: 'Line', transformers: 'Transformer', units: 'Unit', loads: 'Load',
  compensation: 'Compensation device', series_capacitors: 'Series capacitor', params: 'Parameter',
}
export const itemLabel = (listKey: string, index: number): string => `${SINGULAR[listKey] ?? 'Item'} ${index + 1}`

export const campusLabel = (key: string): string => LABELS[key] ?? sentenceCase(key)

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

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
