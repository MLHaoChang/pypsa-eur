// The study basis's writes in Expert (DC chain 40b S2b): a per-criterion
// override with a required why, and the system boundary. Each PUT answers the
// basis as GET reads it; a refusal shows on the row it belongs to and stores
// nothing. The settings' criteria are never edited here: they are set in Goal
// or the finance settings (owner decision DC40B-BASIS-1).
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { studyBasisApi, type StudyBoundary, type StudyCriterion } from '../../api/studyChain'
import { formatApiDetail } from '../../api/client'
import { useUIStore } from '../../store/uiStore'
import { CRITERION_LABEL, GRID_ROLE_WORDS, unitWords } from './studyBasisWords'

const INPUT = 'bg-bg border border-border rounded px-2 py-1 text-[11px] font-mono text-text focus:outline-none focus:border-accent'
const SAVE = 'px-2 py-1 bg-accent text-white rounded text-[11px] font-medium hover:bg-accent/90 disabled:opacity-40'
const CANCEL = 'px-2 py-1 text-[11px] text-muted hover:text-text'

/** The criteria Expert can override: every criterion but the settings' four. */
const SET_ELSEWHERE: readonly string[] = ['availability', 'co2', 'cfe', 'cost_basis']
export function isOverridable(id: string): boolean {
  return !SET_ELSEWHERE.includes(id)
}

const BOUNDARY_FIELD: Record<string, string> = {
  assets_in: 'Assets in the model',
  assets_out: 'Assets left out',
}

/** A refusal in plain words (UX 43): a criterion or boundary field by its label,
 *  and a range refusal as what to enter ("enter a value from 0 to 100 %"). */
export function refusalText(err: unknown, unit = ''): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  const raw = formatApiDetail(detail, 'The study basis could not be saved')
  const u = unit ? ` ${unit}` : ''
  const text = raw
    .replace(/the value is outside (\S+) to (\S+)$/, (_m, lo: string, hi: string) => `enter a value from ${lo} to ${hi}${u}`)
    .replace(/the band is outside (\S+) to (\S+)$/, (_m, lo: string, hi: string) => `enter a band within ${lo} to ${hi}${u}`)
    .replace(/\bcriterion (\w+)/g, (m, id: string) => CRITERION_LABEL[id] ?? m)
    .replace(/^boundary (assets_in|assets_out) must be a list of names$/, (_m, f: string) => `${BOUNDARY_FIELD[f]}: enter one name per line`)
    .replace(/^the boundary: a change says why \(note\)$/, 'Why: say why the boundary changed')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** After a write: the basis and every study-chain view (a stage that judged the criterion goes out of date). */
function useBasisWrite<T>(write: (project: string, arg: T) => Promise<unknown>, onDone: () => void) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (arg: T) => write(project as string, arg),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['study-chain', project] })
      onDone()
    },
  })
}

function toNumber(text: string): number | null {
  if (text.trim() === '') return null
  const n = Number(text)
  return Number.isFinite(n) ? n : null
}

/** The edit row under a criterion: the value (a band takes both ends) and why. */
export function CriterionEditor({ id, c, overridden, onClose }: {
  id: string, c: StudyCriterion, overridden: boolean, onClose: () => void
}) {
  const band = Array.isArray(c.value)
  const [low, setLow] = useState(band ? String((c.value as [number, number])[0]) : String(c.value ?? ''))
  const [high, setHigh] = useState(band ? String((c.value as [number, number])[1]) : '')
  const [note, setNote] = useState('')
  const save = useBasisWrite(
    (project, value: StudyCriterion['value']) => studyBasisApi.putCriterion(project, id, value, note.trim()),
    onClose,
  )
  const reset = useBasisWrite((project, _: null) => studyBasisApi.deleteCriterion(project, id), onClose)
  const a = toNumber(low)
  const b = toNumber(high)
  const value: StudyCriterion['value'] = band ? (a !== null && b !== null ? [a, b] : null) : a
  const busy = save.isPending || reset.isPending
  const ready = value !== null && note.trim() !== '' && !busy
  const label = CRITERION_LABEL[id] ?? id
  const unit = unitWords(c.unit)
  // An empty or unparsable end is named before Save (UX 43), in the refusal's own pattern.
  const unparsed = band ? (a === null ? 'lower end' : b === null ? 'upper end' : null) : (a === null ? 'value' : null)
  const error = save.isError ? save.error : reset.isError ? reset.error : null
  return (
    <form data-testid={`study-basis-edit-${id}`} className="flex flex-col gap-1.5 py-1.5"
      onSubmit={e => { e.preventDefault(); if (ready) save.mutate(value) }}>
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-1">
          <span className="text-muted">{band ? 'From' : 'Value'}</span>
          <input data-testid={`study-basis-edit-${id}-value`} aria-label={band ? `${label}, lower end` : label}
            inputMode="decimal" className={`${INPUT} w-20`} value={low} onChange={e => setLow(e.target.value)} />
        </label>
        {band && (
          <label className="flex items-center gap-1">
            <span className="text-muted">to</span>
            <input data-testid={`study-basis-edit-${id}-high`} aria-label={`${label}, upper end`}
              inputMode="decimal" className={`${INPUT} w-20`} value={high} onChange={e => setHigh(e.target.value)} />
          </label>
        )}
        {unit && <span className="text-muted">{unit}</span>}
      </div>
      <label className="flex items-center gap-1">
        <span className="text-muted">Why</span>
        <input data-testid={`study-basis-edit-${id}-note`} aria-label={`Why ${label} is set to this value`}
          aria-required="true" required placeholder="Required: the source or reason for this value"
          className={`${INPUT} flex-1 font-sans`} value={note} onChange={e => setNote(e.target.value)} />
      </label>
      {unparsed && (
        <p data-testid={`study-basis-edit-${id}-hint`} className="text-muted">
          {label}: enter a number for the {unparsed}{unit ? ` in ${unit}` : ''}
        </p>
      )}
      {error && (
        <p role="alert" data-testid={`study-basis-edit-${id}-error`} className="text-danger">
          {refusalText(error, unit)}
        </p>
      )}
      <div className="flex items-center gap-2">
        <button type="submit" data-testid={`study-basis-edit-${id}-save`} className={SAVE} disabled={!ready}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        <button type="button" data-testid={`study-basis-edit-${id}-cancel`} className={CANCEL} onClick={onClose}>
          Cancel
        </button>
        {overridden && (
          <button type="button" data-testid={`study-basis-edit-${id}-reset`} className={`${CANCEL} ml-auto`}
            disabled={busy} onClick={() => reset.mutate(null)}>
            {reset.isPending ? 'Putting back…' : 'Use the template default'}
          </button>
        )}
      </div>
    </form>
  )
}

