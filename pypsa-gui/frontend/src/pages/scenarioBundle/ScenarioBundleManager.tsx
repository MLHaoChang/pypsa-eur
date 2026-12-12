// "Three futures" (DC chain 31 PR B): the one manager for a project's scenario
// bundle. Expert shows it under the Scenarios tree's bundle node; Guided opens
// it compact from the Improve card (comparison first, overrides folded).
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ACTIVE_RUN_STATUSES, scenarioBundleApi, scenarioBundleKey,
  type BundleFork, type BundleView, type Comparison, type Overrides,
} from '../../api/scenarioBundle'
import { Btn, Tag } from '../../components/PageKit'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { useUIStore } from '../../store/uiStore'
import { readOnlyMessage, READ_ONLY_MUTATION_MESSAGE } from '../../utils/mutationGuard'
import {
  costWords, failureBanner, failureRow, fromPercent, labelled, OUT_OF_DATE, OVERRIDE_LABELS,
  BLANK_HINT, MAKING_REASON, memberWords, overridesProblemWords, planningOutOfDate, reasonWords, runWords, RUNNING_REASON, skippedSentence, stepWords, toPercent,
  type Tone,
} from './bundleWords'

const POLL_MS = 2000

/** The server's own sentence, never axios or Python text (UX (41) 4). */
function serverSentence(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string') return labelled(detail)
  if (detail && typeof detail === 'object' && 'message' in detail) {
    return labelled(String((detail as { message: unknown }).message))
  }
  return fallback
}

const TAG_TONE: Record<Tone, 'ok' | 'warn' | 'err' | 'neutral' | 'accent'> = {
  ok: 'ok', warn: 'warn', bad: 'err', neutral: 'neutral', busy: 'accent',
}

/** Poll every 2 s while a run is active; stop on any other status. */
export function pollMs(view: BundleView | undefined): number | false {
  if (view?.bundle?.status === 'creating') return POLL_MS
  const s = view?.bundle?.run?.status
  return s && ACTIVE_RUN_STATUSES.includes(s) ? POLL_MS : false
}

export function useScenarioBundle(project: string | null) {
  return useQuery({
    queryKey: scenarioBundleKey(project),
    queryFn: () => scenarioBundleApi.get(project ?? ''),
    enabled: !!project,
    refetchInterval: q => pollMs(q.state.data as BundleView | undefined),
  })
}

