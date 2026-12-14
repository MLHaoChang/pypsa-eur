// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// DC 14 S4: the campus layout as deployment units (DU), the pure part of the
// create form's "Campus layout" section and the Expert editor. The constants
// come from dcLayoutParity.json, which a backend test holds equal to
// services/dc_layout.py and models/dc_layout_spec.py (GK A (54) S4 b, c).
import parity from './dcLayoutParity.json'

export type DuClass = 'compute' | 'support' | 'chillers' | 'mechanical'
export type CoreClass = Exclude<DuClass, 'compute'>

export const LAYOUT = parity.constants as {
  sizing_pf: number; tol: number; max_count: number; du_size_compute_count: number
  du_classes: DuClass[]; core_classes: CoreClass[]
}
export interface ClassRating { mva: number; lv_kv: number; z_pct: number }
export const LAYOUT_DEFAULTS = parity.defaults as {
  classes: Record<DuClass, ClassRating>
  core_classes: Partial<Record<CoreClass, ClassRating>>
  shares: { core_share: number; chiller_share: number; mech_share: number }
  feeder_km: number
}
export const LAYOUT_CASES = parity.cases as { it_mw: number; du_count: number | null }[]
/** Suggested N on an edited layout: its own compute row or IT per unit. */
export const LAYOUT_BASIS_CASES = parity.basis_cases as { it_mw: number; basis: DuBasis; du_count: number | null }[]

/** The Expert editor's data anchor, which the Guided summary's jump scrolls to. */
export const DC_LAYOUT_ANCHOR = 'dc-layout-block'

/** IT ≥ this many MW: the form points to the Campus layout section (D7, assumed). */
export const LARGE_CAMPUS_MW = 20

export const CLASS_LABEL: Record<DuClass, string> = {
  compute: 'Compute', support: 'Support', chillers: 'Chillers', mechanical: 'Mechanical',
}

/** `fit_count` in services/dc_layout.py: the smallest count ≥ 1 whose groups
 *  carry the demand, within TOL; null past MAX_COUNT (the backend refuses it). */
export function fitCount(demandMw: number, groupMw: number): number | null {
  const ratio = demandMw / groupMw
  if (!Number.isFinite(ratio) || ratio > LAYOUT.max_count + 1) return null
  let k = Math.max(1, Math.ceil(ratio))
  while (k > 1 && demandMw <= (k - 1) * groupMw + LAYOUT.tol) k -= 1
  while (demandMw > k * groupMw + LAYOUT.tol) k += 1
  return k > LAYOUT.max_count ? null : k
}

/** The per-DU compute group the suggestion sizes on, in MW (the default layout). */
export const computeGroupMw = () =>
  LAYOUT.du_size_compute_count * LAYOUT_DEFAULTS.classes.compute.mva * LAYOUT.sizing_pf

/** What a unit is sized on when N is blank: IT MW per unit if entered, else
 *  the compute group (count, default 2, × MVA), as `du_count` in services/dc_layout.py. */
export interface DuBasis { duItMw?: number; computeCount?: number; computeMva?: number }

/** The per-unit MW and its words for a basis; the default layout when none. */
function basisOf(b: DuBasis = {}): { mw: number; words: string } {
  if (b.duItMw != null) return { mw: b.duItMw, words: `${b.duItMw} MW of IT per unit` }
  const count = b.computeCount ?? LAYOUT.du_size_compute_count
  const mva = b.computeMva ?? LAYOUT_DEFAULTS.classes.compute.mva
  return { mw: count * mva * LAYOUT.sizing_pf, words: `${count} × ${mva} MVA of compute transformers per unit` }
}

/** The suggested N for the build-out IT MW, as the backend derives it; null
 *  without an IT load or when no N up to the cap fits. */
export function suggestDuCount(buildOutItMw: number, basis?: DuBasis): number | null {
  if (!(buildOutItMw > 0)) return null
  const { mw } = basisOf(basis)
  return mw > 0 ? fitCount(buildOutItMw, mw) : null
}

/** The hint under the DU field, which stays while typing (UX (49) S4 2); empty
 *  until there is an IT load to size on. */
