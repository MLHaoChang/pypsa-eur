// DC study chain 26 PR3: the "Normal and emergency events" sub-block of Solver
// settings › Network › Reliability, under "Cover the loss of a unit" (Expert
// only, as that block: Guided has no home for a dispatch setting, UX 41). It
// edits the solver-config list `contingency_scenarios` that PR2 added.
//
// One row per event: its kind, how often it happens (per year), how long it
// lasts (hours) and an optional name; a common-cause event also names its
// group, and may leave frequency and duration blank to take the group's rates.
// The engine picks which assets go out from the kind, so there is no asset
// picker; an asset list set elsewhere (chat, a saved file) is kept and said.
// A number that is not above 0, a missing required number or a missing group
// is refused inline, opening with the field's label, and never patched.
import { useEffect, useRef, useState } from 'react'
import type { ContingencyScenario, SolverConfig } from '../../api/types'
import { plainNameOf } from '../../catalogue/displayPlainNames'

export const EVENTS_TITLE = plainNameOf('reliability', 'contingency_scenarios') ?? 'Normal and emergency events'
export const KINDS: { value: ContingencyScenario['kind']; label: string }[] = [
  { value: 'grid_loss', label: 'Grid loss' },
  { value: 'unit_trip', label: 'Unit trip' },
  { value: 'fuel_interruption', label: 'Fuel interruption' },
  { value: 'common_cause', label: 'Common-cause group' },
]
export const NO_EVENTS = 'None: the run plans for normal operation only.'
export const WORDS = {
  kind: 'Event',
  frequency: 'Times per year',
  duration: 'Duration (h)',
  name: 'Name (optional)',
  group: 'Group',
}
export const NEW_EVENT: ContingencyScenario = { kind: 'grid_loss', frequency_per_year: 1, duration_h: 4 }
/** The schema's cap (`models/schemas.py`, `contingency_scenarios` max_length). */
export const MAX_EVENTS = 20
export const AT_MAX = `${MAX_EVENTS} events is the most a run takes.`

type NumKey = 'frequency_per_year' | 'duration_h'
// One empty list for a draft without the field, so the reset effect sees the same list on every render.
const NONE: ContingencyScenario[] = []
const NUM_KEYS: NumKey[] = ['frequency_per_year', 'duration_h']

/** The name the engine gives an event (`scenarios_from_entries`): its own, else a common-cause group's, else its kind. */
export function effectiveName(e: ContingencyScenario): string {
  return e.name || (e.kind === 'common_cause' && e.group ? e.group : e.kind)
}

/** The first refusal for an event, or null. A common-cause event may leave its numbers blank (the group's rates). */
export function eventProblem(e: ContingencyScenario, i: number): string | null {
  const at = `Event ${i + 1}`
  for (const [k, label] of [['frequency_per_year', WORDS.frequency], ['duration_h', WORDS.duration]] as const) {
    const v = e[k]
    if (v == null) {
      if (e.kind !== 'common_cause') return `${at}, ${label}: enter a number above 0.`
    } else if (!Number.isFinite(v) || v <= 0) {
      return `${at}, ${label}: enter a number above 0.`
    }
  }
  if (e.kind === 'common_cause' && !e.group?.trim()) return `${at}, ${WORDS.group}: enter the common-cause group's name.`
  return null
}

/** The first refusal over the list: each event's own, then a name two events share (the engine refuses it). */
export function listProblem(events: ContingencyScenario[]): string | null {
  const own = events.map(eventProblem).find(p => p)
  if (own) return own
  const seen = new Set<string>()
  for (const [i, e] of events.entries()) {
    const n = effectiveName(e)
    if (seen.has(n)) return `Event ${i + 1}, ${WORDS.name}: another event is also named "${n}"; give each event its own name.`
    seen.add(n)
  }
  return null
}