function lines(text: string): string[] {
  return text.split('\n').map(s => s.trim()).filter(Boolean)
}

/** The boundary's edit form: assets in and out (one per line) and the grid role.
 *  The point of connection is kept as stored. */
export function BoundaryEditor({ boundary, onClose }: { boundary: StudyBoundary, onClose: () => void }) {
  const [assetsIn, setAssetsIn] = useState(boundary.assets_in.join('\n'))
  const [assetsOut, setAssetsOut] = useState(boundary.assets_out.join('\n'))
  const [role, setRole] = useState<StudyBoundary['grid_role']>(boundary.grid_role)
  const [note, setNote] = useState('')
  const save = useBasisWrite(
    (project, b: StudyBoundary) => studyBasisApi.putBoundary(project, b, note.trim()), onClose,
  )
  const { note: _old, ...kept } = boundary
  const ready = note.trim() !== '' && !save.isPending
  const submit = () => save.mutate({ ...kept, assets_in: lines(assetsIn), assets_out: lines(assetsOut), grid_role: role })
  return (
    <form data-testid="study-basis-boundary-edit" className="flex flex-col gap-1.5 text-[11px]"
      onSubmit={e => { e.preventDefault(); if (ready) submit() }}>
      <label className="flex flex-col gap-0.5">
        <span className="text-muted">Assets in the model, one per line</span>
        <textarea data-testid="study-basis-boundary-edit-in" rows={3} className={`${INPUT} font-sans`}
          value={assetsIn} onChange={e => setAssetsIn(e.target.value)} />
      </label>
      <label className="flex flex-col gap-0.5">
        <span className="text-muted">Assets left out, one per line</span>
        <textarea data-testid="study-basis-boundary-edit-out" rows={3} className={`${INPUT} font-sans`}
          value={assetsOut} onChange={e => setAssetsOut(e.target.value)} />
      </label>
      <label className="flex items-center gap-2">
        <span className="text-muted">Grid role</span>
        <select data-testid="study-basis-boundary-edit-role" className={`${INPUT} font-sans`} value={role}
          onChange={e => setRole(e.target.value as StudyBoundary['grid_role'])}>
          {(Object.keys(GRID_ROLE_WORDS) as StudyBoundary['grid_role'][]).map(r => (
            <option key={r} value={r}>{GRID_ROLE_WORDS[r]}</option>
          ))}
        </select>
      </label>
      <label className="flex items-center gap-1">
        <span className="text-muted">Why</span>
        <input data-testid="study-basis-boundary-edit-note" aria-label="Why the boundary changed"
          aria-required="true" required placeholder="Required: the source or reason for this change"
          className={`${INPUT} flex-1 font-sans`} value={note} onChange={e => setNote(e.target.value)} />
      </label>
      {save.isError && (
        <p role="alert" data-testid="study-basis-boundary-edit-error" className="text-danger">{refusalText(save.error)}</p>
      )}
      <div className="flex items-center gap-2">
        <button type="submit" data-testid="study-basis-boundary-edit-save" className={SAVE} disabled={!ready}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        <button type="button" data-testid="study-basis-boundary-edit-cancel" className={CANCEL} onClick={onClose}>
          Cancel
        </button>
      </div>
    </form>
  )
}