export function suggestionHint(buildOutItMw: number, basis?: DuBasis): string {
  if (!(buildOutItMw > 0)) return ''
  const { mw, words } = basisOf(basis)
  if (!(mw > 0)) return ''
  const n = suggestDuCount(buildOutItMw, basis)
  return n === null
    ? `No suggestion: this IT load needs more than ${LAYOUT.max_count} units of ${words}.`
    : `Suggested: ${n}, from ${words}.`
}

/** The basis an editor draft sizes on: its own IT per unit or compute row. */
export function draftBasis(d: LayoutDraft): DuBasis {
  const n = (s: string | undefined) => (s == null || s.trim() === '' ? undefined : Number(s))
  const c = d.du.compute
  return d.du_it_mw.trim() !== '' ? { duItMw: Number(d.du_it_mw) } : { computeCount: n(c?.count), computeMva: n(c?.mva) }
}

/** A whole number of units from 1 to the cap, or blank (derived). */
export function duCountError(raw: string): string | null {
  if (raw.trim() === '') return null
  const n = Number(raw)
  return Number.isInteger(n) && n >= 1 && n <= LAYOUT.max_count
    ? null : `Deployment units (DU): enter a whole number from 1 to ${LAYOUT.max_count}, or leave it blank.`
}

/** The create body's `layout`: blank N is derived by the backend, never sent
 *  resolved (GK A (54) S4: derived counts stay live). */
export function createLayoutBody(duCount: string): Record<string, unknown> {
  return duCount.trim() === '' ? {} : { du_count: Number(duCount) }
}

// ── The stored layout and the Expert editor ─────────────────────────────────

export interface ClassSpec extends ClassRating { count: number | null }
/** `dc_load.spec.layout` as the backend stores it: spec fields only. */
export interface LayoutSpec {
  du_count: number | null; du_it_mw: number | null
  feeder: { length_km: number }
  classes: Partial<Record<DuClass, ClassSpec>>
  core: { classes: Partial<Record<CoreClass, ClassSpec>> }
  shares: { core_share: number; chiller_share: number; mech_share: number }
}
/** The resolved block beside the spec (`dc_load.layout`): read-only. */
export interface ResolvedRow { count: number; count_source: 'derived' | 'entered'; demand_mw: number }
export interface LayoutResolved {
  du_count: number; du_count_source: string; units: string[]
  du: Partial<Record<DuClass, ResolvedRow>>; core: Partial<Record<CoreClass, ResolvedRow>>
}

/** One row of the editor: every value as typed; a blank count is derived. */
export interface ClassDraft { count: string; mva: string; lv_kv: string; z_pct: string }
export interface LayoutDraft {
  du_count: string; du_it_mw: string; feeder_km: string
  du: Partial<Record<DuClass, ClassDraft>>; core: Partial<Record<CoreClass, ClassDraft>>
  /** In percent, as labelled. */
  core_share: string; chiller_share: string; mech_share: string
}

const txt = (v: number | null | undefined) => (v == null ? '' : String(v))
const pct = (v: number) => String(Math.round(v * 1e6) / 1e4)
const classDraft = (c: ClassSpec | ClassRating & { count?: number | null }): ClassDraft =>
  ({ count: txt(c.count), mva: txt(c.mva), lv_kv: txt(c.lv_kv), z_pct: txt(c.z_pct) })

/** The editor's draft of a stored layout, or of the default one. */
export function layoutDraft(spec: LayoutSpec | null | undefined): LayoutDraft {
  const classes = spec?.classes ?? LAYOUT_DEFAULTS.classes
  const core = spec?.core.classes ?? LAYOUT_DEFAULTS.core_classes
  const shares = spec?.shares ?? LAYOUT_DEFAULTS.shares
  return {
    du_count: txt(spec?.du_count), du_it_mw: txt(spec?.du_it_mw),
    feeder_km: txt(spec?.feeder.length_km ?? LAYOUT_DEFAULTS.feeder_km),
    // In the spec's class order (compute first), not the stored JSON's sorted keys.
    du: Object.fromEntries(LAYOUT.du_classes.filter(k => classes[k]).map(k => [k, classDraft(classes[k]!)])),
    core: Object.fromEntries(LAYOUT.core_classes.filter(k => core[k]).map(k => [k, classDraft(core[k]!)])),
    core_share: pct(shares.core_share), chiller_share: pct(shares.chiller_share), mech_share: pct(shares.mech_share),
  }
}

