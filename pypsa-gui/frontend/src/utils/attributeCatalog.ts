import type { CatalogAttribute } from '../api/types'
import { BESS_ROLES, bessRoleLabel } from '../plainNames'
import type { AssetSchema } from '../api/assetSchema'
import { storedHeader } from './assetForm'

// ── Attribute catalog helpers ────────────────────────────────────────────────
// Pure: no React, no DOM (spec D2). Answers four questions about a grid cell —
// may it be edited (D13/D14), which editor does it open (D4), what does its
// column header read (D15), and what does that header's tooltip say.
//
// D22's six reveal rules live at the foot of this file, added by Scope B.
//

export type CatalogMap = Map<string, CatalogAttribute>

export function toCatalogMap(attributes: CatalogAttribute[]): CatalogMap {
  return new Map(attributes.map(a => [a.name, a]))
}

/** attribute name → the asset names that actually have a series for it. */
export type SeriesIndex = Map<string, Set<string>>

/**
 * Narrow `GET /network/timeseries` to one component and key it by attribute.
 * `componentAttr` is PyPSA's frame name ('generators', 'buses', …), which is
 * what that endpoint reports — not the class name.
 */
export function buildSeriesIndex(
  entries: { component: string; attribute: string; columns: string[] }[],
  componentAttr: string,
): SeriesIndex {
  const idx: SeriesIndex = new Map()
  for (const e of entries) {
    if (e.component !== componentAttr) continue
    const existing = idx.get(e.attribute)
    if (existing) for (const c of e.columns) existing.add(c)
    else idx.set(e.attribute, new Set(e.columns))
  }
  return idx
}

/**
 * Editability that differs from the catalog's `status` (spec D13, ruling 17).
 * Each entry carries its reason. Keyed `<ComponentClass>.<column>`.
 */
export const EDITABILITY_OVERRIDES: Record<string, 'editable' | 'readonly'> = {
  // Editable against status='Output': it selects the AC-PF slack, the app has
  // always exposed it (CreationForm.tsx:74, PropertiesPanel.tsx:1636), and
  // D22's rule 6 requires it settable.
  'Bus.control': 'editable',
  // Read-only against status='Input': PATCH /_bulk writes df.loc directly and
  // its own header comment names flipping `committable` as unsupported through
  // that path. The right panel's per-row PUT stays the way to change it.
  // The reason is class-agnostic, so every class carrying the flag is listed.
  'Generator.committable': 'readonly',
  'Link.committable': 'readonly',
}

/**
 * Columns whose valid values are a closed set the app already enumerates
 * elsewhere (D4 editor row 1). An entry may be added only when that is true —
 * the set here must match CreationForm.tsx:74 and PropertiesPanel.tsx:346-360.
 */
export const CLOSED_SETS: Record<string, string[]> = {
  'Bus.control': ['PQ', 'PV', 'Slack'],
  'Generator.control': ['PQ', 'PV', 'Slack'],
  // Same AC-PF control vocabulary as the two above — PyPSA declares the
  // attribute on StorageUnit too (Input, string). Without this entry the grid
  // fell through to free text and a paste could write any string.
  'StorageUnit.control': ['PQ', 'PV', 'Slack'],
  // A battery's role (DC chain 04): the same set as the properties card's select (`EhStorageInputs`).
  'StorageUnit.eh_bess_role': [...BESS_ROLES],
}

/** Words for a closed set's values, where its ids are not words themselves. */
const CLOSED_SET_LABELS: Record<string, (v: string) => string> = {
  'StorageUnit.eh_bess_role': bessRoleLabel,
}

/** A closed-set cell's value in words (the id itself when the set has no words). */
export function closedSetLabel(componentClass: string, column: string, value: string): string {
  return CLOSED_SET_LABELS[`${componentClass}.${column}`]?.(value) ?? value
}

/** PyPSA's terminal columns: bus, bus0, bus1, bus2 … (recon §6). */
const BUS_COLUMN = /^bus\d*$/

export function isBooleanDtype(dtype: string): boolean {
  return dtype === 'bool'
}

export function isNumericDtype(dtype: string): boolean {
  return /^(float|int|uint)/.test(dtype)
}

export type EditabilityReason = 'name' | 'unknown' | 'series' | 'override' | 'output'
export type Editability =
  | { editable: true }
  | { editable: false; reason: EditabilityReason }

