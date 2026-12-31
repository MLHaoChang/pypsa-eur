import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { AssetFieldSpec, AssetSchema, ProvenanceEntry } from '../../api/assetSchema'
import { provenanceTitle, staleNote } from '../../components/ProvenanceChip'
import { AssumedChip, AssumedOnlyKey, DEFAULT_VALUE_KEY } from '../../components/AssumedChip'
import { fuelSlopeHint } from './fuelSlopeHint'
import { AssumedRangeNote, rangeName } from './AssumedRangeNote'
import type { Bus, Carrier } from '../../api/types'
import { ReferenceApplyDrawer } from '../../pages/results/investment/ReferenceApplyDrawer'
import { SuggestionChips, useParameterSuggestions } from '../../components/memory/ParameterMemory'
import { derivedStored, displayValue, isRevealed, tidy, unitLabel, visibleUnit } from '../../utils/assetForm'
import type { SeriesField } from '../../components/series/useSeriesFields'
import type { Catalogue, CatalogueDepth, CatalogueEntry } from '../../catalogue/api'
import { CatalogueField, chipOf, isAssumed, type Stamps } from '../../catalogue/CatalogueField'
import { outOfView } from '../../catalogue/fieldConditions'
import { canOpenParameter, openParameter } from '../../catalogue/openParameter'
import { DEPTH_NAMES, DEPTHS, isBlankValue, lensNeeds, needsHeadline, planGroups } from '../../catalogue/panelPlan'
import { usePanelView } from '../../catalogue/panelStore'
import { ownerWord } from '../../catalogue/fieldWords'
import { useUIStore } from '../../store/uiStore'
import { TONNE_COST_NOTE } from '../../hooks/useAssetSchema'
import { useCatalogue } from '../../catalogue/useCatalogue'
import {
  InfoTip, LifetimeInherit, SectionHdr,
  type ExpandedItem, type FS, type SetFS,
} from './cardKit'

/** Every field of the schema, in order. */
export function schemaFields(schema: AssetSchema | undefined): AssetFieldSpec[] {
  return schema ? schema.groups.flatMap(g => g.fields) : []
}

/** A field's display unit, as the drawer shows it (follows the asset's bus), else `fallback`. */
export function fieldUnit(schema: AssetSchema | undefined, key: string, fallback: string): string {
  return schemaFields(schema).find(f => f.key === key)?.unit_display || fallback
}

/** A described field's tooltip (S1d-3: the panels' own rows read it here, not from propertyDocs). */
export function fieldHelp(schema: AssetSchema | undefined, key: string): string | undefined {
  return schemaFields(schema).find(f => f.key === key)?.help
}

// `unitLabel` moved to utils/assetForm.ts (the raw-table headers use it too).
export { unitLabel }

function fmt(v: number): string {
  const abs = Math.abs(v)
  const digits = abs >= 1000 ? 0 : abs >= 1 ? 2 : 4
  return v.toLocaleString(undefined, { maximumFractionDigits: digits })
}


/** The column that marks a rating the importer assumed, because the file states no limit. */
const RATING_SOURCE: Record<string, string> = { s_nom: 's_nom_source', p_nom: 'p_nom_source' }

const isAssumedRating = (f: AssetFieldSpec, asset: Record<string, unknown>) => asset[RATING_SOURCE[f.key]] === 'assumed'

/** The mark under a rating's input, while it holds the assumed number: one the user types is their own. */
function AssumedRating({ spec, current, typed }: { spec: AssetFieldSpec; current: Record<string, unknown>; typed: string }) {
  if (!isAssumedRating(spec, current) || !typed.trim() || Number(typed) !== displayValue(spec, current[spec.key])) return null
  return (
    <div className="col-span-2 -mt-0.5 text-[9px]">
      <AssumedChip source="the imported file states no limit" testId={`asset-rating-assumed-${spec.key}`} />
    </div>
  )
}

/**
 * The collapsed card's read-out: every established value, in display units,
 * except identity. A stamped field's row carries its provenance chip (U3);
 * an unstamped one has no `badge` key at all, so the items are as before.
 */
/** The fields the read-out leaves out: those the edit form keeps out of view for a reason. */
function readoutHidden(schema: AssetSchema | undefined, asset: Record<string, unknown>, fs: FS): ReadonlySet<string> {
  if (!schema) return new Set()
  const specs = schemaFields(schema)
  const away = outOfView({
    component: schema.component, specs, fs, current: asset, busCarrier: () => '',
    nameOf: k => specs.find(f => f.key === k)?.label ?? k, entryOf: () => undefined,
  })
  return new Set([...away].filter(([, why]) => why !== null).map(([k]) => k))
}

