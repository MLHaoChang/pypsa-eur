// The FMEA worksheet (Phase 3 Task 2) — spec §§4.2, 8.3. One table:
// engine-computed rows (regenerated from /results/copt on every view) and
// expert class-D rows (persisted in the per-project sidecar), interleaved on
// one €/yr criticality ranking. No RPN, no Action Priority (decided v2).
// Computed rows expose exactly one editable cell — mitigability — whose value
// lives in the sidecar's overlays and therefore survives re-solves.
import { useMemo, useState } from 'react'
import { type Query, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { Download, Plus, RefreshCw, Square, Trash2 } from 'lucide-react'
import { resultsApi } from '../../api/simulation'
import { displayedResultsApi, type Displayed, type FmeaParts } from '../../api/displayedResults'
import { useUIStore } from '../../store/uiStore'
import { useStudyFinishedInvalidation } from '../../hooks/useStudyFinishedInvalidation'
import { fmeaModesRefetchInterval, useStartFmeaSweep } from '../../hooks/useStartFmeaSweep'
import { nk } from '../../utils/queryKeys'
import { downloadCSV, fmtCurrency } from './shared'
import { blockerMessage } from './McPanel'
import StressScenariosPointer from './StressScenariosPointer'
import { GuideButton } from '../../components/GuidedTour'
import { SortHeader, TableSearchBox, useFilterableTable } from './useFilterableTable'
import { Term, useTerm, type TermKey } from '../hubDesign/shared/Term'
import {
  buildManualRow,
  mergeWorksheet,
  WORKSHEET_CSV_HEADER,
  zeroReasonText,
  worksheetCsvRows,
  type ModesPayload,
  unpricedRankingWarning,
  unpricedModeCount,
  unpricedNote,
  setVollText,
  unsizedLines,
  type WorksheetRow,
  type WorksheetSidecar,
  CRITICALITY_PER_YEAR_LABEL,
} from './fmea'
import { BatteryLine } from './BatteryNote'
import { EXPERT_STUDY_INTRO, isStudySourced, modesSourceText, studyRepriceText, studyRowsOutOfDate, sweepRowsOutOfDate } from './fmeaSourceWords'
import ResultState from '../../components/ResultState'
import FmecaSection from './FmecaSection'
import { useOutOfDateReasons } from '../../components/ResultsOutOfDate'
import { coptLimits, ScopeStatements } from './adequacy'
import { openVollField } from '../../layout/flowNavigation'

const COPT_TIP = (scopeMode?: string) =>
  `COPT screening (analytic convolution): ${coptLimits(scopeMode)}. Not comparable to a statutory standard.`

const FIDELITY_TIP: Record<string, string> = {
  deterministic_scenario:
    'LP proxy (deterministic, perfect foresight, one realisation). Not ' +
    'comparable to a statutory standard.',
  expert_judgement: 'Expert-entered — not computed from the model.',
}

function EngineBadge({ engine, fidelity, scopeMode }: { engine: string; fidelity: string; scopeMode?: string }) {
  const cls = engine === 'expert'
    ? 'bg-warn/10 text-warn'
    : 'bg-accent/10 text-accent'
  return (
    <span className={`px-1.5 py-0.5 rounded text-[9px] font-mono ${cls}`}
      title={fidelity === 'analytic_convolution' ? COPT_TIP(scopeMode) : FIDELITY_TIP[fidelity] ?? fidelity}>
      {engine}
    </span>
  )
}

// P29 (B2, deferred spec §4.2): the Guided variant's words. The class letter
// and the engine id stay in Expert; Guided shows a label with the catalogue
// hover, and the row's hover says how it was worked out, without engine ids.
const GUIDED_CLASS: Record<string, { k: TermKey; label: string }> = {
  A: { k: 'fmea_class_a', label: 'Generator outage' },
  B: { k: 'fmea_class_b', label: 'Link outage' },
  C: { k: 'fmea_class_c', label: 'Stress scenario' },
  D: { k: 'fmea_class_d', label: 'Your own row' },
}
const GUIDED_FIDELITY_TIP: Record<string, string> = {
  analytic_convolution:
    'This row is a quick estimate: it leaves out storage and the network, and is not a statutory reliability figure.',
  deterministic_scenario:
    'This row is one re-run of the plan with the weather known in advance; it is not a statutory reliability figure.',
  expert_judgement: 'You entered this row; it is not computed from the model.',
}
function guidedBasis(basis: string): string {
  if (basis.startsWith('scenario')) return 'from the scenario'
  if (basis === 'expert') return 'your estimate'
  return 'outage rate'
}

// The Back pill after the VOLL link names the tab it left.
export const FMEA_RETURN_LABEL = 'FMEA'

// An unpriced € cell (no VOLL): plain words, the reason is the visible line
// above the table, never a tooltip or a bare dash.
function NotSetCell({ last = false }: { last?: boolean }) {
  return <td data-testid="fmea-not-set" className={`py-1 ${last ? '' : 'pr-2 '}text-muted`}>Not set</td>
}

// template-e2e 24 (GK C2): a study's rows open in the report's order (class B,
// then class A, each ranked within its class), so the table starts unsorted
// for them; live rows keep the criticality sort. The table's sort state is
// set once, so the worksheet remounts when the rows' source changes. This
// observer only reads the cache the worksheet's own query fills.
/** Under the project's `fmea_modes` key, so every invalidation of the modes (a sweep's start or end,
 *  its abort, the Improve card) refetches the bound view too. */
const fmeaViewKey = (project: string | null) => nk(project, 'results', 'fmea_modes', 'displayed')

export default function FmeaTab() {
  const currentProject = useUIStore(s => s.currentProject)
  const { data } = useQuery({
    queryKey: fmeaViewKey(currentProject),
    queryFn: displayedResultsApi.fmea,
    enabled: false,
  })
  const studyRows = isStudySourced(data?.data.fmea_modes as ModesPayload | null | undefined)
  return <FmeaWorksheet key={studyRows ? 'study' : 'live'} studyRows={studyRows} />
}

function FmeaWorksheet({ studyRows }: { studyRows: boolean }) {
  const why = useOutOfDateReasons()
  const currentProject = useUIStore(s => s.currentProject)
  const guided = useUIStore(s => s.uiMode) === 'guided'
  const engineText = useTerm('fmea_engine')
  const qc = useQueryClient()

  // All computed classes (A analytic + the last sweep's B/C) on one list;
  // polls while a sweep runs so rows land when it finishes.
  // A5.2 S6a: the computed modes and the worksheet come from one bound view, so the root's
  // binding proves the merged rows shown (GK B S3: a worksheet edit moves the binding).
  const { data: displayed, refetch: refetchModes, isError: fmeaUnreadable } = useQuery({
    queryKey: fmeaViewKey(currentProject),
    queryFn: displayedResultsApi.fmea,
    // One extra read after the sweep leaves `running` (A5): the first
    // non-running sample can still carry the partial rows.
    refetchInterval: q => fmeaModesRefetchInterval(q as unknown as Query, d => (d as Displayed<FmeaParts> | null | undefined)?.data.fmea_modes),
  })
  const modes = displayed === undefined ? undefined : displayed?.data.fmea_modes ?? null
  // The sweep's closing base re-solve leaves fresh dispatch: re-read status.
  useStudyFinishedInvalidation(modes === undefined ? undefined
    : (modes as { sweep_status?: string | null } | null)?.sweep_status ?? null)
  const sidecarKey = nk(currentProject, 'adequacy', 'worksheet')
  // GK B (109): a failed view must not take the user's own rows with it. The worksheet is then
  // read on its own so its rows still show and stay editable; nothing on the root claims them.
  const { data: worksheetAlone, isError: worksheetUnreadable } = useQuery({
    queryKey: sidecarKey,
    queryFn: () => resultsApi.getWorksheet(currentProject ?? ''),
    enabled: fmeaUnreadable && !!currentProject,
  })
  const sidecar = !currentProject ? undefined
    : fmeaUnreadable ? worksheetAlone : displayed?.data.worksheet

  const save = useMutation({
    mutationFn: (next: { manual_rows: Array<Record<string, unknown>>; overlays: WorksheetSidecar['overlays'] }) =>
      resultsApi.putWorksheet(currentProject ?? '', next),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: sidecarKey }),
      qc.invalidateQueries({ queryKey: fmeaViewKey(currentProject) })]),
    onError: (e: unknown) => toast.error(`Worksheet save failed: ${blockerMessage(e)}`),
  })

  const sc = (sidecar ?? null) as WorksheetSidecar | null
  const rows = useMemo(
    () => mergeWorksheet((modes ?? null) as ModesPayload | null, sc),
    [modes, sc],
  )
  const unpricedCount = unpricedModeCount(rows)

  // Class B/C need LP re-solves — run on demand, budget-guarded server-side.
  const abortSweep = useMutation({
    mutationFn: () => resultsApi.abortFmeaSweep(),
    onSuccess: () => void qc.invalidateQueries({
      queryKey: nk(currentProject, 'results', 'fmea_modes') }),
  })

  // Shared with the hub-design Improve card (P24): registry first, an
  // unreadable registry refuses, the backend's sentence on a refused start.
  const sweep = useStartFmeaSweep({ onStarted: () => { void refetchModes() } })
  const sweepRunning =
    (modes as ModesPayload | null | undefined)?.sweep_status === 'running' ||
    sweep.isPending
  const unsized = (modes as ModesPayload | null | undefined)?.[studyRows ? 'study_unsized' : 'sweep_unsized'] ?? []
  const [allUnsized, setAllUnsized] = useState(false)
  type SortK = 'name' | 'occurrence_per_year' | 'severity_eur' | 'criticality_eur_per_year'
  const { rows: filtered, search, setSearch, sortKey, sortDir, onSortClick } =
    useFilterableTable<WorksheetRow, SortK>({
      rows,
      initialSortKey: studyRows ? null : 'criticality_eur_per_year',
      initialSortDir: studyRows ? null : 'desc',
      getValue: (r, k) => r[k],
      getSearchText: r =>
        `${r.name} ${r.mode_id} ${r.mitigability} ${r.component_class}`.toLowerCase(),
    })

  // Mitigability edits: computed rows → overlays; manual rows → the row.
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const commitMitigability = (row: WorksheetRow, value: string) => {
    if (!sc) return
    if (row.editable) {
      const manual_rows = sc.manual_rows.map(m =>
        (m as { mode_id?: unknown }).mode_id === row.mode_id
          ? { ...m, mitigability: value }
          : m)
      save.mutate({ manual_rows, overlays: sc.overlays })
    } else {
      const overlays = { ...sc.overlays }
      if (value.trim()) overlays[row.mode_id] = { ...overlays[row.mode_id], mitigability: value }
      else delete overlays[row.mode_id]
      save.mutate({ manual_rows: sc.manual_rows, overlays })
    }
  }

  const deleteManual = (row: WorksheetRow) => {
    if (!sc) return
    save.mutate({
      manual_rows: sc.manual_rows.filter(
        m => (m as { mode_id?: unknown }).mode_id !== row.mode_id),
      overlays: sc.overlays,
    })
  }

  const [form, setForm] = useState({ name: '', occ: '', sev: '', mit: '' })
  const addManual = () => {
    if (!sc || !form.name.trim()) return
    const row = buildManualRow({
      name: form.name,
      occurrencePerYear: parseFloat(form.occ) || 0,
      severityEur: parseFloat(form.sev) || 0,
      mitigability: form.mit || undefined,
    })
    save.mutate({ manual_rows: [...sc.manual_rows, row], overlays: sc.overlays })
    setForm({ name: '', occ: '', sev: '', mit: '' })
  }

  const exportCsv = () =>
    downloadCSV('fmea_worksheet.csv', WORKSHEET_CSV_HEADER, worksheetCsvRows(rows, guided, studyRows))

  // template-e2e 24: the rows' source, said once for each line below.
  const modesPayload = modes as ModesPayload | null | undefined
  const sourceLine = modesSourceText(modesPayload, guided)
  const repriceNote = studyRepriceText(modesPayload)

  return (
    <div data-testid="results-view-fmea" className="flex flex-col h-full overflow-auto p-4 gap-3"
      data-result-tab="fmea" data-result-binding={displayed ? JSON.stringify(displayed.binding) : undefined}>
      <header>
        <div className="flex items-center gap-2">
          <h3 className="text-h3 font-semibold text-text">
            {guided ? 'What could fail, and what it would cost' : 'FMEA worksheet'}
          </h3>
          <GuideButton tourId="fmea" testId="fmea-guide-button" />
        </div>
        {guided ? (
          <p className="text-[11px] text-muted mt-1">
            Each row is one way the site can lose power. Occurrence is how often
            it happens; severity is what one event costs; the last column is the
            yearly risk. Your own rows and notes are kept with the project.
          </p>
        ) : (
        <p className="text-[11px] text-muted mt-1">
          {studyRows ? EXPERT_STUDY_INTRO : (<>
          Failure modes ranked by criticality (€ per year): engine-computed rows
          regenerate on every view; expert rows and mitigability notes persist
          with the project and survive re-solves. No number here is comparable
          to a statutory reliability standard (hover a badge for each row's
          fidelity).
          </>)}
        </p>
        )}
        {sourceLine && (
          <p data-testid="fmea-source-line" className="text-[11px] text-muted mt-1">{sourceLine}</p>
        )}
        <ScopeStatements lines={modesPayload?.scope?.statements} testId="fmea-scope" ranking />
      </header>

      {studyRowsOutOfDate(modesPayload) && (
        <div data-testid="fmea-study-stale">
          <ResultState state="stale" reason={modesPayload?.out_of_date_note || why.reason} />
        </div>
      )}
      {sweepRowsOutOfDate(modesPayload) && (
        <div data-testid="fmea-sweep-out-of-date">
          <ResultState state="stale" reason={modesPayload?.sweep_out_of_date_note || why.reason} />
        </div>
      )}

      <BatteryLine text={modesPayload?.battery_note} />

      {unpricedCount > 0 ? (
        <p data-testid="fmea-unpriced-line" className="text-[11px] text-muted">
          {unpricedNote(unpricedCount, studyRows)}{' '}
          <button type="button" data-testid="fmea-unpriced-set-voll"
            onClick={() => openVollField(FMEA_RETURN_LABEL)}
            className="text-link underline underline-offset-2">
            {setVollText(guided)} ›
          </button>
          {repriceNote && <span data-testid="fmea-study-reprice">{' '}{repriceNote}</span>}
        </p>
      ) : unpricedRankingWarning(modes as ModesPayload | null | undefined) && (
        <p className="text-[10px] text-danger border border-danger/40 rounded px-2 py-1">
          {unpricedRankingWarning(modes as ModesPayload | null | undefined)}
        </p>
      )}

      <div className="flex items-center gap-2">
        <TableSearchBox value={search} onChange={setSearch} placeholder="Filter modes…" />
        <button onClick={() => sweep.mutate()} disabled={sweepRunning}
          data-testid="fmea-sweep"
          title="Re-solves each eligible link outage (class B) and each stress scenario (class C) with capacities frozen — several LP solves; the network ends back in its base state."
          className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent transition-colors disabled:opacity-50">
          <RefreshCw size={11} className={sweepRunning ? 'animate-spin' : ''} />
          {guided
            ? (sweepRunning ? 'Checking…' : 'Check equipment failures and stress scenarios')
            : (sweepRunning ? 'Sweeping…' : 'Run B/C sweep')}
        </button>
        {sweepRunning && (
          <button
            onClick={() => abortSweep.mutate()}
            data-testid="sweep-abort"
            className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-danger hover:text-danger"
            title="Stops between contingencies — the solve already in flight finishes, the rows measured so far are kept. Your network is not touched."
          >
            <Square size={9} /> Abort
          </button>
        )}
        {(modes as ModesPayload | null | undefined)?.sweep_status === 'aborted' && (
          <span className="text-[10px] text-warn" data-testid="sweep-aborted">
            {guided ? (
              'Check stopped — the rows below are the ones measured before you ' +
              'stopped it. The failures never reached are missing, not harmless.'
            ) : (<>
            Sweep stopped — the class B/C rows below are the ones measured
            before you aborted. The contingencies never reached are absent, not
            harmless.
            </>)}
          </span>
        )}
        {(modes as ModesPayload | null | undefined)?.sweep_error && (
          <span className="text-[10px] text-danger">
            {(modes as ModesPayload).sweep_error}
          </span>
        )}
        {unsizedLines(unsized).map(l => (
          <span key={l.code} className={`text-[10px] ${l.open ? 'text-warn' : 'text-muted'}`} data-testid={`sweep-unsized-${l.code}`}>
            {l.lead} {(allUnsized ? l.names : l.names.slice(0, 5)).join(', ')}
            {!allUnsized && l.names.length > 5 && ` and ${l.names.length - 5} more`}.{l.then}
            {l.names.length > 5 && (
              <button type="button" onClick={() => setAllUnsized(v => !v)} aria-expanded={allUnsized}
                className="ml-1 underline">{allUnsized ? 'Show fewer' : 'Show all'}</button>
            )}
          </span>
        ))}
        <button onClick={exportCsv}
          className="inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[10px] text-muted hover:border-accent hover:text-accent transition-colors">
          <Download size={11} /> CSV
        </button>
      </div>

      {fmeaUnreadable && (
        // GK B S1: a failed view is never "no failure modes"; the worksheet's own rows still show.
        <p data-testid="fmea-unreadable" className="text-[11px] text-muted">
          {worksheetUnreadable
            ? 'The failure modes and your worksheet could not be read. Try again in a moment.'
            : 'The computed failure modes could not be read. Try again in a moment.'}
        </p>
      )}
      {rows.length === 0 ? (fmeaUnreadable ? null : guided ? (
        <p className="text-[11px] text-muted">
          Nothing to show yet. Rows appear once the site's equipment has outage
          data; you can add your own rows below.
        </p>
      ) : (
        <p className="text-[11px] text-muted">
          No failure modes yet. Computed rows appear once generators carry
          outage data (Properties → Adequacy); expert rows can be added below.
        </p>
      )) : guided ? (
        <div className="overflow-x-auto">
          <table className="w-full text-[10.5px]" data-testid="fmea-table" data-guided="1">
            <thead>
              <tr className="text-left text-muted border-b border-border">
                <SortHeader label="What fails" columnKey="name" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("name")} />
                <th className="py-1 pr-2">Kind</th>
                <SortHeader label="Occurrence (/yr)" columnKey="occurrence_per_year" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("occurrence_per_year")} />
                <SortHeader label={<Term k="fmea_severity">Severity (€)</Term>} columnKey="severity_eur" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("severity_eur")} />
                <th className="py-1 pr-2">Notes</th>
                <SortHeader label={<Term k="fmea_criticality">Yearly risk (€/yr)</Term>} columnKey="criticality_eur_per_year" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("criticality_eur_per_year")} />
              </tr>
            </thead>
            <tbody>
              {filtered.map(r => {
                const cls = GUIDED_CLASS[r.failure_class]
                return (
                <tr key={r.mode_id} className="border-b border-border/40"
                  title={`${engineText} ${GUIDED_FIDELITY_TIP[r.fidelity] ?? ''}`.trim()}>
                  <td className="py-1 pr-2 font-mono">{r.name}
                    {!r.in_metric_scope && (
                      <span className="ml-1 text-[9px] text-muted"
                        title="Outside the electricity-only availability metric — reported, not counted.">
                        (not counted)
                      </span>
                    )}
                  </td>
                  <td className="py-1 pr-2">
                    {cls ? <Term k={cls.k}>{cls.label}</Term> : r.failure_class}
                  </td>
                  <td className="py-1 pr-2 font-mono">{r.occurrence_per_year.toFixed(2)}
                    <span className="text-muted font-sans"> <Term k="fmea_occurrence">{guidedBasis(r.occurrence_basis)}</Term></span></td>
                  {r.severity_eur === null ? <NotSetCell /> : r.severity_eur === 0 && zeroReasonText(r.zero_reason) ? (
                    <td className="py-1 pr-2 text-muted">{zeroReasonText(r.zero_reason)}</td>
                  ) : (
                    <td className="py-1 pr-2 font-mono">{fmtCurrency(r.severity_eur, 1)}</td>
                  )}
                  <td className="py-1 pr-2">
                    <span className="inline-flex items-center gap-1">
                      <input
                        className="bg-bg border border-border rounded px-1.5 py-0.5 text-[10px] w-44 focus:outline-none focus:border-accent"
                        value={drafts[r.mode_id] ?? r.mitigability}
                        placeholder="—"
                        onChange={e => setDrafts(p => ({ ...p, [r.mode_id]: e.target.value }))}
                        onBlur={e => {
                          if (e.target.value !== r.mitigability) commitMitigability(r, e.target.value)
                          setDrafts(p => { const { [r.mode_id]: _drop, ...rest } = p; return rest })
                        }}
                      />
                      {r.editable && (
                        <button onClick={() => deleteManual(r)} title="Delete your row"
                          className="text-muted hover:text-danger transition-colors">
                          <Trash2 size={11} />
                        </button>
                      )}
                    </span>
                  </td>
                  {r.criticality_eur_per_year === null ? <NotSetCell last /> : (
                    <td className="py-1 font-mono font-semibold">{fmtCurrency(r.criticality_eur_per_year, 1)}</td>
                  )}
                </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[10.5px]" data-testid="fmea-table">
            <thead>
              <tr className="text-left text-muted border-b border-border">
                <SortHeader label="Mode" columnKey="name" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("name")} />
                <th className="py-1 pr-2">Class</th>
                <SortHeader label="Occurrence (/yr)" columnKey="occurrence_per_year" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("occurrence_per_year")} />
                <SortHeader label="Severity (€)" columnKey="severity_eur" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("severity_eur")} />
                <SortHeader label={CRITICALITY_PER_YEAR_LABEL} columnKey="criticality_eur_per_year" sortKey={sortKey} sortDir={sortDir} onClick={onSortClick("criticality_eur_per_year")} />
                <th className="py-1 pr-2">Mitigability</th>
                <th className="py-1 pr-2">Provenance</th>
                <th className="py-1" />
              </tr>
            </thead>
            <tbody>
              {filtered.map(r => (
                <tr key={r.mode_id} className="border-b border-border/40">
                  <td className="py-1 pr-2 font-mono">{r.name}
                    {!r.in_metric_scope && (
                      <span className="ml-1 text-[9px] text-muted"
                        title="Outside the electricity-only availability metric — reported, not counted.">
                        (out of scope)
                      </span>
                    )}
                  </td>
                  <td className="py-1 pr-2">{r.failure_class}</td>
                  <td className="py-1 pr-2 font-mono">{r.occurrence_per_year.toFixed(2)}
                    <span className="text-muted"> {r.occurrence_basis}</span></td>
                  {r.severity_eur === null ? <NotSetCell /> : (
                    <td className="py-1 pr-2 font-mono"
                      title={r.severity_eur === 0 ? zeroReasonText(r.zero_reason) ?? undefined : undefined}>
                      {fmtCurrency(r.severity_eur, 1)}</td>
                  )}
                  {r.criticality_eur_per_year === null ? <NotSetCell /> : (
                    <td className="py-1 pr-2 font-mono font-semibold">{fmtCurrency(r.criticality_eur_per_year, 1)}</td>
                  )}
                  <td className="py-1 pr-2">
                    <input
                      className="bg-bg border border-border rounded px-1.5 py-0.5 text-[10px] w-44 focus:outline-none focus:border-accent"
                      value={drafts[r.mode_id] ?? r.mitigability}
                      placeholder="—"
                      onChange={e => setDrafts(p => ({ ...p, [r.mode_id]: e.target.value }))}
                      onBlur={e => {
                        if (e.target.value !== r.mitigability) commitMitigability(r, e.target.value)
                        setDrafts(p => { const { [r.mode_id]: _drop, ...rest } = p; return rest })
                      }}
                    />
                  </td>
                  <td className="py-1 pr-2"><EngineBadge engine={r.engine} fidelity={r.fidelity} scopeMode={modesPayload?.scope?.mode} /></td>
                  <td className="py-1 text-right">
                    {r.editable && (
                      <button onClick={() => deleteManual(r)} title="Delete expert row"
                        className="text-muted hover:text-danger transition-colors">
                        <Trash2 size={11} />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="border border-border rounded p-2 mt-1" data-testid="fmea-expert-form">
        <p className="text-[10px] font-semibold text-muted uppercase tracking-wide mb-1.5">
          {guided ? 'Add your own row' : 'Add expert failure mode (class D)'}
        </p>
        <div className="flex flex-wrap items-end gap-2">
          <input className="bg-bg border border-border rounded px-2 py-1 text-[10.5px] w-44 focus:outline-none focus:border-accent"
            placeholder="Name (e.g. fuel supply loss)" value={form.name}
            onChange={e => setForm(p => ({ ...p, name: e.target.value }))} />
          <input className="bg-bg border border-border rounded px-2 py-1 text-[10.5px] w-28 font-mono focus:outline-none focus:border-accent"
            type="number" step="any" placeholder="events/yr" value={form.occ}
            onChange={e => setForm(p => ({ ...p, occ: e.target.value }))} />
          <input className="bg-bg border border-border rounded px-2 py-1 text-[10.5px] w-28 font-mono focus:outline-none focus:border-accent"
            type="number" step="any" placeholder={guided ? '€ per event' : 'severity €'} value={form.sev}
            onChange={e => setForm(p => ({ ...p, sev: e.target.value }))} />
          <input className="bg-bg border border-border rounded px-2 py-1 text-[10.5px] w-44 focus:outline-none focus:border-accent"
            placeholder={guided ? 'notes (optional)' : 'mitigability (optional)'} value={form.mit}
            onChange={e => setForm(p => ({ ...p, mit: e.target.value }))} />
          <button onClick={addManual} disabled={!form.name.trim() || save.isPending}
            className="inline-flex items-center gap-1 px-2 py-1 bg-accent text-white rounded text-[10px] font-semibold hover:bg-accent/90 transition-colors disabled:opacity-50">
            <Plus size={11} /> Add
          </button>
        </div>
        {guided ? (
          <p className="text-[9.5px] text-muted mt-1.5">
            The yearly risk is occurrence times severity. Your rows are marked
            as your own and are kept with the project.
          </p>
        ) : (
        <p className="text-[9.5px] text-muted mt-1.5">
          Criticality is computed as occurrence × severity. Expert rows carry
          their own provenance badge and never impersonate an engine.
        </p>
        )}
      </div>

      <FmecaSection />

      <StressScenariosPointer project={currentProject} />
    </div>
  )
}
