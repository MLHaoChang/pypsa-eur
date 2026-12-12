// The Campus file as a form (template-e2e 53). The file is one YAML mapping under
// `campus`; every number in it is `{value, source}` (gridspine/ingest/campus.py).
// These helpers walk the parsed tree so the form can show plain labels and write
// the same tree back; the YAML text itself is read and written by the caller.
import { sentenceCase } from '../plainNames'

export type Tree = unknown
export type Path = (string | number)[]

/** The sources a number may carry, as the backend's `SOURCES` allows them. */
export const SOURCES = ['measured', 'datasheet', 'assumed'] as const

/** Plain names for the keys the Campus file uses most; any other key reads as sentence case. */
const LABELS: Record<string, string> = {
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
  from_bus: 'From bus',
  to_bus: 'To bus',
  f_hz: 'Frequency (Hz)',
}

export const campusLabel = (key: string): string => LABELS[key] ?? sentenceCase(key)

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

/** A `{value, source}` number. */
export const isTagged = (v: unknown): v is { value: unknown; source: unknown } =>
  isObj(v) && 'value' in v && 'source' in v

/** The tree with `value` set at `path` (a copy; the input is untouched). */
export function setAt(tree: Tree, path: Path, value: unknown): Tree {
  if (!path.length) return value
  const [head, ...rest] = path
  if (Array.isArray(tree)) {
    const copy = [...tree]
    copy[head as number] = setAt(copy[head as number], rest, value)
    return copy
  }
  const obj = isObj(tree) ? tree : {}
  return { ...obj, [head]: setAt(obj[head as string], rest, value) }
}

/** The tree with the list item at `path[-1]` removed. */
export function removeAt(tree: Tree, path: Path): Tree {
  const parent = path.slice(0, -1)
  const at = path[path.length - 1] as number
  const list = parent.reduce<unknown>((t, k) => (t as Record<string | number, unknown>)?.[k], tree)
  return setAt(tree, parent, Array.isArray(list) ? list.filter((_, i) => i !== at) : list)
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