export function assetReadoutItems(schema: AssetSchema | undefined, asset: Record<string, unknown>,
  hidden?: ReadonlySet<string>, stamps?: Stamps,
  series?: Record<string, SeriesField>): ExpandedItem[] {
  const fs: FS = Object.fromEntries(Object.entries(asset).map(([k, v]) => [k, String(v)]))
  // By default, what the edit form keeps out of view for a reason (curtailment cost on a thermal unit, …).
  hidden ??= readoutHidden(schema, asset, fs)
  const out: ExpandedItem[] = []
  const push = (f: AssetFieldSpec, item: ExpandedItem) => {
    // A default-pack value reads Assumed here too, as on the edit form (mode parity).
    const stamp = stamps?.[f.key]
    const badge = stamp && isAssumed(stamp)
      ? <span title={provenanceTitle(stamp)} data-testid={`asset-prov-${f.key}`} data-status="default"><AssumedChip bare /></span>
      : isAssumedRating(f, asset) ? <AssumedChip bare testId={`asset-rating-assumed-${f.key}`} /> : chipOf(stamps, f.key)
    const note = isAssumedRating(f, asset) ? 'The imported file states no limit.' : staleNote(stamps?.[f.key], 'readout')
    const withField = { ...item, field: f.key }
    out.push(badge ? { ...withField, badge, ...(note ? { note } : {}) } : withField)
  }
  for (const spec of schemaFields(schema)) {
    // The catalogue's plain name, as the edit form shows it (mode parity, spec §4.1).
    const f = { ...spec, label: (schema && ownerWord(spec.key, schema.component)) || spec.label }
    if (f.group === 'identity' || hidden.has(f.key) || !isRevealed(f, fs)) continue
    const v = f.derived ? derivedStored(f.key, asset) : asset[f.key]
    if (series?.[f.key]?.set) {
      // A series wins over the scalar in the model; show that, not the constant.
      push(f, { label: f.label, value: `Time series, ${series[f.key].set}`, tip: f.help })
      continue
    }
    if (f.kind === 'bool') {
      if (v === true) push(f, { label: f.label, value: true, tip: f.help })
      continue
    }
    if (f.kind === 'number' || f.kind === 'int') {
      const d = displayValue(f, v)
      if (d === null || (d === 0 && !f.key_param)) continue
      // A year is a label, not a quantity: no thousands separator, and the
      // unit word only restates the label ("Build year 2027 year").
      const isYear = f.unit_display === 'year' || f.unit_storage === 'year'
      push(f, {
        label: f.label,
        value: isYear ? String(d) : f.kind === 'int' ? d : fmt(d),
        unit: f.unit_display && !isYear ? ` ${unitLabel(f.unit_display)}` : undefined,
        tip: f.help,
      })
      continue
    }
    const shown = f.key === 'outage_range' ? rangeName(String(v)) : String(v)
    if (v !== null && v !== undefined && v !== '') push(f, { label: f.label, value: shown, tip: f.help })
  }
  return out
}

/** Each start method's name and default start current, × rated (equal to `gridspine.static.motor_start`). */
const START_DEFAULTS: Record<string, [string, number]> = {
  dol: ['Direct on line', 6], soft: ['Soft starter', 3], vfd: ['Variable-speed drive', 1],
}

/** What an empty Start current multiple stands for, as text (grid-to-process issue 18, UX: never a placeholder only). */
function StartMultipleDefault({ fs }: { fs: FS }) {
  if ((fs.i_start_pu ?? '').trim() !== '') return null
  const chosen = START_DEFAULTS[fs.start_method ?? '']
  return (
    <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid="asset-start-multiple-default">
      {chosen ? `Default for ${chosen[0]}: ${chosen[1]} × rated`
        : `Default by start method: ${Object.values(START_DEFAULTS).map(([n, k]) => `${n} ${k}`).join(', ')} × rated`}
    </div>
  )
}

/** A heat or steam device's reach (grid-to-process issue 15): empty reads "No limit" as text, not a placeholder only. */
const LIMIT_KEYS: ReadonlySet<string> = new Set(['max_supply_temp_c', 'max_pressure_bar'])