/** A new event, named "Event N" when its kind's default name is taken, so adding never makes a clash. */
export function newEvent(events: ContingencyScenario[]): ContingencyScenario {
  const taken = new Set(events.map(effectiveName))
  if (!taken.has(effectiveName(NEW_EVENT))) return { ...NEW_EVENT }
  let n = events.length + 1
  while (taken.has(`Event ${n}`)) n++
  return { ...NEW_EVENT, name: `Event ${n}` }
}

/** Typed-key order: by row as a number, then the field's order on the row. */
function keyOrder(a: string, b: string): number {
  const [ra, fa] = a.split(':'), [rb, fb] = b.split(':')
  return Number(ra) - Number(rb) || NUM_KEYS.indexOf(fa as NumKey) - NUM_KEYS.indexOf(fb as NumKey)
}

export function ContingencySettings({ draft, patch, onError }: {
  draft: SolverConfig
  patch: (p: Partial<SolverConfig>) => void
  onError?: (e: string | null) => void
}) {
  const events = draft.contingency_scenarios ?? NONE
  // Typed text of a number field that does not parse, keyed `${row}:${field}`; it is never patched.
  const [typed, setTyped] = useState<Record<string, string>>({})
  // A list replaced from outside (Reset, a reload) drops the typed text of the old rows.
  const ours = useRef(events)
  useEffect(() => {
    if (events !== ours.current) {
      ours.current = events
      setTyped(t => (Object.keys(t).length ? {} : t))
    }
  }, [events])
  const bad = Object.keys(typed).filter(k => Number(k.split(':')[0]) < events.length).sort(keyOrder)[0]
  const error = bad
    ? `Event ${Number(bad.split(':')[0]) + 1}, ${bad.endsWith('duration_h') ? WORDS.duration : WORDS.frequency}: enter a number above 0.`
    : listProblem(events)
  // The Save button's block follows the shown refusal, from the first render (a saved list may already be wrong).
  useEffect(() => { onError?.(error) }, [error, onError])
  const set = (next: ContingencyScenario[]) => { ours.current = next; patch({ contingency_scenarios: next }) }
  const edit = (i: number, p: Partial<ContingencyScenario>) =>
    set(events.map((e, j) => {
      if (j !== i) return e
      const next = { ...e, ...p }
      for (const k of Object.keys(p) as (keyof ContingencyScenario)[]) if (p[k] === undefined) delete next[k]
      return next
    }))
  const num = (i: number, k: NumKey, text: string, unparsable: boolean) => {
    const key = `${i}:${k}`
    const rest = { ...typed }
    delete rest[key]
    // Blank: a common-cause event takes the group's rate; any other event's number is required, so it is
    // refused like a bad number, never patched. A number input reads unparsable text ("-", "1e") as blank:
    // `unparsable` (validity.badInput) tells the two apart, and it is refused for every kind.
    if (unparsable) { setTyped({ ...rest, [key]: text }); return }
    if (text.trim() === '' && events[i]?.kind === 'common_cause') {
      setTyped(rest)
      return set(events.map((e, j) => j === i ? omit(e, k) : e))
    }
    const v = Number(text)
    if (!Number.isFinite(v) || v <= 0) { setTyped({ ...rest, [key]: text }); return }
    setTyped(rest)
    set(events.map((e, j) => j === i ? { ...e, [k]: v } : e))
  }
  const remove = (i: number) => {
    // Row keys shift down past the removed row.
    const t: Record<string, string> = {}
    for (const [k, v] of Object.entries(typed)) {
      const [r, f] = k.split(':')
      if (Number(r) < i) t[k] = v
      else if (Number(r) > i) t[`${Number(r) - 1}:${f}`] = v
    }
    setTyped(t)
    set(events.filter((_, j) => j !== i))
  }
  const field = 'px-2 py-1 border border-border rounded text-xs bg-bg focus:outline-none focus:border-accent'
  return (
    <div id="solver-contingency" data-testid="solver-contingency" className="mt-3 pt-3 border-t border-border flex flex-col gap-2">
      <span className="text-xs text-text">{EVENTS_TITLE}</span>
      <p className="text-[10px] text-muted">
        Plan the build for normal operation and for each event below, weighted by how often it happens and how
        long it lasts. The run picks the assets each kind of event takes out.
      </p>
      {events.length === 0 && <p className="text-[10px] text-muted" data-testid="solver-contingency-none">{NO_EVENTS}</p>}
      {events.map((e, i) => {
        const common = e.kind === 'common_cause'
        const shown = (k: NumKey) => typed[`${i}:${k}`] ?? (e[k] == null ? '' : String(e[k]))
        return (
          <fieldset key={i} data-testid="solver-contingency-row" className="flex flex-wrap items-end gap-2 border border-border rounded px-2 py-1">
            <legend className="text-[10px] text-muted">Event {i + 1}</legend>
            <label className="flex flex-col gap-1">
              <span className="text-[10px] text-muted">{WORDS.kind}</span>
              <select value={e.kind} data-testid="solver-contingency-kind" className={field}
                onChange={ev => {
                  const kind = ev.target.value as ContingencyScenario['kind']
                  edit(i, kind === 'common_cause' ? { kind } : { kind, group: undefined })
                }}>
                {KINDS.map(k => <option key={k.value} value={k.value}>{k.label}</option>)}
              </select>
            </label>
            {common && (
              <label className="flex flex-col gap-1">
                <span className="text-[10px] text-muted">{WORDS.group}</span>
                <input type="text" data-testid="solver-contingency-group" value={e.group ?? ''} className={`w-32 ${field}`}
                  onChange={ev => edit(i, { group: ev.target.value || undefined })}
                  onBlur={ev => {
                    const t = ev.target.value.trim()
                    if (t !== ev.target.value) edit(i, { group: t || undefined })
                  }} />
              </label>
            )}
            {(['frequency_per_year', 'duration_h'] as const).map(k => (
              <label key={k} className="flex flex-col gap-1">
                <span className="text-[10px] text-muted">{k === 'duration_h' ? WORDS.duration : WORDS.frequency}</span>
                <input type="number" step="any" data-testid={`solver-contingency-${k}`}
                  value={shown(k)} placeholder={common ? "Group's rate" : undefined}
                  aria-invalid={typed[`${i}:${k}`] !== undefined ? true : undefined}
                  onChange={ev => num(i, k, ev.target.value, !!ev.target.validity?.badInput)}
                  className={`w-24 font-mono ${field}`} />
              </label>
            ))}
            <label className="flex flex-col gap-1">
              <span className="text-[10px] text-muted">{WORDS.name}</span>
              <input type="text" data-testid="solver-contingency-name" value={e.name ?? ''} maxLength={80} className={`w-32 ${field}`}
                onChange={ev => edit(i, { name: ev.target.value || undefined })} />
            </label>
            <button type="button" data-testid="solver-contingency-remove" onClick={() => remove(i)}
              className="text-[11px] text-muted underline underline-offset-2">Remove</button>
            {e.outaged != null && (
              <p className="basis-full text-[10px] text-muted" data-testid="solver-contingency-own-list">
                Its own list of {e.outaged.length} asset{e.outaged.length === 1 ? '' : 's'} out, set outside this form, is kept.
              </p>
            )}
          </fieldset>
        )
      })}
      <button type="button" data-testid="solver-contingency-add" disabled={events.length >= MAX_EVENTS}
        onClick={() => set([...events, newEvent(events)])}
        className="self-start text-[11px] text-muted underline underline-offset-2 disabled:opacity-60">+ Add event</button>
      {events.length >= MAX_EVENTS && <p className="text-[10px] text-muted" data-testid="solver-contingency-at-max">{AT_MAX}</p>}
      {error && <p className="text-[10px] text-danger" role="alert" data-testid="solver-contingency-error">{error}</p>}
    </div>
  )
}

function omit(e: ContingencyScenario, k: NumKey): ContingencyScenario {
  const next = { ...e }
  delete next[k]
  return next
}