const num = (s: string) => (s.trim() === '' ? NaN : Number(s))
const classBody = (d: ClassDraft) => ({
  // A blank count stays absent: the backend derives it, never pinned (GLE-05 G5-1).
  ...(d.count.trim() !== '' ? { count: Number(d.count) } : {}),
  mva: Number(d.mva), lv_kv: Number(d.lv_kv), z_pct: Number(d.z_pct),
})

/** The PUT body's `layout`, built from spec fields only: never a resolved count,
 *  a demand or a source word (GK A (54) S4 a). */
export function layoutBody(d: LayoutDraft): Record<string, unknown> {
  const body: Record<string, unknown> = {
    feeder: { length_km: Number(d.feeder_km) },
    classes: Object.fromEntries(Object.entries(d.du).map(([k, c]) => [k, classBody(c as ClassDraft)])),
    core: { classes: Object.fromEntries(Object.entries(d.core).map(([k, c]) => [k, classBody(c as ClassDraft)])) },
    shares: {
      core_share: Number(d.core_share) / 100, chiller_share: Number(d.chiller_share) / 100,
      mech_share: Number(d.mech_share) / 100,
    },
  }
  if (d.du_count.trim() !== '') body.du_count = Number(d.du_count)
  if (d.du_it_mw.trim() !== '') body.du_it_mw = Number(d.du_it_mw)
  return body
}

/** Checks beside the editor, in its labels' words; the backend checks the rest
 *  (ratings against the split) and names the class and the unit. */
export function layoutErrors(d: LayoutDraft): string[] {
  const e: string[] = []
  const n = duCountError(d.du_count)
  if (n) e.push(n)
  const rows: [string, ClassDraft][] = [
    ...Object.entries(d.du).map(([k, c]) => [`${CLASS_LABEL[k as DuClass]} (per unit)`, c as ClassDraft] as [string, ClassDraft]),
    ...Object.entries(d.core).map(([k, c]) => [`${CLASS_LABEL[k as DuClass]} (core unit)`, c as ClassDraft] as [string, ClassDraft]),
  ]
  for (const [label, c] of rows) {
    const count = num(c.count)
    if (c.count.trim() !== '' && !(Number.isInteger(count) && count >= 1 && count <= LAYOUT.max_count)) {
      e.push(`${label}: the transformer count is a whole number from 1 to ${LAYOUT.max_count}, or blank to size it.`)
    }
    if (!(num(c.mva) > 0) || !(num(c.lv_kv) > 0)) e.push(`${label}: MVA and LV kV are numbers above 0.`)
    if (!(num(c.z_pct) > 0 && num(c.z_pct) <= 100)) e.push(`${label}: Impedance (%Z) is above 0 and up to 100.`)
  }
  if (!(num(d.feeder_km) > 0)) e.push('Feeder length (km): enter a number above 0.')
  const shares = [num(d.core_share), num(d.chiller_share), num(d.mech_share)]
  if (shares.some(s => !(s >= 0 && s <= 100))) e.push('Shares: each is a percentage from 0 to 100.')
  else if (shares[1] + shares[2] > 100 + LAYOUT.tol) e.push('Chillers share and Mechanical share add up to more than 100 (%). Lower one of them; support takes what is left.')
  return e
}

/** The Guided summary: "5 DU · 2 × 4 MVA compute per unit" (UX (49) S4 Q1). */
export function summaryWords(spec: LayoutSpec, resolved: LayoutResolved | null | undefined): string {
  const n = resolved?.du_count ?? spec.du_count
  const c = spec.classes.compute
  const count = resolved?.du.compute?.count ?? c?.count
  const units = n == null ? 'Deployment units' : `${n} DU`
  return c && count != null ? `${units} · ${count} × ${c.mva} MVA compute per unit` : units
}
