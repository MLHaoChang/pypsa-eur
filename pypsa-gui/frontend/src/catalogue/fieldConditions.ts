/**
 * Why a field is out of the panel, per asset class and the asset's own values, in one
 * place instead of per-card `hidden=` props (spec expert-catalogue §3.3 "groups").
 *
 * - Fields the card draws itself (a line's or transformer's ends, in its topology
 *   block) are left out of the parameter list silently: they are on the card.
 * - Every other field out of view has a one-line reason the panel shows in its
 *   place (UX DGS-EXTRAS-1: "Shown when AC control is Slack"), never a silent
 *   disappearance: `reveal_when` rules, curtailment cost on a thermal unit, and the
 *   heat and steam level rows of a bus or device that carries neither.
 */
import type { AssetFieldSpec } from '../api/assetSchema'
import { isRevealed } from '../utils/assetForm'
import { hiddenLevelFields } from '../utils/busCarriers'
import { isRenewableCarrier } from '../utils/carriers'
import type { CatalogueEntry } from './api'

/** Fields a class's card or form draws itself (a topology block, a picker), not in the parameter list. */
export const DRAWN_BY_CARD: Readonly<Record<string, ReadonlySet<string>>> = {
  Line: new Set(['bus0', 'bus1', 'carrier']),
  Transformer: new Set(['bus0', 'bus1']),
  // The constraint form draws the carrier (an explicit "pick a carrier") and the period (the model's periods).
  GlobalConstraint: new Set(['carrier', 'investment_period']),
}

/** The heat and steam level fields per class (grid-to-process issue 15). */
const LEVEL_FIELDS: Readonly<Record<string, { heat: string; steam: string }>> = {
  Bus: { heat: 'temperature_c', steam: 'pressure_bar' },
  Link: { heat: 'max_supply_temp_c', steam: 'max_pressure_bar' },
}

const PORTS = ['bus0', 'bus1', 'bus2', 'bus3', 'bus4']

export interface ConditionInput {
  component: string
  specs: readonly AssetFieldSpec[]
  fs: Record<string, string | undefined>
  current: Record<string, unknown>
  /** The network's buses (name → energy type), for the carriers a device connects. */
  busCarrier: (name: string) => string
  /** The plain name of a field on this asset, by model name. */
  nameOf: (key: string) => string
  /** The catalogue entry of a field on this asset, by model name (for option names). */
  entryOf: (key: string) => CatalogueEntry | undefined
}

/** Lower-case the first letter mid-sentence, leaving an acronym ("AC control") as it is. */
const lower = (s: string) => /^[A-Z][a-z]/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s

/** "is on", "is off", "is MWh or t" — the rule's value in words. */
function ruleValue(want: unknown, entry: CatalogueEntry | undefined): string {
  if (typeof want === 'boolean') return want ? 'is on' : 'is off'
  const plain = (v: unknown) => {
    const i = entry?.options.indexOf(String(v)) ?? -1
    return (i >= 0 && entry?.options_plain[i]) || String(v)
  }
  const values = Array.isArray(want) ? want : [want]
  return `is ${values.map(plain).join(' or ')}`
}

/** "Shown when Sizing by the optimiser is on" for a `reveal_when` rule. */
export function revealReason(rule: Record<string, unknown>, nameOf: (k: string) => string,
  entryOf: (k: string) => CatalogueEntry | undefined): string {
  const parts = Object.entries(rule).map(([k, want]) => `${lower(nameOf(k))} ${ruleValue(want, entryOf(k))}`)
  return `Shown when ${parts.join(' and ')}`
}

/**
 * The fields out of view and why: key → reason, or key → null for a field the card
 * draws itself. A field that holds a value is never put out of view by a level rule.
 */
export function outOfView(input: ConditionInput): Map<string, string | null> {
  const { component, specs, fs, current, busCarrier, nameOf, entryOf } = input
  const out = new Map<string, string | null>()
  for (const k of DRAWN_BY_CARD[component] ?? []) out.set(k, null)
  for (const spec of specs) {
    if (out.has(spec.key) || !spec.reveal_when || isRevealed(spec, fs as Record<string, string>)) continue
    out.set(spec.key, revealReason(spec.reveal_when, nameOf, entryOf))
  }
  if (component === 'Generator' && specs.some(s => s.key === 'curtailment_cost')
    && !isRenewableCarrier(fs.carrier || (current.carrier as string | undefined) || '')) {
    out.set('curtailment_cost', 'Shown when the energy type is wind, solar or another renewable')
  }
  if (component === 'Link') {
    for (const k of [2, 3, 4]) {
      const bus = fs[`bus${k}`] ?? (current[`bus${k}`] as string | undefined) ?? ''
      const stored = current[`efficiency${k}`]
      // A stored value (not the unused-port default of 1, nor empty/NaN) never disappears silently.
      const holds = stored !== undefined && stored !== null && stored !== '' && Number.isFinite(Number(stored)) && Number(stored) !== 1
      if (!bus.trim() && !holds) out.set(`efficiency${k}`, `Shown when ${lower(nameOf(`bus${k}`))} is set`)
    }
  }
  const levels = LEVEL_FIELDS[component]
  if (levels) {
    const carriers = component === 'Bus' ? [fs.carrier ?? ''] : PORTS.map(p => busCarrier(fs[p] ?? ''))
    const where = component === 'Bus' ? 'this bus carries' : 'one of its buses carries'
    for (const k of hiddenLevelFields(carriers, fs, levels.heat, levels.steam)) {
      out.set(k, `Shown when ${where} ${k === levels.heat ? 'heat' : 'steam'}`)
    }
  }
  return out
}
