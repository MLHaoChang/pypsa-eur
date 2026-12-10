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

/** A refusal in plain words: a criterion id by its label. */
export function refusalText(err: unknown): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  const raw = formatApiDetail(detail, 'The study basis could not be saved')
  const named = raw.replace(/\bcriterion (\w+)/g, (m, id: string) => CRITERION_LABEL[id] ?? m)
  return named.charAt(0).toUpperCase() + named.slice(1)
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
export function CriterionEditor({ id, c, onClose }: { id: string, c: StudyCriterion, onClose: () => void }) {
  const band = Array.isArray(c.value)
  const [low, setLow] = useState(band ? String((c.value as [number, number])[0]) : String(c.value ?? ''))
  const [high, setHigh] = useState(band ? String((c.value as [number, number])[1]) : '')
  const [note, setNote] = useState('')
  const save = useBasisWrite(
    (project, value: StudyCriterion['value']) => studyBasisApi.putCriterion(project, id, value, note.trim()),
    onClose,
  )
  const a = toNumber(low)
  const b = toNumber(high)
  const value: StudyCriterion['value'] = band ? (a !== null && b !== null ? [a, b] : null) : a
  const ready = value !== null && note.trim() !== '' && !save.isPending
  const label = CRITERION_LABEL[id] ?? id
  const unit = unitWords(c.unit)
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
      {save.isError && (
        <p role="alert" data-testid={`study-basis-edit-${id}-error`} className="text-danger">
          {refusalText(save.error)}
        </p>
      )}
      <div className="flex items-center gap-2">
        <button type="submit" data-testid={`study-basis-edit-${id}-save`} className={SAVE} disabled={!ready}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        <button type="button" data-testid={`study-basis-edit-${id}-cancel`} className={CANCEL} onClick={onClose}>
          Cancel
        </button>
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
  const save = useBasisWrite((project, b: StudyBoundary) => studyBasisApi.putBoundary(project, b), onClose)
  const submit = () => save.mutate({ ...boundary, assets_in: lines(assetsIn), assets_out: lines(assetsOut), grid_role: role })
  return (
    <form data-testid="study-basis-boundary-edit" className="flex flex-col gap-1.5 text-[11px]"
      onSubmit={e => { e.preventDefault(); if (!save.isPending) submit() }}>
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
      {save.isError && (
        <p role="alert" data-testid="study-basis-boundary-edit-error" className="text-danger">{refusalText(save.error)}</p>
      )}
      <div className="flex items-center gap-2">
        <button type="submit" data-testid="study-basis-boundary-edit-save" className={SAVE} disabled={save.isPending}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
        <button type="button" data-testid="study-basis-boundary-edit-cancel" className={CANCEL} onClick={onClose}>
          Cancel
        </button>
      </div>
    </form>
  )
}