/**
 * Why a cell is greyed out, as tooltip text. Empty for an editable cell, so
 * the attribute can be spread straight onto the <td> without a wrapper.
 *
 * A read-only cell used to look identical whatever the cause, which is how
 * `sub_network` (PyPSA computes it — correctly read-only) and `country` (a
 * plain bug) arrived as one complaint.
 */
export function readOnlyReason(ed: Editability): string {
  if (ed.editable) return ''
  switch (ed.reason) {
    case 'name':
      return 'The name identifies the row. Rename it from the properties panel.'
    case 'output':
      return 'PyPSA computes this value — it is a result, not an input.'
    case 'series':
      return 'A time series drives this attribute, so the static value is unused.'
    case 'override':
      return 'Not editable from the grid. Use the properties panel.'
    case 'unknown':
      return 'Still loading this component’s attributes…'
  }
}

/**
 * May this cell be edited?
 *
 * Order is fixed and each step answers a different question:
 *   1. `name` — the backend refuses a bulk rename outright.
 *   2. no catalog entry — a custom column PyPSA does not define. With no dtype
 *      there is nothing to validate against, so read-only is the honest
 *      default rather than a guess.
 *   3. series-shadowed — D14 says "never editable", so it outranks an
 *      `editable` override. No override attribute is varying today, so this
 *      ordering is currently unobservable; it is fixed so it stays true.
 *   4. the override list (D13).
 *   5. the catalog default: Output is read-only.
 */
export function resolveEditability(args: {
  componentClass: string
  column: string
  rowName: string
  catalog: CatalogMap
  series: SeriesIndex
}): Editability {
  const { componentClass, column, rowName, catalog, series } = args

  if (column === 'name') return { editable: false, reason: 'name' }

  const attr = catalog.get(column)
  if (!attr) {
    // A column PyPSA does not declare — `country`, `location`, `tags` and the
    // rest of what PyPSA-Eur puts on the frame. The grid takes its columns
    // from the DATA and its editability from the SCHEMA, so every one of them
    // used to be read-only with no way to say why.
    //
    // Editable is the right default: PyPSA declares everything it *computes*,
    // so an undeclared column is by definition user data, and the backend
    // already accepts the write (PATCH /_bulk validates `col in df.columns`).
    //
    // Except while the catalog is still in flight — an empty map would
    // otherwise make the entire grid briefly editable, which is the one
    // direction that loses data.
    return catalog.size === 0
      ? { editable: false, reason: 'unknown' }
      : { editable: true }
  }

  // Only a `varying` attribute can be shadowed — the catalog's claim wins over
  // a stale entry in the series listing.
  if (attr.varying && series.get(column)?.has(rowName)) {
    return { editable: false, reason: 'series' }
  }

  const override = EDITABILITY_OVERRIDES[`${componentClass}.${column}`]
  if (override === 'readonly') return { editable: false, reason: 'override' }
  if (override === 'editable') return { editable: true }

  if (attr.status.startsWith('Output')) return { editable: false, reason: 'output' }
  return { editable: true }
}

export type EditorKind =
  | 'color' | 'closedSet' | 'bus' | 'carrier' | 'boolean' | 'numeric' | 'text'

/** D4's editor-resolution table, evaluated top to bottom. */
export function resolveEditor(
  componentClass: string, column: string, catalog: CatalogMap,
): EditorKind {
  const key = `${componentClass}.${column}`
  if (key === 'Carrier.color') return 'color'          // row 1a
  if (CLOSED_SETS[key]) return 'closedSet'             // row 1b
  if (BUS_COLUMN.test(column)) return 'bus'            // row 2
  if (column === 'carrier') return 'carrier'           // row 3

  const attr = catalog.get(column)
  if (!attr) return 'text'
  if (isBooleanDtype(attr.dtype)) return 'boolean'     // row 4
  if (isNumericDtype(attr.dtype)) return 'numeric'     // row 5
  return 'text'                                        // row 6
}

/**
 * Column header text (D15, S1d). First the class's asset schema: the
 * descriptor's label with its stored unit (`storedHeader`), the same words
 * the Expert card uses. Then a curated COL_LABELS short name, then the bare
 * column name; either takes the catalog's unit, so Lines read `r (Ohm)` and
 * Buses `V nom (kV)`. No unit is written by hand here.
 *
 * `colLabels` is passed in rather than imported: this module must not depend
 * on layout/BottomPanel.tsx (D2).
 */