export default function ScenarioBundleManager({ project, compact = false, readOnlyReason }: {
  project: string
  compact?: boolean
  /** Why writes are off (read-only project), shown as text; null when they are
   *  on. Left out, it is the current project's own lock reason. */
  readOnlyReason?: string | null
}) {
  const qc = useQueryClient()
  const storeReason = useUIStore(s => (s.readOnly && s.currentProject === project
    ? readOnlyMessage(s.readOnlyReason) ?? READ_ONLY_MUTATION_MESSAGE : null))
  const { data, isLoading, isError, error } = useScenarioBundle(project)
  const [actionError, setActionError] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  // Every view of a bundle (Guided by name, Expert by id) reads fresh.
  const refresh = () => qc.invalidateQueries({ queryKey: ['scenarioBundle'] })
  const act = (fn: () => Promise<unknown>, fallback: string) => ({
    mutationFn: fn,
    onMutate: () => setActionError(null),
    onError: (e: unknown) => setActionError(serverSentence(e, fallback)),
    onSettled: refresh,
  })
  const create = useMutation(act(() => scenarioBundleApi.create(project), 'The three futures could not be made.'))
  const run = useMutation(act(() => scenarioBundleApi.run(project), 'The three futures could not start.'))
  const abort = useMutation(act(() => scenarioBundleApi.abort(project), 'The run could not be stopped.'))
  const remove = useMutation(act(() => scenarioBundleApi.remove(project), 'The three futures could not be deleted.'))

  if (isLoading) return <p role="status" className="text-[11px] text-muted">Loading the three futures…</p>
  if (isError || !data) {
    return <p role="alert" className="text-[11px] text-danger">{serverSentence(error, 'The three futures cannot be read.')}</p>
  }
  if (data.problem) {
    return (
      <p role="alert" data-testid="bundle-problem" className="text-[11px] text-danger">
        The three futures cannot be read: {labelled(data.problem)}
      </p>
    )
  }
  const writeBlocked = readOnlyReason !== undefined ? readOnlyReason : storeReason
  if (!data.bundle) {
    return (
      <div data-testid="bundle-empty" className="flex flex-col gap-2 text-[11px]">
        <p className="text-muted">
          Compare the plan under three futures: each is a copy of this project with its own
          stress member, load growth and fuel price, run through the study chain.
        </p>
        <div>
          <Btn variant="primary" data-testid="bundle-create" disabled={!!writeBlocked || create.isPending}
            onClick={() => create.mutate()}>Make three futures</Btn>
        </div>
        {writeBlocked && <p className="text-muted">{writeBlocked}</p>}
        {actionError && <p role="alert" className="text-danger">{actionError}</p>}
      </div>
    )
  }

  const runRec = data.bundle.run ?? null
  const making = data.bundle.status === 'creating'
  const active = making || (!!runRec && ACTIVE_RUN_STATUSES.includes(runRec.status))
  const rw = runRec ? runWords(runRec.status) : null
  const banner = runRec ? failureBanner(runRec, data.forks) : null
  const runDisabledReason = writeBlocked ?? (making ? MAKING_REASON : active ? RUNNING_REASON : null)
  const comparison = (
    <ComparisonTable comparison={data.comparison} forks={data.forks} />
  )
  const overrides = (
    <div className={compact ? 'flex flex-col gap-2' : 'grid grid-cols-3 gap-2'}>
      {data.forks.map(f => (
        <FutureColumn key={f.slot} project={project} fork={f} view={data}
          step={runRec?.steps?.[String(f.slot)]?.status ?? null}
          locked={active || !!writeBlocked} onSaved={refresh} />
      ))}
    </div>
  )

  return (
    <div data-testid="bundle-manager" className="flex flex-col gap-3 text-[11px]">
      <div className="flex flex-wrap items-center gap-2">
        <Btn variant="primary" data-testid="bundle-run" disabled={!!runDisabledReason || run.isPending}
          onClick={() => run.mutate()}>{runRec ? 'Run again' : 'Run the three futures'}</Btn>
        {active && !making && (
          <Btn data-testid="bundle-abort" disabled={abort.isPending} onClick={() => abort.mutate()}>Stop</Btn>
        )}
        <Btn data-testid="bundle-delete" disabled={active || !!writeBlocked || remove.isPending}
          onClick={() => setConfirmDelete(true)}>Delete the three futures</Btn>
      </div>
      <div role="status" data-testid="bundle-status" className="flex flex-wrap items-center gap-2">
        {runDisabledReason && <span data-testid="bundle-run-reason" className="text-muted">{runDisabledReason}</span>}
        {rw && !active && (
          <>
            <span data-testid="bundle-run-chip"><Tag tone={TAG_TONE[rw.tone]}>{rw.text}</Tag></span>
            {runRec?.reason && runRec.status !== 'done_with_failures' && (
              <span className="text-muted">{reasonWords(runRec.reason)}</span>
            )}
          </>
        )}
        {!runRec && <span className="text-muted">Not run yet.</span>}
      </div>
      {banner && runRec && (
        <div data-testid="bundle-failures" className="rounded-control border border-warn px-3 py-2 text-warn">
          <p className="font-semibold">{banner}</p>
          <ul className="mt-1">
            {(runRec.failed ?? []).map(f => (
              <li key={f.slot} data-testid="bundle-failure-row">{failureRow(f, data.forks)}</li>
            ))}
          </ul>
        </div>
      )}
      {actionError && <p role="alert" data-testid="bundle-action-error" className="text-danger">{actionError}</p>}
      {compact ? (
        <>
          {comparison}
          <details data-testid="bundle-overrides-fold" className="group">
            <summary className="cursor-pointer list-none text-text">
              <span aria-hidden className="group-open:hidden">▸ </span>
              <span aria-hidden className="hidden group-open:inline">▾ </span>
              What each future assumes
            </summary>
            <div className="mt-2">{overrides}</div>
          </details>
        </>
      ) : (
        <>
          {overrides}
          {comparison}
        </>
      )}
      <ConfirmDialog
        open={confirmDelete}
        title="Delete the three futures?"
        message="This deletes the three copies and their results. The project itself stays."
        confirmLabel="Delete"
        danger
        pending={remove.isPending}
        onConfirm={() => { setConfirmDelete(false); remove.mutate() }}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  )
}