const PART_COLUMNS: Array<{ suffix: string; head: string }> = [
  { suffix: '_overnight', head: 'Overnight' },
  { suffix: '_lifetime', head: 'Life (y)' },
  { suffix: '_fom_share', head: 'FOM (%/yr)' },
]

/**
 * A composite asset's investment parts as one row each (the spec's battery
 * card: "part[power]: 213.9 €/kW, 10 y, FOM 0.34 %/yr"), so the narrow card
 * never truncates "Power part: overnight cost". Each input keeps the field's
 * full label as its accessible name.
 */
function PartsTable({ parts, fs, set, stamps }: { parts: AssetFieldSpec[]; fs: FS; set: SetFS; stamps?: Stamps }) {
  const names = [...new Set(parts.map(f => f.part as string))]
  return (
    <div className="col-span-2" data-testid="asset-parts">
      <table className="w-full text-[10px]">
        <thead>
          <tr className="text-muted text-[9px]">
            <th className="text-left font-normal">Part</th>
            {PART_COLUMNS.map(c => <th key={c.suffix} className="text-left font-normal">{c.head}</th>)}
          </tr>
        </thead>
        <tbody>
          {names.map(name => {
            const row = parts.filter(f => f.part === name)
            const money = row.find(f => f.key.endsWith('_overnight'))
            return (
              <tr key={name}>
                <td className="pr-1 whitespace-nowrap">
                  <InfoTip text={money?.help}>
                    {name[0].toUpperCase() + name.slice(1)}{money ? ` (${unitLabel(money.unit_display)})` : ''}
                  </InfoTip>
                </td>
                {PART_COLUMNS.map(c => {
                  const f = row.find(x => x.key.endsWith(c.suffix))
                  return (
                    <td key={c.suffix} className="pr-1">
                      {f && (
                        <input type="number" step="any" value={fs[f.key] ?? ''} data-part-field={f.key}
                          aria-label={`${f.label}${visibleUnit(f.unit_display) ? ` (${visibleUnit(f.unit_display)})` : ''}`}
                          title={f.help}
                          onChange={e => set(p => ({ ...p, [f.key]: e.target.value }))}
                          className="bg-bg border border-border rounded px-1 py-0.5 text-[10px] font-mono focus:outline-none focus:border-accent w-full" />
                      )}
                      {f && chipOf(stamps, f.key)}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// The cost fields whose stamp carries a money year, shown beside the unit:
// on its own line under the field ("In 2025 €"). A value is in the money year it was priced in.
const MONEY_FIELDS: ReadonlySet<string> = new Set(['overnight_cost', 'fom_cost'])

function moneyYear(key: string, stamps: Stamps): string | null {
  const entry = MONEY_FIELDS.has(key) ? stamps?.[key] : undefined
  return entry?.currency_year == null ? null : `${entry.currency_year} ${unitLabel(entry.currency ?? 'EUR')}`
}

/** The open form takes in what an applied reference wrote (stored → display), so a later
 *  Save writes the applied values back unchanged instead of the form's stale ones. */
export function appliedFields(schema: AssetSchema, written: Record<string, number>): FS {
  const out: FS = {}
  for (const f of schemaFields(schema)) {
    if (f.key in written && !f.derived) out[f.key] = tidy(written[f.key] * f.scale)
  }
  return out
}

/** The asset-side entry to the Library's cost references: a link beside the investment
 *  cost that opens the compare-and-apply drawer for this asset, and returns to the form. */
function CompareReferences({ componentClass, name, money, onApplied }: {
  componentClass: 'Generator' | 'Link'; name: string; money: string | null
  onApplied: (written: Record<string, number>) => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className="col-span-2 -mt-0.5 flex gap-2 text-[9px]">
      {money && <span className="text-muted" data-testid="asset-money-overnight_cost">In {money}</span>}
      <button type="button" className="text-[9px] text-accent underline" data-testid="asset-compare-references"
        onClick={() => setOpen(true)}>Compare with references</button>
      {open && <ReferenceApplyDrawer open onClose={() => setOpen(false)} componentClass={componentClass} name={name}
        onApplied={onApplied} />}
    </div>
  )
}

/**
 * The edit form's fields. `current` feeds the derived rows; `onCheck` hooks a
 * boolean's side effect (Extendable seeds the minimum); `after` places a card's
 * own control after a field (e.g. the per-period bounds link after the maximum).
 */
/** Scroll a field's control into view, focus it and flash it (`.field-flash`, index.css). */
export function focusFieldControl(key: string): boolean {
  const wrap = Array.from(document.querySelectorAll<HTMLElement>('[data-field]')).find(w => w.dataset.field === key)
  // A composite asset has no single Overnight cost: its parts table holds one per part, so the first lands.
  const el = wrap?.querySelector<HTMLElement>('input:not([type=hidden]), select, textarea')
    ?? (key === 'overnight_cost' || key === 'capital_cost'
      ? document.querySelector<HTMLElement>('[data-part-field$="_overnight"]') : null)
  if (!el) return false
  // A field under a closed "More settings" cannot take focus.
  for (let d = el.closest('details'); d; d = d.parentElement?.closest('details') ?? null) d.open = true
  el.scrollIntoView({ block: 'center', behavior: 'smooth' })
  el.focus({ preventScroll: true })
  el.classList.remove('field-flash')
  void el.offsetWidth
  el.classList.add('field-flash')
  window.setTimeout(() => el.classList.remove('field-flash'), 2400)
  return true
}

/** The asset schema's old group ids → the catalogue's plain groups (a field with no entry yet). */
const LEGACY_GROUP: Record<string, string> = {
  identity: 'general', size: 'size_limits', investment: 'investment', fom: 'investment',
  variable: 'running_cost', performance: 'operation', replacement: 'replacement', provenance: 'source',
}

/** A stand-in entry for planning a field the catalogue does not list (shown at Basic, never as a catalogue field). */
function standIn(component: string, f: AssetFieldSpec, i: number): CatalogueEntry {
  return {
    id: `${component}.${f.key}`, model_name: f.key, scope: component, plain_name: f.label, short_help: f.help,
    group: LEGACY_GROUP[f.group] ?? 'general', order: 10_000 + i, depth: 'basic', unit_display: f.unit_display,
    scale: f.scale, kind: f.kind, options: f.options, options_plain: [], functions: {}, aliases: [], related: [],
    former_ids: [], guide: null, required: f.required,
  }
}

type FieldProps = {
  schema: AssetSchema
  fs: FS
  set: SetFS
  current: Record<string, unknown>
  carriers: Carrier[]
  buses: Bus[]
  onCheck?: Record<string, (checked: boolean, prev: FS) => FS>
  after?: Record<string, ReactNode>
  /**
   * U3: the asset's per-field provenance (`useAssetProvenance`). Optional: a
   * card that passes none renders exactly as before; a field with no stamp
   * shows no chip (unknown is not "default").
   */
  provenance?: Record<string, ProvenanceEntry>
  /**
   * Fields a series editor also writes (`useSeriesFields`): with a series set
   * the field is read-only here and points to its editor; without one it is
   * the constant that editor starts from (UX review, checklist §6.2).
   */
  series?: Record<string, SeriesField>
  /** Texts to offer while typing in a text field, by field. */
  suggest?: Record<string, readonly string[]>
  /** A fix link's field: scrolled to, focused and highlighted once the form is shown. */
  focusField?: string | null
  /**
   * Slice 03b: show saved values ("Used before" chips) under the asset's fields, in
   * Expert only (`memoryShown`). The class is the schema's, the asset `current.name`.
   */
  suggestions?: boolean
}

/**
 * An asset's editable fields (spec expert-catalogue §4.2). With the catalogue loaded: its
 * plain groups in fixed order, the depth selector, the function lens and its "needs" line,
 * the in-panel filter, folds and group summaries, every field through `CatalogueField`.
 * Fields out of view say why on one line (`fieldConditions.ts`). Until the catalogue
 * arrives the schema's own groups show, every field open.
 */
export function AssetFieldsEdit(props: FieldProps) {
  const { schema, fs, set, current, carriers, buses, onCheck, after, provenance, series, suggest, focusField, suggestions } = props
  useEffect(() => { if (focusField) focusFieldControl(focusField) }, [focusField])
  const catalogue = useCatalogue()
  const specs = schemaFields(schema)
  // The typed parts of a composite asset render together, as one table where
  // the first of them would have been (the Investment group).
  const parts = specs.filter(f => f.part && !f.derived)
  const firstPart = parts[0]?.key
  // Generators and Links can take a shipped cost reference (wind, PV, electrolysers).
  const referenceClass = schema.component === 'Generator' || schema.component === 'Link' ? schema.component : null
  const assetName = typeof current.name === 'string' ? current.name : null
  const memory = useParameterSuggestions(suggestions ? schema.component : null, assetName, current)
  const byKey = useMemo(() => new Map((catalogue?.entries ?? [])
    .filter(e => e.scope === schema.component).map(e => [e.model_name, e])), [catalogue, schema.component])
  const types = catalogue?.asset_types.filter(t => t.components.includes(schema.component)) ?? []
  const typeName = types.length === 1 ? types[0].plain_name : undefined
  const away = outOfView({
    component: schema.component, specs, fs, current,
    busCarrier: n => buses.find(b => b.name === n)?.carrier ?? '',
    nameOf: k => byKey.get(k)?.plain_name ?? specs.find(f => f.key === k)?.label ?? k,
    entryOf: k => byKey.get(k),
  })
  const listed = (f: AssetFieldSpec) => !f.part || f.derived || f.key === firstPart
  const chipsFor = (f: AssetFieldSpec) => {
    const chips = memory.data?.fields[f.key]
    if (!chips?.length || !assetName || f.derived || series?.[f.key]?.set) return null
    return (
      <SuggestionChips chips={chips} spec={f} target={{ component_class: schema.component, name: assetName }}
        onApplied={written => set(prev => ({ ...prev, ...appliedFields(schema, written) }))} />
    )
  }
  const unitNotes = [...new Set(specs.map(f => f.unit_note).filter((t): t is string => !!t))]

  /** One field and what goes with it (references, money year, hints), as the card had them. */
  const field = (f: AssetFieldSpec, depth?: CatalogueDepth) => (
    <div key={f.key} className="contents" data-field={f.key}>
      {f.key === firstPart ? (
        <>
          <PartsTable parts={parts} fs={fs} set={set} stamps={provenance} />
          {/* The parts draw as one table, so a control placed after any
              part goes after the table. */}
          {parts.map(p => <Fragment key={p.key}>{after?.[p.key]}</Fragment>)}
        </>
      ) : (
        <CatalogueField spec={f} entry={byKey.get(f.key)} fs={fs} set={set} current={current} carriers={carriers}
          buses={buses} provenance={provenance} series={series} onCheck={onCheck?.[f.key]} depth={depth} suggest={suggest?.[f.key]}
          typeName={typeName} derivedValue={f.derived ? derivedStored(f.key, current) : undefined} />
      )}
      {f.key === 'overnight_cost' && referenceClass && assetName ? (
        <CompareReferences componentClass={referenceClass} name={assetName} money={moneyYear(f.key, provenance)}
          onApplied={written => set(prev => ({ ...prev, ...appliedFields(schema, written) }))} />
      ) : MONEY_FIELDS.has(f.key) && moneyYear(f.key, provenance) && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid={`asset-money-${f.key}`}>
          In {moneyYear(f.key, provenance)}</div>
      )}
      {staleNote(provenance?.[f.key], 'card') && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid={`asset-stale-${f.key}`}>
          {staleNote(provenance?.[f.key], 'card')}</div>
      )}
      {f.key !== firstPart && chipsFor(f)}
      {f.key === 'lifetime' && <LifetimeInherit fs={fs} set={set} />}
      {f.key === 'fuel_curve_slope' && fuelSlopeHint(fs.fuel_curve_slope) && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-warn" role="note" data-testid="asset-slope-hint">
          {fuelSlopeHint(fs.fuel_curve_slope)}</div>
      )}
      {f.key === 'i_start_pu' && <StartMultipleDefault fs={fs} />}
      <AssumedRating spec={f} current={current} typed={fs[f.key] ?? ''} />
      {f.key === 'outage_range' && <AssumedRangeNote fs={fs} />}
      {LIMIT_KEYS.has(f.key) && (fs[f.key] ?? '').trim() === '' && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid={`asset-no-limit-${f.key}`}>No limit</div>
      )}
      {f.key !== firstPart && after?.[f.key]}
    </div>
  )

  return (
    <>
      {unitNotes.map(note => (
        <div key={note} className="col-span-2 text-[9px] text-muted"
          data-testid={note === TONNE_COST_NOTE ? 'asset-tonne-cost-note' : 'asset-unit-note'}>{note}</div>
      ))}
      {catalogue && canOpenParameter({ scope: schema.component }) ? (
        <CatalogueGroups catalogue={catalogue} component={schema.component} specs={specs.filter(listed)} byKey={byKey} away={away} fs={fs}
          provenance={provenance} assetName={assetName} focusField={focusField ?? null} field={field} />
      ) : schema.groups.map(g => {
        const shown = g.fields.filter(f => !away.has(f.key) && listed(f))
        const reasons = reasonLines(g.fields.filter(f => listed(f) && typeof away.get(f.key) === 'string')
          .map(f => [f.label, away.get(f.key) as string]))
        if (!shown.length && !reasons.length) return null
        return (
          <div key={g.id} className="contents" data-testid={`asset-group-${g.id}`}>
            {g.id !== 'identity' && <SectionHdr title={g.label} />}
            {shown.map(f => field(f))}
            {reasons.map((line, i) => <ReasonLine key={i} text={line} testId={`asset-reason-${g.id}`} />)}
          </div>
        )
      })}
    </>
  )
}

const SEGMENT = 'px-1.5 py-0.5 text-[9px] leading-tight focus:outline-none focus-visible:ring-1 focus-visible:ring-accent'

/** A folded group's one-line summary: its first field's value. */
/** One line per reason, naming the fields it keeps out ("Smallest size, Largest size: shown when …"). */
function reasonLines(fields: [string, string][]): string[] {
  const byReason = new Map<string, string[]>()
  for (const [name, why] of fields) byReason.set(why, [...(byReason.get(why) ?? []), name])
  return [...byReason].map(([why, names]) => `${names.join(', ')}: ${why.charAt(0).toLowerCase()}${why.slice(1)}.`)
}

/** A field out of view says why: one muted line in its group, no input and no tab stop (UX DGS-EXTRAS-1). */
function ReasonLine({ text, testId }: { text: string; testId: string }) {
  return <p className="col-span-2 text-[9px] text-muted italic" data-testid={testId}>{text}</p>
}

function summaryOf(e: CatalogueEntry, fs: FS, unitDisplay: string): string {
  const raw = (fs[e.model_name] ?? '').trim()
  if (e.kind === 'bool') return `${e.plain_name}: ${raw === 'true' ? 'on' : 'off'}`
  if (isBlankValue(raw)) return `${e.plain_name}: —`
  const i = e.options.indexOf(raw)
  const value = i >= 0 && e.options_plain[i] ? e.options_plain[i] : raw
  const unit = e.kind === 'number' || e.kind === 'int' ? visibleUnit(unitDisplay) : ''
  return `${e.plain_name}: ${value}${unit ? ` ${unit}` : ''}`
}

function CatalogueGroups({ catalogue, component, specs, byKey, away, fs, provenance, assetName, focusField, field }: {
  catalogue: Catalogue
  component: string
  specs: AssetFieldSpec[]
  byKey: Map<string, CatalogueEntry>
  away: Map<string, string | null>
  fs: FS
  provenance?: Record<string, ProvenanceEntry>
  assetName: string | null
  focusField: string | null
  field: (f: AssetFieldSpec, depth?: CatalogueDepth) => ReactNode
}) {
  const { depth: savedDepth, lens: savedLens, setDepth, setLens } = usePanelView()
  // Guided shows the Essentials (spec §4.1); every deeper entry stays behind its group's folds.
  // The saved Expert depth is left as it is.
  const guided = useUIStore(s => s.uiMode === 'guided')
  const depth: CatalogueDepth = guided ? 'essentials' : savedDepth
  // A saved Expert lens never filters Guided: its chip is hidden there, so it must not hide fields either.
  const lens = guided ? 'all' : savedLens
  // A jump's field (`openParameter`) on this asset, as well as a card's own fix-link field.
  const jumped = usePanelView(s => s.reveal?.scope === component && s.reveal.asset === assetName ? s.reveal.key : null)
  const focusKey = focusField ?? jumped
  // The reveal lasts while this asset's panel is open.
  useEffect(() => () => {
    const r = usePanelView.getState().reveal
    if (r?.scope === component && r.asset === assetName) usePanelView.getState().setReveal(null)
  }, [component, assetName])
  const [filter, setFilter] = useState('')
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set())
  const [openedDeeper, setOpenedDeeper] = useState<ReadonlySet<string>>(new Set())
  const filterRef = useRef<HTMLInputElement>(null)
  const entryOf = (f: AssetFieldSpec, i: number) => byKey.get(f.key) ?? standIn(component, f, i)
  const inView = specs.filter(f => !away.has(f.key))
  const entries = inView.map(entryOf)
  const specOf = new Map(inView.map((f, i) => [entries[i].id, f]))
  const focusEntry = focusKey ? entries.find(e => e.model_name === focusKey) : undefined
  const focusId = focusEntry?.id ?? null
  const focusGroup = focusEntry?.group ?? null
  const reveal = useMemo(() => new Set(focusId ? [focusId] : []), [focusId])

  // A jump (search, a "needs" marker) unfolds the field's group for this visit; the saved depth stays.
  useEffect(() => {
    if (!focusGroup) return
    setFolded(prev => {
      if (!prev.has(focusGroup)) return prev
      const next = new Set(prev); next.delete(focusGroup); return next
    })
  }, [focusId, focusGroup])
  // "/" focuses the filter, as its hint says (not while typing in another input).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return
      if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return
      if (!filterRef.current) return
      e.preventDefault()
      filterRef.current.focus()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const plans = planGroups(catalogue.groups, entries, { depth, lens, filter, reveal })
  // Fields out of view with a reason, planned the same way so the reason sits in the field's group.
  const reasoned = specs.filter(f => typeof away.get(f.key) === 'string')
  // Every depth: a reason line is one muted line, and a field in a fold must not vanish silently either.
  const reasonPlans = planGroups(catalogue.groups, reasoned.map(entryOf), { depth: 'detail', lens, filter })
  const valueOf = (e: CatalogueEntry) => fs[e.model_name]
  const needs = lensNeeds(entries, lens, valueOf)
  const fn = catalogue.functions.find(x => x.id === lens)
  // Only catalogued fields show the Assumed chip, so only they count.
  const assumedIn = (es: CatalogueEntry[]) => es.filter(e => byKey.get(e.model_name) === e
    && isAssumed(provenance?.[e.model_name])).length
  // A fold never hides a value silently (UX 36): it counts the values set in it (held, not an Assumed default).
  const setIn = (es: CatalogueEntry[]) => es.filter(e => e.kind !== 'bool' ? !isBlankValue(fs[e.model_name]) && !isAssumed(provenance?.[e.model_name])
    : fs[e.model_name] === 'true').length
  const withSet = (n: number) => n > 0 ? ` · ${n} set` : ''
  const anyAssumed = assumedIn(entries) > 0
  const toggle = (set: typeof setFolded, key: string) =>
    set(prev => { const next = new Set(prev); if (next.has(key)) next.delete(key); else next.add(key); return next })

  return (
    <>
      <div className="col-span-2 flex flex-col gap-1 pb-1 border-b border-border/60" data-testid="panel-view">
        {!guided && <span className="flex items-center gap-1 text-[9px] text-muted" data-testid={lens === 'all' ? undefined : 'panel-lens-chip'}>
          <label className="flex items-center gap-1">
            Showing for:
            <select value={lens} onChange={e => setLens(e.target.value)} data-testid="panel-lens"
              className="bg-bg border border-border rounded px-1 py-0 text-[9px] text-text focus:outline-none focus:border-accent">
              <option value="all">All</option>
              {catalogue.functions.map(f => <option key={f.id} value={f.id}>{f.plain_name}</option>)}
            </select>
          </label>
          {lens !== 'all' && (
            <>· <button type="button" onClick={() => setLens('all')} className="text-link underline underline-offset-2"
              data-testid="panel-lens-clear">Clear</button></>
          )}
        </span>}
        {!guided && <div role="group" aria-label="Depth" className="flex rounded border border-border overflow-hidden" data-testid="panel-depth">
          {DEPTHS.map(d => (
            <button key={d} type="button" aria-pressed={depth === d} onClick={() => setDepth(d)}
              data-testid={`panel-depth-${d}`}
              className={`${SEGMENT} flex-1 whitespace-nowrap ${depth === d ? 'bg-accent/15 text-accent font-semibold' : 'text-muted hover:text-text'}`}>
              {DEPTH_NAMES[d]}
            </button>
          ))}
        </div>}
        <label className="relative flex items-center">
          <span className="sr-only">Filter fields</span>
          <input ref={filterRef} type="search" value={filter} onChange={e => setFilter(e.target.value)}
            placeholder="Filter fields…" data-testid="panel-filter"
            onKeyDown={e => { if (e.key === 'Escape') setFilter('') }}
            className="w-full bg-bg border border-border rounded pl-1.5 pr-5 py-0.5 text-[10px] focus:outline-none focus:border-accent" />
          <kbd aria-hidden className="absolute right-1 rounded border border-border px-1 text-[8.5px] leading-[12px] text-muted">/</kbd>
        </label>
        {fn && (
          <p className="text-[9px]" data-testid="panel-needs">
            {needs.length === 0 ? <span className="text-muted">{fn.plain_name}: nothing missing on this asset.</span> : (
              <>
                <span className="text-warn font-semibold">{needsHeadline(fn, needs.length)}:</span>{' '}
                {needs.map((e, i) => (
                  <Fragment key={e.id}>
                    {i > 0 && ', '}
                    {/* A link only where it can land: a new asset (no name yet) lists the names as text. */}
                    {assetName ? (
                      <button type="button" data-testid={`panel-needs-${e.id}`}
                        onClick={() => openParameter({ entry: e, asset: assetName })}
                        className="text-link underline underline-offset-2">{e.plain_name} ›</button>
                    ) : <span data-testid={`panel-needs-${e.id}`}>{e.plain_name}</span>}
                  </Fragment>
                ))}
              </>
            )}
          </p>
        )}
        {anyAssumed && (
          <span className="text-[9px]"><AssumedOnlyKey words={DEFAULT_VALUE_KEY} testId="panel-assumed-key" /></span>
        )}
      </div>
      {plans.length === 0 && reasonPlans.length === 0 && (
        <p className="col-span-2 text-[9px] text-muted" data-testid="panel-no-match">
          {filter.trim() ? `No field matches "${filter.trim()}".` : 'No field here for this view.'}</p>
      )}
      {catalogue.groups.slice().sort((a, b) => a.order - b.order).map(g => {
        const plan = plans.find(p => p.group.id === g.id)
        const reasons = reasonPlans.find(p => p.group.id === g.id)?.shown ?? []
        if (!plan && !reasons.length) return null
        const isFolded = folded.has(g.id) && !filter.trim()
        const all = plan ? [...plan.shown, ...plan.folded.flatMap(x => x.entries)] : []
        const assumed = assumedIn(all)
        const groupNeeds = needs.filter(e => e.group === g.id).length
        const lines = reasonLines(reasons.map(e => [e.plain_name, away.get(e.model_name) as string]))
        return (
          <div key={g.id} className="contents" data-testid={`asset-group-${g.id}`}>
            <button type="button" aria-expanded={!isFolded} onClick={() => toggle(setFolded, g.id)}
              data-testid={`panel-group-${g.id}`}
              className="col-span-2 flex items-baseline gap-1.5 mt-1 text-left text-[9px] uppercase tracking-wider font-semibold text-muted hover:text-text">
              <span aria-hidden className="w-2 shrink-0">{isFolded ? '▸' : '▾'}</span>
              <span className="shrink-0">{g.plain_name}</span>
              {isFolded && plan?.shown[0] && (
                <span className="truncate normal-case tracking-normal font-normal" data-testid={`panel-group-${g.id}-summary`}>
                  {summaryOf(plan.shown[0], fs, specOf.get(plan.shown[0].id)?.unit_display ?? plan.shown[0].unit_display)}{withSet(setIn(all))}</span>
              )}
              {assumed > 0 && (
                <span className="normal-case tracking-normal font-normal" data-testid={`panel-group-${g.id}-assumed`}>
                  <AssumedChip bare /> {assumed}</span>
              )}
              {groupNeeds > 0 && fn && (
                <span className="normal-case tracking-normal font-normal text-warn" data-testid={`panel-group-${g.id}-needs`}>
                  {groupNeeds} needed for {fn.plain_name}</span>
              )}
            </button>
            {!isFolded && plan?.shown.map(e => <Fragment key={e.id}>{field(specOf.get(e.id)!, depth)}</Fragment>)}
            {!isFolded && plan?.folded.map(({ depth: d, entries: deeper }) => {
              const key = `${g.id}:${d}`
              const open = openedDeeper.has(key)
              return (
                <Fragment key={key}>
                  <button type="button" aria-expanded={open} onClick={() => toggle(setOpenedDeeper, key)}
                    data-testid={`panel-group-${g.id}-${d}`}
                    className="col-span-2 text-left text-[9px] text-muted hover:text-text pl-3">
                    <span aria-hidden>{open ? '▾' : '▸'}</span> {DEPTH_NAMES[d]} ({deeper.length}{withSet(setIn(deeper))})
                  </button>
                  {open && deeper.map(e => <Fragment key={e.id}>{field(specOf.get(e.id)!, d)}</Fragment>)}
                </Fragment>
              )
            })}
            {!isFolded && lines.map((line, i) => <ReasonLine key={i} text={line} testId={`panel-reason-${g.id}`} />)}
          </div>
        )
      })}
    </>
  )
}