export function columnHeaderLabel(
  column: string, catalog: CatalogMap, colLabels: Record<string, string>, schema?: AssetSchema,
): string {
  const described = storedHeader(schema, column)
  if (described) return described
  const name = colLabels[column] ?? column
  const unit = catalog.get(column)?.unit
  return unit ? `${name} (${unit})` : name
}

/**
 * Header tooltip (D15). Lines' r/x/b additionally state the convention split:
 * the grid is the raw-attribute surface and shows PyPSA's absolute values,
 * while the properties panel curates them per km (ruling 19). Without this the
 * same attribute reads as two different numbers in two places with no
 * explanation.
 */
const PER_KM_LINE_COLUMNS = new Set(['r', 'x', 'b'])

export function columnHeaderTooltip(
  componentClass: string, column: string, catalog: CatalogMap,
): string | null {
  const attr = catalog.get(column)
  const description = attr?.description ?? null
  if (componentClass === 'Line' && PER_KM_LINE_COLUMNS.has(column)) {
    const note = 'The properties panel shows this attribute per km; the grid '
      + 'shows the absolute value PyPSA stores.'
    return description ? `${description} — ${note}` : note
  }
  return description
}

// ── D22's reveal rules ───────────────────────────────────────────────────────
// Reveal makes a field visible: it asserts nothing about the network, cannot
// over-report, and is therefore never mode-gated. Require marks a field as
// blocking, and carries exactly one meaning throughout — its absence produces
// a backend _err, and _errs are what block a solve. A rule mirroring a _warn
// is not a require rule, and none below is one.

export type SolveMode = 'lopf' | 'pf' | string

export interface RevealContext {
  mode: SolveMode
  extendable: boolean
  committable: boolean
  /** True when NO bus in the network has control === 'Slack'. */
  noSlackBus: boolean
}

/** p_nom_min / e_nom_max / s_nom_min … — the extendable bound family. */
const NOM_BOUND = /^(p|e|s)_nom_(min|max)$/
/** p_nom / e_nom / s_nom — the capacity itself. */
const NOM = /^(p|e|s)_nom$/

/** Rule 5's unit-commitment fields (already shipped at PropertiesPanel.tsx:411-419). */
const UNIT_COMMITMENT = new Set([
  'start_up_cost', 'shut_down_cost', 'min_up_time', 'min_down_time',
  'ramp_limit_up', 'ramp_limit_down', 'p_min_pu',
])

/** Rule 2's disjunction. Marked on BOTH members, reported only when both fail. */
const COST_PAIR = new Set(['capital_cost', 'overnight_cost'])

export function isRevealed(column: string, ctx: RevealContext): boolean {
  // Rule 1: extendable reveals the bounds. Deliberately unconditional — it is
  // existing shipped behaviour, it makes no claim, and gating it would hide
  // fields the user is editing.
  if (NOM_BOUND.test(column)) return ctx.extendable
  // Rule 5: committable reveals the unit-commitment fields, likewise ungated.
  if (UNIT_COMMITMENT.has(column)) return ctx.committable
  return true
}

export function isRequired(column: string, ctx: RevealContext): boolean {
  const lopf = ctx.mode === 'lopf'

  // Rule 4: a non-extendable asset needs a capacity to dispatch.
  if (NOM.test(column)) return lopf && !ctx.extendable

  // Rule 3: an extendable asset needs finite bounds with min < max.
  if (NOM_BOUND.test(column)) return lopf && ctx.extendable

  // Rule 2: the cost disjunction. Both members carry the marker; the message
  // states the OR so it cannot read as "capital_cost only".
  if (COST_PAIR.has(column)) return lopf && ctx.extendable

  // Rule 6: control, network-wide, pf only. NOT on the lopf → AC-PF chain:
  // that path runs _check_stage2_ac_pf, which emits a _warn satisfied by a
  // Slack generator OR a Slack bus OR an ac_pf_slack_bus override. A warning
  // never blocks a launch, so `required` would be a lie there.
  if (column === 'control') return ctx.mode === 'pf' && ctx.noSlackBus

  return false
}

/**
 * The message for rule 2's disjunction, or null when the rule does not apply.
 * Stated once so no card can render half of it.
 */
export function requiredPairMessage(ctx: RevealContext): string | null {
  if (ctx.mode !== 'lopf' || !ctx.extendable) return null
  return 'An extendable asset needs an overnight cost or a capital cost above zero.'
}