function ComparisonTable({ comparison, forks }: { comparison: Comparison | null; forks: BundleFork[] }) {
  if (!comparison) return null
  const stale = forks.some(f => planningOutOfDate(f.chain?.stages))
  // The skipped-stage sentence once, above the table, when every row shares it.
  const sentences = comparison.rows.map(r => skippedSentence(r.skipped_stages ?? []))
  const shared = sentences.length > 1 && sentences.every(s => s && s === sentences[0]) ? sentences[0] : null
  return (
    <section data-testid="bundle-comparison" aria-label="Lowest lifecycle cost">
      <h3 className="text-[11px] font-semibold text-text">Lowest lifecycle cost</h3>
      {/* Out of date: the sentence in place of the table, never stale ranks (UX (41) 8). */}
      {stale ? <p data-testid="bundle-out-of-date" className="text-warn">{OUT_OF_DATE}</p> : <>
      {comparison.refused && (
        <p data-testid="bundle-refused" className="text-muted">{reasonWords(comparison.refused.message)}</p>
      )}
      <p data-testid="bundle-judged" className="text-muted">Judged {comparison.judged} of {forks.length}</p>
      {shared && <p data-testid="bundle-skipped-shared" className="text-muted">{shared}</p>}
      <table className="mt-1 w-full border-collapse">
        <thead>
          <tr className="text-muted">
            <th scope="col" className="py-0.5 pr-3 text-left font-normal">Rank</th>
            <th scope="col" className="py-0.5 pr-3 text-left font-normal">Future</th>
            <th scope="col" className="py-0.5 text-right font-normal whitespace-nowrap">Lifecycle cost (€)</th>
          </tr>
        </thead>
        <tbody>
          {comparison.rows.map(r => {
            const skipped = shared ? null : skippedSentence(r.skipped_stages ?? [])
            return (
              <tr key={r.option_id} data-testid="bundle-row" className="align-top border-t border-border">
                <td className="py-0.5 pr-3 text-left whitespace-nowrap">{r.rank ?? 'Not ranked'}</td>
                <td className="py-0.5 pr-3 text-left">
                  <div>{r.label}</div>
                  {skipped && <div className="text-muted">{skipped}</div>}
                </td>
                <td className={r.cost != null ? 'py-0.5 text-right font-mono whitespace-nowrap' : 'py-0.5 text-left text-muted'}>
                  {r.cost != null ? costWords(r.cost) : reasonWords(r.reason)}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      </>}
    </section>
  )
}

/** DC COH 03: the availability target in the Goal's own measure, hours per
 *  year: (1 − target) × 8,760 h. Nothing while the field is blank or not a
 *  percentage. */
function AvailabilityHours({ id, percent }: { id: string; percent: string }) {
  const p = Number(percent)
  if (!percent.trim() || !Number.isFinite(p) || p < 0 || p > 100) return null
  const hours = Number((((100 - p) / 100) * 8760).toPrecision(3))
  return <span data-testid={`${id}-hours`} className="text-muted">About {hours} h/yr unavailable</span>
}

type Draft = { stress_member: string; load_growth: string; fuel_price: string; availability_target: string }

const toDraft = (o: Overrides): Draft => ({
  stress_member: o.stress_member ?? '',
  load_growth: o.load_growth != null ? String(o.load_growth) : '',
  fuel_price: o.fuel_price != null ? String(o.fuel_price) : '',
  availability_target: o.availability_target != null ? String(toPercent(o.availability_target)) : '',
})

/** The block the PATCH sends: every set field, the availability back to a fraction. */
export function fromDraft(d: Draft): Overrides {
  const out: Overrides = {}
  if (d.stress_member) out.stress_member = d.stress_member
  if (d.load_growth.trim()) out.load_growth = Number(d.load_growth)
  if (d.fuel_price.trim()) out.fuel_price = Number(d.fuel_price)
  if (d.availability_target.trim()) out.availability_target = fromPercent(Number(d.availability_target))
  return out
}

/** Equal blocks: the PATCH is sent only on a real change (GK B (83) 3). */
export function sameOverrides(a: Overrides, b: Overrides): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]) as Set<keyof Overrides>
  for (const k of keys) if (a[k] !== b[k]) return false
  return true
}

function FutureColumn({ project, fork, view, step, locked, onSaved }: {
  project: string
  fork: BundleFork
  view: BundleView
  step: string | null
  locked: boolean
  onSaved: () => void
}) {
  const [draft, setDraft] = useState<Draft>(() => toDraft(fork.overrides))
  const [error, setError] = useState<string | null>(null)
  const key = JSON.stringify(fork.overrides)
  // Re-seed the fields when the saved block changes (keyed by its JSON).
  useEffect(() => { setDraft(toDraft(fork.overrides)) }, [key])
  const save = useMutation({
    mutationFn: (o: Overrides) => scenarioBundleApi.setOverrides(project, fork.slot, o),
    onMutate: () => setError(null),
    onError: (e: unknown) => setError(serverSentence(e, `${fork.name}: the change was not saved.`)),
    onSettled: onSaved,
  })
  const next = fromDraft(draft)
  const changed = !sameOverrides(next, fork.overrides)
  const bounds = view.override_bounds ?? {}
  const members = view.stress_members ?? null
  const num = (k: 'load_growth' | 'fuel_price' | 'availability_target') => {
    const b = bounds[k]
    const pct = k === 'availability_target'
    const id = `bundle-${fork.slot}-${k}`
    return (
      <label htmlFor={id} className="flex flex-col gap-0.5">
        <span className="text-muted">{OVERRIDE_LABELS[k]}</span>
        <input id={id} data-testid={id} type="number" inputMode="decimal" disabled={locked}
          step={pct ? 0.01 : 0.05}
          min={b ? (pct ? toPercent(b[0]) : b[0]) : undefined}
          max={b ? (pct ? toPercent(b[1]) : b[1]) : undefined}
          placeholder={BLANK_HINT}
          value={draft[k]} onChange={e => setDraft(d => ({ ...d, [k]: e.target.value }))}
          className="h-[26px] rounded-control border border-border bg-bg px-2 font-mono text-text" />
        {pct && <AvailabilityHours id={id} percent={draft[k]} />}
      </label>
    )
  }
  return (
    <div data-testid={`bundle-future-${fork.slot}`} className="flex flex-col gap-1.5 rounded-control border border-border p-2">
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-text">{fork.name}</span>
        {step && <span className="text-muted">{stepWords(step)}</span>}
      </div>
      {!fork.exists && <p className="text-warn">This future's copy was deleted.</p>}
      {fork.overrides_problem && (
        <p role="alert" data-testid={`bundle-${fork.slot}-problem`} className="text-danger">{overridesProblemWords(fork.overrides_problem)}</p>
      )}
      <label htmlFor={`bundle-${fork.slot}-stress_member`} className="flex flex-col gap-0.5">
        <span className="text-muted">{OVERRIDE_LABELS.stress_member}</span>
        <select id={`bundle-${fork.slot}-stress_member`} data-testid={`bundle-${fork.slot}-stress_member`}
          disabled={locked || !members} value={draft.stress_member}
          onChange={e => setDraft(d => ({ ...d, stress_member: e.target.value }))}
          className="h-[26px] rounded-control border border-border bg-bg px-1 text-text">
          <option value="">No stress event</option>
          {(members ?? (draft.stress_member ? [draft.stress_member] : [])).map(m => <option key={m} value={m}>{memberWords(m)}</option>)}
        </select>
        {!members && <span className="text-muted">The stress members cannot be read.</span>}
      </label>
      {num('load_growth')}
      {num('fuel_price')}
      {num('availability_target')}
      {error && <p role="alert" data-testid={`bundle-${fork.slot}-error`} className="text-danger">{error}</p>}
      <div>
        <Btn data-testid={`bundle-${fork.slot}-save`} disabled={locked || !changed || save.isPending}
          onClick={() => { if (changed) save.mutate(next) }}>Save</Btn>
      </div>
    </div>
  )
}
