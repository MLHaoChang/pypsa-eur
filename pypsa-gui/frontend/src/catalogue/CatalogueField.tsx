/**
 * One parameter, the same in every view (spec expert-catalogue §4.1, EXPERT-GUIDED-1):
 * the catalogue's plain name and unit, an input by kind, the range check, the
 * Assumed chip (or the value's provenance chip), the (i) button to the guide, and
 * the short help at Advanced and Full detail. Values go through the asset's form
 * (`fs`/`set`) and its save, so the write path and the server's refusal stay one.
 *
 * Without a catalogue entry (the catalogue not loaded yet) it renders the asset
 * schema's own label and help, as the panel did before.
 */
import type { ReactNode } from 'react'
import { Info } from 'lucide-react'
import type { AssetFieldSpec, ProvenanceEntry } from '../api/assetSchema'
import type { Bus, Carrier } from '../api/types'
import { AssumedChip } from '../components/AssumedChip'
import { ProvenanceChip, provenanceTitle } from '../components/ProvenanceChip'
import type { SeriesField } from '../components/series/useSeriesFields'
import {
  BusSelect, CarrierGroupSelect, ChkInput, FieldLabel, InfoTip, NumInput, TxtInput, type FS, type SetFS,
} from '../layout/properties/cardKit'
import { displayValue, visibleUnit } from '../utils/assetForm'
import type { CatalogueDepth, CatalogueEntry } from './api'
import { ConnectionsInput } from './ConnectionsInput'
import { openGuide } from './guideStore'
import { depthRank, isBlankValue } from './panelPlan'

/** A field's provenance stamps (S1a, U3); none renders no chip. */
export type Stamps = Record<string, ProvenanceEntry> | undefined

export function chipOf(stamps: Stamps, key: string) {
  const entry = stamps?.[key]
  return entry ? <ProvenanceChip entry={entry} testId={`asset-prov-${key}`} /> : null
}

/** A value is Assumed when its stamp says it came from a default pack, not from the user. */
export const isAssumed = (stamp: ProvenanceEntry | undefined): boolean => stamp?.status === 'default'

/**
 * The field's chip: a bare Assumed chip for a default-pack value (its source in the hover,
 * the panel's one key line saying what it means), else the provenance chip.
 */
function stampChip(stamps: Stamps, key: string, entry: CatalogueEntry | undefined) {
  const stamp = stamps?.[key]
  if (entry && stamp && isAssumed(stamp)) {
    return (
      <span className="ml-1 text-[8.5px] leading-[13px]" title={provenanceTitle(stamp)}>
        <AssumedChip bare testId={`param-${entry.id}-assumed`} />
      </span>
    )
  }
  return chipOf(stamps, key)
}

/** A display number as the server shows it in a refusal (Python's `repr`: `5.0`, `0.25`). */
const shown = (v: number): string => Number.isInteger(v) ? v.toFixed(1) : String(v)

/**
 * The range check on a typed value (§3.2 `range`): the server's refusal text for a value
 * outside the hard bounds, or "Unusual for …" outside the soft ones. Bounds are in stored
 * units; the form holds display units (display = stored × scale; the asset's own `units`, which
 * follow its bus). Empty or non-numeric: none.
 */
export function rangeNote(entry: CatalogueEntry, raw: string | undefined, typeName?: string,
  units: { scale: number; unit_display: string } = entry): { tone: 'refuse' | 'warn'; text: string } | null {
  const r = entry.range
  const text = (raw ?? '').trim()
  if (!r || text === '' || entry.kind === 'bool' || entry.kind === 'enum' || entry.kind === 'text') return null
  const display = Number(text)
  if (!Number.isFinite(display)) return null
  const scale = units.scale || 1
  const v = display / scale
  if (r.min != null && (r.min_open ? v <= r.min : v < r.min)) {
    return { tone: 'refuse', text: `${entry.plain_name} must be ${r.min_open ? 'more than' : 'at least'} ${r.min}; got ${shown(v)}.` }
  }
  if (r.max != null && (r.max_open ? v >= r.max : v > r.max)) {
    return { tone: 'refuse', text: `${entry.plain_name} must be ${r.max_open ? 'less than' : 'at most'} ${r.max}; got ${shown(v)}.` }
  }
  const lo = r.soft_min, hi = r.soft_max
  if ((lo != null && v < lo) || (hi != null && v > hi)) {
    const unit = visibleUnit(units.unit_display)
    const span = [lo, hi].map(b => b == null ? '…' : String(Number((b * scale).toPrecision(12)))).join('–')
    return { tone: 'warn', text: `Unusual for ${typeName ?? 'this asset'}: typical ${span}${unit ? ` ${unit}` : ''}` }
  }
  return null
}

/** An option name longer than this does not fit the half-width column's closed dropdown (#08). */
const WIDE_OPTION_CHARS = 12

