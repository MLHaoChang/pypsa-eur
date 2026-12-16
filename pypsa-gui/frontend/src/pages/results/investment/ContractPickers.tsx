// The 7b pickers (SCU04 K7a): a contract names its assets (section 5), loads
// (section 4) and parties (7e) from lists, never typed text. While a list loads
// or fails the picker says so and offers a retry; it never picks a default and
// never hides a stored value. A stored name the list no longer has stays shown,
// marked, and is kept on save until the user removes it (GK B conditions 3–4).
import type { ReactNode } from 'react'
import { isPlaceholder } from './contractModel'
import { NOT_FOR_TYPE, NOT_IN_NETWORK, NOT_ON_BOARD } from './contractWords'
import { ACTION } from './actionStyle'

/** A list the picker reads: null while it loads; `error` once it failed. */
export interface Source<T> { list: T[] | null; error: boolean; retry: () => void }
export interface Option { value: string; label: string; hint?: string }

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'
const CHIP = 'border border-border rounded px-1 text-muted text-[10px]'

function SourceState({ what, source }: { what: string; source: Source<unknown> }) {
  if (source.error) return (
    <span role="alert" className="text-danger">The {what} could not be read.{' '}
      <button type="button" className={ACTION} onClick={source.retry}>Retry</button></span>)
  if (source.list === null) return <span className="text-muted">Loading the {what}…</span>
  return null
}

/** "Missing: asset ›": the one jump out of 7b, to where the item can be added (UX condition 4). */
export function MissingLink({ word, open, blocked }: { word: string; open: (() => void) | null; blocked?: string }) {
  if (!open) return null
  if (blocked) return <span className="text-muted">{blocked}</span>
  return <button type="button" className={ACTION} onClick={open}>Missing: {word} ›</button>
}

/** A multi-pick of names (assets or loads): one checkbox per option, stored names not offered kept and marked. */
export function NamesPicker({ label, what, word, value, source, onChange, missing, inNetwork }: {
  label: string; what: string; word: string; value: string[]; source: Source<Option>
  onChange: (v: string[]) => void; missing: ReactNode
  /** Every name the network has, where `source` offers only some (an asset of another class). */
  inNetwork?: Set<string>
}) {
  const picked = value.filter(x => !isPlaceholder(x))
  const offered = new Set((source.list ?? []).map(o => o.value))
  // While the list loads or failed every stored name stays shown, unmarked (it is not known missing).
  const notOffered = source.list ? picked.filter(x => !offered.has(x)) : []
  const gone = notOffered.filter(x => !inNetwork?.has(x))
  const wrongKind = notOffered.filter(x => inNetwork?.has(x))
  const toggle = (name: string, on: boolean) => {
    const next = on ? [...value.filter(x => !isPlaceholder(x)), name] : value.filter(x => x !== name)
    onChange(next)
  }
  return (
    <div className="flex flex-col gap-0.5" role="group" aria-label={label}>
      <SourceState what={what} source={source} />
      {source.list === null && picked.length > 0 && <span>{picked.join(', ')}</span>}
      {source.list?.length === 0 && <span className="text-muted">No {what} in the network yet.</span>}
      {source.list?.map(o => (
        <label key={o.value} className="flex items-center gap-1">
          <input type="checkbox" aria-label={`${label}: ${o.label}`} checked={picked.includes(o.value)}
                 onChange={e => toggle(o.value, e.target.checked)} />
          {o.label}{o.hint && <span className="text-muted">· {o.hint}</span>}
        </label>))}
      {gone.map(name => (
        <label key={name} className="flex items-center gap-1" data-testid="ce-not-in-network">
          <input type="checkbox" aria-label={`${label}: ${name}, ${NOT_IN_NETWORK}`} checked
                 onChange={() => toggle(name, false)} />
          {name} <span className={CHIP}>{NOT_IN_NETWORK}</span>
        </label>))}
      {wrongKind.map(name => (
        <label key={name} className="flex items-center gap-1" data-testid="ce-not-for-type">
          <input type="checkbox" aria-label={`${label}: ${name}, ${NOT_FOR_TYPE}`} checked
                 onChange={() => toggle(name, false)} />
          {name} <span className={CHIP}>{NOT_FOR_TYPE}</span>
        </label>))}
      {(gone.length > 0 || source.list?.length === 0) && missing}
      {source.list !== null && picked.length === 0 && value.some(isPlaceholder) && (
        <span className="text-muted">Pick your own {word}.</span>)}
    </div>
  )
}

/** One party: a select of the board's names. A stored party not on the board is kept as its own option. */
export function PartySelect({ label, value, required, source, onChange, missing }: {
  label: string; value: unknown; required: boolean; source: Source<Option>
  onChange: (v: string | null) => void; missing: ReactNode
}) {
  const stored = typeof value === 'string' && !isPlaceholder(value) ? value : ''
  if (source.list === null || source.error) return (
    <span className="flex items-center gap-1">{stored && <span>{stored}</span>}
      <SourceState what="parties" source={source} /></span>)
  const known = source.list.some(o => o.value === stored)
  return (
    <span className="flex flex-wrap items-center gap-1">
      <select aria-label={label} className={input} value={stored}
              onChange={e => onChange(e.target.value || (required ? '' : null))}>
        <option value="">{isPlaceholder(value) ? 'Pick your own party' : required ? 'Pick a party' : '(none)'}</option>
        {source.list.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
        {stored && !known && <option value={stored}>{stored} ({NOT_ON_BOARD})</option>}
      </select>
      {stored && !known && <span className={CHIP} data-testid="ce-not-on-board">{NOT_ON_BOARD}</span>}
      {stored && !known && missing}
    </span>
  )
}

/** The retail contract's tariff: the project's 7a import tariff. */
export function TariffSelect({ label, value, tariff, onChange, missing }: {
  label: string; value: unknown; tariff: { id: string; name: string } | null
  onChange: (v: string) => void; missing: ReactNode
}) {
  const stored = typeof value === 'string' && !isPlaceholder(value) ? value : ''
  const known = tariff !== null && tariff.id === stored
  return (
    <span className="flex flex-wrap items-center gap-1">
      <select aria-label={label} className={input} value={stored} onChange={e => onChange(e.target.value)}>
        <option value="">Pick the tariff</option>
        {tariff && <option value={tariff.id}>{tariff.name || 'the import tariff'}</option>}
        {stored && !known && <option value={stored}>{stored} (not the project's tariff)</option>}
      </select>
      {(!tariff || (stored && !known)) && missing}
    </span>
  )
}
