// "Assumptions behind this result" (template-e2e 26 / 08): the inputs the verdict and cost rest on that the
// person has not stated, and the synthetic-data line. One list for Guided and Expert results; the report's
// "Template assumptions" chapter lists the same rows (template ledger rows marked assumed, then the study
// run's own defaults). Chips come from AssumedChip (#1734 / issue 13); no second label.
import { useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import ResultState from '../../../components/ResultState'
import { SkeletonLines } from '../../../components/Skeleton'
import { paramLabel } from '../../../plainNames'
import { signedMoney } from '../../../utils/money'
import { evidenceValue } from '../plainWords'
import { AssumedChip } from '../../../components/AssumedChip'
import type { EhStudyAssumption } from '../../../api/simulation'
import { useHubStudy, useHubTemplate } from '../useHubData'
import { editFor } from './WhyThisNumber'
import { dq } from '../../decision/decisionQueries'
import { studyChainApi, type AssumptionRow, type AssumptionStatus, type DataRequestProblem, type DataRequestResult } from '../../../api/studyChain'
import { DataRequestDownload } from '../../../components/downloads/DataRequestDownload'
import { Btn } from '../../../components/PageKit'
import { readOnlyMessage } from '../../../utils/mutationGuard'
import type { FlowSectionId, FlowTarget } from '../../../api/flow'
import { openCommonCauseGroups, openFlowTargetInPlace } from '../../../layout/flowNavigation'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { failedReadState } from '../../../components/ResultState'
import { BusyRead, busyRetry, isNetworkBusy } from '../../../components/BusyRead'

export const SYNTHETIC_TEXT = 'Synthetic illustrative data unless you set your own: these results are not site-specific.'

const FOLDED_AT = 5

/** A ledger value in words: money at the one money notation (`money()`), other numbers to four significant digits. */
function ledgerShown(value: string | number, unit?: string): string {
  if (typeof value === 'number' && (unit === 'EUR' || unit === '€')) return signedMoney(value, 'EUR')
  const v = typeof value === 'number' ? evidenceValue(value) : value
  return `${v}${unit ? ` ${unit}` : ''}`
}

interface Row {
  key: string, label: string, shown: string, source: string | null, note: string | null
  /** "Edit ›" for a study-run row that names its field; ledger rows have no field to open. */
  edit: { label: string, run: () => void } | null
  /** Read from the network, not a default: no "Assumed" chip. */
  derived?: boolean
}

/** What the study leaves out first, so the fold never hides it; then the ledger rows marked assumed (as the report
 *  orders them) and what the study run assumed. */
export function assumptionRows(
  ledger: { item: string, label?: string, value: string | number, unit?: string, source: string, note?: string }[] | undefined,
  run: EhStudyAssumption[] | undefined,
): Row[] {
  const out: Row[] = []
  const notCounted: Row[] = []
  for (const r of ledger ?? []) {
    if (r.source !== 'assumed') continue
    out.push({ key: `ledger/${r.item}`, label: r.label || paramLabel(r.item),
      shown: ledgerShown(r.value, r.unit), source: r.note ?? null, note: null, edit: null })
  }
  for (const r of run ?? []) {
    // Same unit rule as "Why this number": a single named entity is the unit whose field opens.
    const edit = editFor(r, r.entity && !r.entity.includes(', ') ? r.entity : null)
    const to = r.source === 'not_modelled' || r.source === 'derived' ? notCounted : out
    to.push({ key: `run/${r.key}`, label: r.label, shown: r.shown, source: r.reason, note: null, edit, derived: r.source === 'derived' })
  }
  return [...notCounted, ...out]
}

/** True while the data stands on a synthetic load shape: the library's `LoadProfileInfo.synthetic` for the
 *  ledger's "load shape" profile. A disclosure never hides on a lookup miss: with no library, or a profile id the
 *  library does not know, the old rule (a ledger row still assumed or illustrative) decides. Without a template
 *  there is no ledger, so any synthetic profile in the library discloses. */
function useSyntheticLoad(ledger: { item: string, value: string | number, source: string }[] | undefined, hasTemplate: boolean): boolean {
  const project = useUIStore(s => s.currentProject)
  const lib = useQuery({ ...dq.library(project as string), enabled: !!project })
  const profiles = lib.data?.load_profiles
  if (!hasTemplate) return !!profiles?.some(p => p.synthetic)
  const stated = (ledger ?? []).find(r => r.item === 'load shape')?.value
  const known = profiles?.find(p => p.profile_id === stated)
  return known ? known.synthetic : (ledger ?? []).some(r => r.source === 'assumed' || r.source === 'illustrative')
}

export function AssumptionsBehindResult({ testId = 'results-assumptions' }: { testId?: string }) {
  const { template } = useHubTemplate()
  const { study } = useHubStudy()
  const [open, setOpen] = useState(false)
  const synthetic = useSyntheticLoad(template?.ledger, !!template)
  // A project without a template marker still lists what its study run assumed.
  const studyRows = Array.isArray(study?.assumptions) ? study.assumptions : undefined
  if (!template && !studyRows) return null
  const rows = assumptionRows(template?.ledger, studyRows)
  const notRecorded = !!study && study.status !== 'running' && study.assumptions === undefined
  return (
    <div data-testid={testId} className="flex flex-col gap-1 text-[11.5px]">
      {synthetic && <p data-testid={`${testId}-synthetic`} className="text-muted">{SYNTHETIC_TEXT}</p>}
      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">
        Assumptions behind this result ({rows.length})
      </span>
      {rows.length === 0 ? (
        <p data-testid={`${testId}-none`} className="text-muted">
          {notRecorded ? 'This study did not record the defaults it assumed. Run it again to list them.' : 'No assumed inputs.'}
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {(open ? rows : rows.slice(0, FOLDED_AT)).map(r => (
            <li key={r.key} data-testid={`${testId}-row`} className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-text">{r.label}: {r.shown}</span>
              {!r.derived && <AssumedChip source={r.source} note={r.note} testId={`${testId}-chip`} />}
              {r.edit && (
                <button type="button" data-testid={`${testId}-edit`} onClick={r.edit.run}
                  className="whitespace-nowrap text-[11px] text-link underline underline-offset-2">{r.edit.label}</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {rows.length > FOLDED_AT && (
        <button type="button" data-testid={`${testId}-toggle`} onClick={() => setOpen(o => !o)}
          className="self-start">
          {open ? <span className="underline">▾ Show fewer</span>
            : <><span className="text-muted">▸ ({rows.length - FOLDED_AT} more)</span> <span className="text-text underline">Show all</span></>}
        </button>
      )}
    </div>
  )
}

// ── "What we assumed" (DC chain 05): the service's merged rows, one list for Guided and Expert ──

/** The chain's step titles; never the engine's stage ids. */
export const STAGE_WORDS: Record<string, string> = {
  inputs: 'Inputs', load: 'Load', time_base: 'Time base', ram: 'Reliability', planning: 'Planning',
  dispatch: 'Dispatch', dynamics: 'Dynamics', report: 'Report',
}
/** The app's words for a provenance (AssumedChip's "Assumed" / "Stated"). */
export const PROVENANCE_WORDS: Record<string, string> = {
  assumed: 'Assumed', user: 'Stated', library: 'Library', imported: 'Imported', measured: 'Measured',
  'client-supplied': 'Client-supplied', datasheet: 'Datasheet',
}
export const MOVES_WORDS = { yes: 'Moves the result', no: 'Does not move it', unknown: 'Not tested' } as const
export const MOVES_KEY = 'Moves the result: changing it changes the answer. Not tested: nothing has checked yet. '
  + '(expected): the app expects this, no run has measured it.'

/** Measured only while a current stage record says so; a static flag is an expectation. */
export function movesWord(r: AssumptionRow): string {
  if (r.moves_result === null) return MOVES_WORDS.unknown
  const word = r.moves_result ? MOVES_WORDS.yes : MOVES_WORDS.no
  return r.moves_source === 'static' ? `${word} (expected)` : word
}

function movesClass(r: AssumptionRow): string {
  return r.moves_result === true ? 'text-warn' : 'text-muted'
}

function noteOf(r: AssumptionRow): string | null {
  if (r.unreadable) return 'Could not be read'
  if (r.conflicts_with.length) return 'Another source gives a different value'
  return null
}

export function useAssumptionRows() {
  const project = useUIStore(s => s.currentProject)
  const q = useQuery({
    queryKey: nk(project, 'study-chain', 'assumptions'),
    queryFn: () => studyChainApi.getAssumptions(project as string),
    enabled: !!project, ...busyRetry(1),
  })
  return { q, rows: q.data ?? [], isPending: q.isPending, isError: q.isError && !isNetworkBusy(q.error), error: q.error, refetch: q.refetch }
}

/** The IT load's "Data-centre set-up" block, scrolled to once its panel has mounted. */
export const DC_SETUP_ANCHOR = 'dc-setup-block'
function scrollToDcSetup(tries = 20): void {
  const el = document.querySelector(`[data-anchor="${DC_SETUP_ANCHOR}"]`)
  if (el) { el.scrollIntoView({ block: 'start' }); return }
  if (tries > 0) requestAnimationFrame(() => scrollToDcSetup(tries - 1))
}

/** The one "›" of a row: only a row with a fix target has it (rule #1252), and it edits the real input.
 *  PUE, critical share and IT load sit in the IT load's "Data-centre set-up" block; backup mode and
 *  architecture in the Assets section. */
function FixLink({ row, testId }: { row: AssumptionRow, testId: string }) {
  const guided = useUIStore(s => s.uiMode === 'guided')
  if (!row.fix) return null
  const f = row.fix
  const inLoad = f.card === 'dc_load' && f.section === 'loads'
  const target: FlowTarget = { section: f.section as FlowSectionId, panel: null,
    component: inLoad ? 'Load' : f.component || null, entity: inLoad ? 'it_load' : f.entity || null,
    field: inLoad ? null : f.field || null }
  // Failures several generators share are replaced by a common-cause group, which is no field of theirs.
  const shared = row.key.startsWith('run:shared_failures:')
  const open = () => { if (shared) { openCommonCauseGroups(); return } openFlowTargetInPlace(target); if (inLoad) scrollToDcSetup() }
  return (
    <button type="button" data-testid={testId} onClick={open}
      title={shared && guided ? `Edit ${row.label} in Expert` : `Edit ${row.label} here`} className="whitespace-nowrap text-[11px] text-link underline underline-offset-2">
      {shared && guided ? 'Edit in Expert ›' : 'Edit ›'}
    </button>
  )
}

const FOLDED = 5

/** The synthetic-data line stands once while a template default still does (as in the older list above). */
/** Pending shows a skeleton, an error says so with "Try again": the list never just vanishes. */
function LoadGate({ testId, isPending, isError, error, refetch }: { testId: string, isPending: boolean, isError: boolean, error: unknown, refetch: () => unknown }) {
  return (
    <div data-testid={testId} className="flex flex-col gap-1 text-[11.5px]">
      <SyntheticLine testId={testId} />
      {isPending
        ? <SkeletonLines what="the assumptions" testId={`${testId}-loading`} />
        : <ResultState state={failedReadState(error)} reason="The assumptions could not be read. Try again in a moment."
            action={{ label: 'Try again', onClick: () => { void refetch() } }} />}
    </div>
  )
}

function SyntheticLine({ testId }: { testId: string }) {
  const { template } = useHubTemplate()
  const synthetic = (template?.ledger ?? []).some(r => r.source === 'assumed' || r.source === 'illustrative')
  return synthetic ? <p data-testid={`${testId}-synthetic`} className="text-muted">{SYNTHETIC_TEXT}</p> : null
}


/** The words for a supplied answer's status; the sheet's own keys never print. */
export const STATUS_WORDS: Record<AssumptionStatus, string> = { confirmed: 'Confirmed', provisional: 'Provisional' }
/** An unknown key reads "—", never another state's word. */
const statusWord = (s: string) => (STATUS_WORDS as Record<string, string>)[s] ?? '—'
const provenanceWord = (p: string) => PROVENANCE_WORDS[p] ?? '—'

const sentence = (t: string) => t.charAt(0).toUpperCase() + t.slice(1)
/** "from 0 to 100", "at least 0", "at most 100"; '' when neither side is given. */
function allowedWords(a: DataRequestProblem['allowed']): string {
  const [lo, hi] = a ?? [null, null]
  if (lo != null && hi != null) return `from ${lo} to ${hi}`
  if (lo != null) return `at least ${lo}`
  if (hi != null) return `at most ${hi}`
  return ''
}
/** One refused cell in words: where it is, why, and what is allowed (once). */
export function problemLine(p: DataRequestProblem): string {
  const range = allowedWords(p.allowed)
  const why = sentence(p.problem)
  return `${p.cell}: ${range && !p.problem.includes('allowed range') ? `${why}, ${range}` : why}${why.endsWith('.') ? '' : '.'}`
}
const PROBLEMS_FOLDED = 5

/** One sentence per refusal; only a file that is not a workbook is "could not be read". */
function uploadErrorText(e: unknown): string {
  const status = (e as { response?: { status?: number } })?.response?.status
  if (status === 413) return 'That file is too large. Upload the .xlsx you downloaded here (up to 10 MB).'
  if (status === 409) {
    const kind = (e as { response?: { data?: { detail?: { error_kind?: string } } } }).response?.data?.detail?.error_kind
    return kind === 'data_request_no_template'
      ? 'This project has no template to answer. Create it from a template first.'
      : 'The project is busy or being edited by someone else. Try again in a moment.'
  }
  if (status !== 422) return 'The upload did not go through. Try again in a moment.'
  return 'That file could not be read. Upload the .xlsx you downloaded here, with the answer columns filled.'
}

/** "Download request list" / "Upload answers" (DC chain 41): the data-request workbook for the open
 *  assumptions, and its read-back. A refused cell is listed with where it is and what is allowed. */
export function DataRequestActions({ testId, openCount }: { testId: string, openCount: number }) {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const readOnlyReason = useUIStore(s => s.readOnlyReason)
  const qc = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<DataRequestResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  if (!project) return null
  const upload = async (file: File | undefined) => {
    if (!file) return
    setBusy(true); setError(null); setResult(null); setAll(false)
    try {
      setResult(await studyChainApi.uploadDataRequest(project, file))
      void qc.invalidateQueries({ queryKey: nk(project, 'study-chain', 'assumptions') })
    } catch (e) { setError(uploadErrorText(e)) }
    finally { setBusy(false) }
  }
  const lockText = readOnly ? readOnlyMessage(readOnlyReason) : null
  const problems = result?.problems ?? []
  const shownProblems = all ? problems : problems.slice(0, PROBLEMS_FOLDED)
  return (
    <div data-testid={testId} className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <DataRequestDownload project={project} openCount={openCount} testId={`${testId}-download`}
          onStart={() => setError(null)} onError={m => setError(m)} />
        <Btn type="button" data-testid={`${testId}-upload`} disabled={busy || readOnly}
          onClick={() => fileRef.current?.click()}>
          {busy ? 'Reading…' : 'Upload answers'}
        </Btn>
        <input ref={fileRef} type="file" accept=".xlsx" className="sr-only" tabIndex={-1} aria-label="Answers workbook (.xlsx)"
          data-testid={`${testId}-file`} disabled={busy || readOnly}
          onChange={e => { void upload(e.target.files?.[0]); e.target.value = '' }} />
      </div>
      {openCount === 0 && <p data-testid={`${testId}-none`} className="text-muted">Nothing is open to ask for.</p>}
      {lockText && <p data-testid={`${testId}-lock`} className="text-muted">{lockText}</p>}
      {error && <p role="alert" data-testid={`${testId}-error`} className="text-warn">{error}</p>}
      <div role="status" data-testid={`${testId}-log`} className="text-muted">
        {result && (
          <>
            <p>{result.applied} answer{result.applied === 1 ? '' : 's'} read{problems.length ? ` · ${problems.length} not used` : ''}</p>
            {problems.length > 0 && (
              <ul className="list-disc pl-4">
                {shownProblems.map(p => <li key={`${p.cell}-${p.key}`} data-testid={`${testId}-problem`}>{problemLine(p)}</li>)}
              </ul>
            )}
            {problems.length > PROBLEMS_FOLDED && (
              <button type="button" data-testid={`${testId}-problems-toggle`} onClick={() => setAll(a => !a)} className="self-start">
                {all ? <span className="underline">▾ Show fewer</span>
                  : <><span className="text-muted">▸ ({problems.length - PROBLEMS_FOLDED} more)</span> <span className="text-text underline">Show all</span></>}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  )
}

/** Guided: the assumptions that move the result first, each with its edit link. */
export function WhatWeAssumed({ testId = 'what-we-assumed' }: { testId?: string }) {
  const read = useAssumptionRows()
  return <BusyRead card="What we assumed" q={read.q}><WhatWeAssumedBody testId={testId} read={read} /></BusyRead>
}

function WhatWeAssumedBody({ testId, read }: { testId: string, read: ReturnType<typeof useAssumptionRows> }) {
  const { rows, isPending, isError, error: readError, refetch } = read
  const [open, setOpen] = useState(false)
  if (isPending || isError) return <LoadGate testId={testId} isPending={isPending} isError={isError} error={readError} refetch={refetch} />
  const shown = open ? rows : rows.slice(0, FOLDED)
  return (
    <div data-testid={testId} className="flex flex-col gap-1 text-[11.5px]">
      <SyntheticLine testId={testId} />
      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">What we assumed ({rows.filter(r => r.provenance === 'assumed').length})</span>
      <DataRequestActions testId={`${testId}-request`} openCount={rows.filter(r => r.provenance === 'assumed').length} />
      {rows.length === 0 ? <p data-testid={`${testId}-none`} className="text-muted">No assumed inputs.</p> : (
        <ul className="flex flex-col gap-1">
          {shown.map(r => (
            <li key={r.key} data-testid={`${testId}-row`} className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-text">{r.label}{r.shown ? `: ${r.shown}` : ''}</span>
              {r.provenance !== 'assumed' && <span className="text-muted" data-testid={`${testId}-prov`}>{provenanceWord(r.provenance)}{r.status ? ` · ${statusWord(r.status)}` : ''}</span>}
              <span className={movesClass(r)} data-testid={`${testId}-moves`}>{movesWord(r)}</span>
              {noteOf(r) && <span className="text-muted" data-testid={`${testId}-note`}>{noteOf(r)}</span>}
              <FixLink row={r} testId={`${testId}-fix`} />
            </li>
          ))}
        </ul>
      )}
      {rows.length > FOLDED && (
        <button type="button" data-testid={`${testId}-toggle`} onClick={() => setOpen(o => !o)} className="self-start">
          {open ? <span className="underline">▾ Show fewer</span>
            : <><span className="text-muted">▸ ({rows.length - FOLDED} more)</span> <span className="text-text underline">Show all</span></>}
        </button>
      )}
      <p data-testid={`${testId}-key`} className="text-[10.5px] text-muted">{MOVES_KEY}</p>
    </div>
  )
}

/** Expert: the same words as Guided, in a table filterable by stage, provenance and impact. */
export function AssumptionsTable({ testId = 'assumptions-table' }: { testId?: string }) {
  const read = useAssumptionRows()
  return <BusyRead card="What we assumed" q={read.q}><AssumptionsTableBody testId={testId} read={read} /></BusyRead>
}

function AssumptionsTableBody({ testId, read }: { testId: string, read: ReturnType<typeof useAssumptionRows> }) {
  const { rows, isPending, isError, error: readError, refetch } = read
  const [stage, setStage] = useState('')
  const [moves, setMoves] = useState('')
  const [prov, setProv] = useState('')
  if (isPending || isError) return <LoadGate testId={testId} isPending={isPending} isError={isError} error={readError} refetch={refetch} />
  const stages = [...new Set(rows.map(r => r.stage))]
  const provs = [...new Set(rows.map(r => r.provenance))]
  const kept = rows.filter(r => (!stage || r.stage === stage) && (!prov || r.provenance === prov)
    && (!moves || movesWord(r).startsWith(moves)))
  const sel = 'rounded border border-border bg-surface px-1 py-0.5 text-[11px]'
  return (
    <div data-testid={testId} className="flex flex-col gap-1 text-[11.5px]">
      <SyntheticLine testId={testId} />
      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">What we assumed ({kept.length} of {rows.length})</span>
      <DataRequestActions testId={`${testId}-request`} openCount={rows.filter(r => r.provenance === 'assumed').length} />
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-1">Stage
          <select data-testid={`${testId}-stage`} className={sel} value={stage} onChange={e => setStage(e.target.value)}>
            <option value="">All</option>
            {stages.map(x => <option key={x} value={x}>{STAGE_WORDS[x] ?? x}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1">Provenance
          <select data-testid={`${testId}-prov`} className={sel} value={prov} onChange={e => setProv(e.target.value)}>
            <option value="">All</option>
            {provs.map(x => <option key={x} value={x}>{provenanceWord(x)}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1">Moves the result
          <select data-testid={`${testId}-moves`} className={sel} value={moves} onChange={e => setMoves(e.target.value)}>
            <option value="">All</option>
            {Object.values(MOVES_WORDS).map(x => <option key={x} value={x}>{x}</option>)}
          </select>
        </label>
      </div>
      <table className="w-full text-left">
        <thead className="text-[11px] text-muted">
          <tr className="[&>th]:whitespace-nowrap [&>th]:pr-4"><th>Step</th><th>Assumption</th><th>Value</th><th>Provenance</th><th>Moves the result</th><th>Edit</th></tr>
        </thead>
        <tbody>
          {kept.map(r => (
            <tr key={r.key} data-testid={`${testId}-row`} className="align-top [&>td]:pr-4">
              <td>{STAGE_WORDS[r.stage] ?? r.stage}</td>
              <td>{r.label}{noteOf(r) ? <span className="block text-muted">{noteOf(r)}</span> : null}</td>
              <td>{r.shown}</td>
              <td>{provenanceWord(r.provenance)}{r.status ? ` · ${statusWord(r.status)}` : ''}</td>
              <td className={`whitespace-nowrap ${movesClass(r)}`}>{movesWord(r)}</td>
              <td className="whitespace-nowrap"><FixLink row={r} testId={`${testId}-fix`} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p data-testid={`${testId}-key`} className="text-[10.5px] text-muted">{MOVES_KEY}</p>
    </div>
  )
}