/** What an unset choice says where "unset" would hide what happens then. */
const BLANK_CHOICE: Record<string, string> = { outage_range: 'Nothing', relief_control: 'Not stated' }

/**
 * A choice. The stored value is always the raw option; the catalogue's plain name is only
 * what the list shows. A stored value that is not an option reads as itself, flagged,
 * never blank or coerced (GK B T3).
 */
function EnumInput({ spec, label, help, plain, fs, set, badge }: {
  spec: AssetFieldSpec; label: string; help?: string; plain?: string[]; fs: FS; set: SetFS; badge?: ReactNode
}) {
  const nameOf = (o: string) => plain?.[spec.options.indexOf(o)] || o
  const wide = spec.options.some(o => nameOf(o).length > WIDE_OPTION_CHARS)
  const value = fs[spec.key] ?? ''
  const unknown = value !== '' && !spec.options.includes(value)
  return (
    <label className={`flex flex-col justify-end gap-0.5${wide || unknown ? ' col-span-2' : ''}`} data-testid={`asset-enum-${spec.key}`}>
      <FieldLabel className="text-[9px] text-muted truncate" badge={badge}>
        <InfoTip text={help}>{label}</InfoTip>
      </FieldLabel>
      <select value={value} onChange={e => set(p => ({ ...p, [spec.key]: e.target.value }))}
        className="bg-bg border border-border rounded px-1.5 py-0.5 text-[10px] font-mono focus:outline-none focus:border-accent w-full">
        <option value="">{BLANK_CHOICE[spec.key] ?? 'unset'}</option>
        {unknown && <option value={value}>{value}</option>}
        {spec.options.map(o => <option key={o} value={o}>{nameOf(o)}</option>)}
      </select>
      {unknown && (
        <span className="text-[9px] text-warn" role="note" data-testid={`asset-enum-unknown-${spec.key}`}>
          {value} is not one of the known choices; it stays as stored until you pick one.
        </span>
      )}
    </label>
  )
}

function SeriesSetRow({ label, field, k }: { label: string; field: SeriesField; k: string }) {
  return (
    <div className="col-span-2 text-[10px]" data-testid={`asset-series-${k}`}>
      <span className="text-muted">{label}: </span>
      Time series set ({field.set}). Edit it in {field.editor}.
    </div>
  )
}

function fmt(v: number): string {
  const abs = Math.abs(v)
  const digits = abs >= 1000 ? 0 : abs >= 1 ? 2 : 4
  return v.toLocaleString(undefined, { maximumFractionDigits: digits })
}

function DerivedRow({ spec, label, help, value, chip }: {
  spec: AssetFieldSpec; label: string; help?: string; value: unknown; chip: ReactNode
}) {
  const d = displayValue(spec, value)
  return (
    // Full width, label left and value right: derived labels are long
    // ("Capital cost (annualised) (€/kW/yr)") and must not truncate.
    <div className="col-span-2 flex items-baseline justify-between gap-2" data-testid={`asset-derived-${spec.key}`}>
      <span className="text-[9px] text-muted">
        <InfoTip text={help}>{label}{visibleUnit(spec.unit_display) ? ` (${visibleUnit(spec.unit_display)})` : ''}</InfoTip>
        {/* The derived key's own stamp only, never inferred from its parts. */}
        {chip}
      </span>
      <span className="text-[10px] font-mono text-muted italic whitespace-nowrap" title="Derived: recomputed on save">
        {d === null ? '—' : fmt(d)} <span className="not-italic text-[9px]">derived</span>
      </span>
    </div>
  )
}

/** The (i) button: the entry's page in the Parameter guide (§6.1). */
function GuideButton({ entry }: { entry: CatalogueEntry }) {
  return (
    <button type="button" data-testid={`param-${entry.id}-guide`}
      aria-label={`${entry.plain_name}: open in the Parameter guide`} title="Open in the Parameter guide"
      onClick={e => { e.preventDefault(); openGuide(entry.id, e.currentTarget) }}
      className="ml-1 inline-flex shrink-0 text-muted hover:text-accent focus:outline-none focus-visible:text-accent">
      <Info size={10} aria-hidden />
    </button>
  )
}

/** What a battery's automatic control must state before the battery counts (`grid_connection._statement`). */
const RELIEF_NEEDED: readonly string[] = ['relief_protects', 'relief_response_s', 'relief_failure_on_demand']

/** Kinds whose chip sits on a row of its own when the field has no catalogue entry (as before). */
const LABEL_ONLY_KINDS: ReadonlySet<string> = new Set(['text', 'bus', 'carrier'])

