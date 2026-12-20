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
import { useQuery } from '@tanstack/react-query'
import type { ContingencyScenario, SolverConfig } from '../../api/types'
import { resultsApi, type CommonCausePayload } from '../../api/simulation'
import { plainNameOf } from '../../catalogue/displayPlainNames'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'

export const EVENTS_TITLE = plainNameOf('reliability', 'contingency_scenarios') ?? 'Normal and emergency events'
export const KINDS: { value: ContingencyScenario['kind']; label: string }[] = [
  { value: 'grid_loss', label: 'Grid loss' },
  { value: 'unit_trip', label: 'Unit trip' },
  { value: 'fuel_interruption', label: 'Fuel interruption' },
  { value: 'common_cause', label: 'Common-cause group' },
]
export const NO_EVENTS = 'No events. The run plans for normal operation only.'
export const WORDS = { kind: 'Event', frequency: 'Frequency', duration: 'Duration', name: 'Name', group: 'Group' }
/** Field labels, with units written as Response time writes them. */
export const LABELS = {
  frequency_per_year: `${WORDS.frequency} (per year)`,
  duration_h: `${WORDS.duration} (h)`,
  name: `${WORDS.name} (optional)`,
}
export const NO_GROUPS = 'No common-cause groups yet. Add them under Common-cause groups, then pick one here.'
/** Whole-sentence refusals, each opening with the field's label. */
export const REFUSAL = {
  frequency_per_year: (i: number) => `Frequency must be above 0 per year in event ${i + 1}.`,
  duration_h: (i: number) => `Duration must be above 0 h in event ${i + 1}.`,
  group: (i: number) => `Group must be one of the project's common-cause groups in event ${i + 1}.`,
  name: (i: number, n: string) => `Name "${n}" is already used by another event; give event ${i + 1} its own name.`,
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
export function eventProblem(e: ContingencyScenario, i: number, groups?: string[] | null): string | null {
  for (const k of NUM_KEYS) {
    const v = e[k]
    if (v == null) {
      if (e.kind !== 'common_cause') return REFUSAL[k](i)
    } else if (!Number.isFinite(v) || v <= 0) {
      return REFUSAL[k](i)
    }
  }
  // The engine matches the group by name to the project's saved groups; once they have loaded, any other is refused.
  if (e.kind === 'common_cause' && (!e.group || (groups != null && !groups.includes(e.group)))) return REFUSAL.group(i)
  return null
}

/** The first refusal over the list: each event's own, then a name two events share (the engine refuses it). */
export function listProblem(events: ContingencyScenario[], groups?: string[] | null): string | null {
  const own = events.map((e, i) => eventProblem(e, i, groups)).find(p => p)
  if (own) return own
  const seen = new Set<string>()
  for (const [i, e] of events.entries()) {
    const n = effectiveName(e)
    if (seen.has(n)) return REFUSAL.name(i, n)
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
  const project = useUIStore(s => s.currentProject)
  // The project's saved common-cause groups (the same read as the Common-cause groups section).
  const cc = useQuery<CommonCausePayload>({
    queryKey: nk(project, 'results', 'fmeca', 'common_cause'),
    queryFn: () => resultsApi.getCommonCause(),
    retry: false,
    enabled: events.some(e => e.kind === 'common_cause'),
  })
  const groups = cc.data ? cc.data.groups.map(g => g.name) : null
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
    ? REFUSAL[bad.endsWith('duration_h') ? 'duration_h' : 'frequency_per_year'](Number(bad.split(':')[0]))
    : listProblem(events, groups)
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
        long it lasts.
      </p>
      <p className="text-[10px] text-muted" data-testid="solver-contingency-hint">
        The run picks which assets go out from the event's kind, so there is no asset to choose.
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
                <select data-testid="solver-contingency-group" value={e.group ?? ''} className={`w-36 ${field}`}
                  onChange={ev => edit(i, { group: ev.target.value || undefined })}>
                  <option value="">{cc.isLoading ? 'Loading groups…' : 'Choose a group'}</option>
                  {(groups ?? []).map(g => <option key={g} value={g}>{g}</option>)}
                  {e.group && groups != null && !groups.includes(e.group) && (
                    <option value={e.group}>{e.group} (not in this project)</option>
                  )}
                </select>
                {groups != null && groups.length === 0 && (
                  <span className="text-[10px] text-muted" data-testid="solver-contingency-no-groups">{NO_GROUPS}</span>
                )}
                {cc.isError && (
                  <span className="text-[10px] text-warn" data-testid="solver-contingency-groups-unread">
                    The project's common-cause groups could not be read.
                  </span>
                )}
              </label>
            )}
            {(['frequency_per_year', 'duration_h'] as const).map(k => (
              <label key={k} className="flex flex-col gap-1">
                <span className="text-[10px] text-muted">{LABELS[k]}</span>
                <input type="number" step="any" data-testid={`solver-contingency-${k}`}
                  value={shown(k)} placeholder={common ? "Group's rate" : undefined}
                  aria-invalid={typed[`${i}:${k}`] !== undefined ? true : undefined}
                  onChange={ev => num(i, k, ev.target.value, !!ev.target.validity?.badInput)}
                  className={`w-24 font-mono ${field}`} />
              </label>
            ))}
            <label className="flex flex-col gap-1">
              <span className="text-[10px] text-muted">{LABELS.name}</span>
              <input type="text" data-testid="solver-contingency-name" value={e.name ?? ''} maxLength={80} className={`w-32 ${field}`}
                onChange={ev => edit(i, { name: ev.target.value || undefined })} />
            </label>
            <button type="button" data-testid="solver-contingency-remove" onClick={() => remove(i)}
              aria-label={`Remove ${e.name || KINDS.find(k => k.value === e.kind)?.label || `event ${i + 1}`}`}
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