export interface CatalogueFieldProps {
  spec: AssetFieldSpec
  /** The field's catalogue entry; absent while the catalogue loads. */
  entry?: CatalogueEntry
  fs: FS
  set: SetFS
  current: Record<string, unknown>
  carriers: Carrier[]
  buses: Bus[]
  provenance?: Stamps
  series?: Record<string, SeriesField>
  onCheck?: (checked: boolean, prev: FS) => FS
  /** The panel's depth: the short help shows at Advanced and Full detail. */
  depth?: CatalogueDepth
  /** The asset type's plain name, for "Unusual for <asset type>". */
  typeName?: string
  /** Texts a text field offers while typing. */
  suggest?: readonly string[]
  /** The derived value as stored (a derived field is shown, never typed). */
  derivedValue?: unknown
}

export function CatalogueField({
  spec, entry, fs, set, carriers, buses, provenance, series, onCheck, depth, typeName, derivedValue, suggest,
}: CatalogueFieldProps) {
  const k = spec.key
  const label = entry?.plain_name ?? spec.label
  // A catalogued field's help is behind its (i) button (the guide opens on the short help)
  // and under the field at Advanced; one icon per field, not a hover "?" as well.
  const help = entry ? undefined : spec.help
  const chip = stampChip(provenance, k, entry)
  const info = entry ? <GuideButton entry={entry} /> : null
  const badge = chip || info ? <>{chip}{info}</> : undefined
  const s = series?.[k]
  const range = entry && !spec.derived && !s?.set ? rangeNote(entry, fs[k], typeName, spec) : null
  const showHelp = entry && entry.short_help && depth && depthRank(depth) >= depthRank('advanced')
  // Full detail says what an unset entry stands for (§4.2): the model's built-in default.
  const d = entry?.default
  const builtIn = depth === 'detail' && d?.source === 'engine' && d.value !== null && d.value !== undefined
    && !spec.derived && !s?.set && isBlankValue(fs[k])
    ? (typeof d.value === 'boolean' ? (d.value ? 'on' : 'off')
      : typeof d.value === 'number' ? `${Number((d.value * (spec.scale || 1)).toPrecision(12))}${visibleUnit(spec.unit_display) ? ` ${visibleUnit(spec.unit_display)}` : ''}`
      : String(d.value))
    : null
  const input = s?.set ? <SeriesSetRow label={label} field={s} k={k} />
    : spec.derived ? <DerivedRow spec={spec} label={label} help={help} value={derivedValue} chip={badge} />
    : spec.kind === 'bool' ? <ChkInput label={label} k={k} fs={fs} set={set} tip={help} onCheck={onCheck} badge={badge} />
    : spec.kind === 'bus' ? <BusSelect k={k} fs={fs} set={set} buses={buses} tip={help} label={label} badge={entry ? badge : undefined} />
    : spec.kind === 'carrier' ? <CarrierGroupSelect k={k} fs={fs} set={set} carriers={carriers} tip={help}
        label={entry?.plain_name} badge={entry ? badge : undefined} />
    : k === 'relief_protects' ? <ConnectionsInput label={label} k={k} fs={fs} set={set} badge={badge} />
    : spec.kind === 'text' ? <TxtInput label={label} k={k} fs={fs} set={set} tip={help} badge={entry ? badge : undefined} suggest={suggest} />
    : spec.kind === 'enum' ? <EnumInput spec={spec} label={label} help={help} plain={entry?.options_plain} fs={fs} set={set} badge={badge} />
    : <NumInput label={s ? `Constant ${label.charAt(0).toLowerCase()}${label.slice(1)}` : label} k={k} fs={fs} set={set}
        unit={visibleUnit(spec.unit_display)}
        tip={s ? `${help ?? ''} The constant the ${s.editor} editor starts from; a series set there replaces it.`.trim() : help}
        badge={badge} />
  return (
    <>
      {entry ? <div className="contents" data-testid={`param-${entry.id}`}>{input}</div> : input}
      {!entry && !spec.derived && !s?.set && LABEL_ONLY_KINDS.has(spec.kind) && badge && (
        <div className="col-span-2 -mt-0.5">{badge}</div>
      )}
      {range && (
        <div className={`col-span-2 -mt-0.5 text-[9px] ${range.tone === 'refuse' ? 'text-danger' : 'text-warn'}`}
          role={range.tone === 'refuse' ? 'alert' : 'note'} data-testid={`param-${entry?.id}-range`}>
          {range.text}
        </div>
      )}
      {RELIEF_NEEDED.includes(k) && (fs[k] ?? '').trim() === '' && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid={`asset-relief-needed-${k}`}>
          Needed</div>
      )}
      {builtIn !== null && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid={`param-${entry?.id}-built-in`}>
          Built-in default: {builtIn}</div>
      )}
      {showHelp && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid={`param-${entry?.id}-help`}>{entry?.short_help}</div>
      )}
      {k === 'relief_control' && fs[k] === 'automatic' && RELIEF_NEEDED.some(x => (fs[x] ?? '').trim() === '') && (
        <div className="col-span-2 -mt-0.5 text-[9px] text-muted" data-testid="asset-relief-needed">
          Needed before the battery counts at the grid connection:</div>
      )}
    </>
  )
}
