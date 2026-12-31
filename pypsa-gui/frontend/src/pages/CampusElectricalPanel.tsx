// The campus electrical study of a hub project (plan C6).
//
// A capacity-expansion (hub) project, solved and saved, is taken here to its
// electrical design:
// - transformer ratings;
// - reactive compensation at the PCC;
// - short circuit against the switchgear;
// - PCC grid-code compliance, at every hour, by AC load flow;
// - what to buy from the asset library to meet it, at least cost (plan C9);
// - optionally, the joint optimisation (a MILP, plan C11), run as a background
//   job with progress and cancel (plan C12), its result beside the least-cost one.
//
// Thin like GridspinePanel. Everything shown is READ from
// `GET /api/campus-electrical/{name}`, and every action is one request:
// draft, save, run (and the library's save and reset). Refusals come back as the backend's message and render
// inline: another project kind (409), not saved or solved (422), a campus
// file that does not build (422, naming the field).
//
// A run is a solve-queue job of kind `campus` (E2E demo plan 2026-10-14, D1): the
// request queues it and answers at once; the job runs for minutes. The panel reads
// the job and the stage it reached from the state's `run_job`, polls while it is
// queued or running, says plainly that the user should wait, and offers Abort
// (the queue's). The header's status pill shows the same job.
// When the queueing request gets no answer (a timeout, a dropped connection) the
// backend may still have queued it, so the panel never treats the results it
// shows as the new run's: it re-reads the state, warns while the backend says a
// run is going on, and says once it ends whether the results it saved are the
// run asked for.
import { CaseDownloadButton } from '../components/downloads/CampusCaseDownloads'
import { EmtResults } from './CampusEmtResults'
import { incompleteWords, ModelAssignment } from './CampusModelAssignment'
import { criticalHourWords } from './criticalHourWords'
import { assetLabel } from './results/investment/financeModel'
import { SiteTypeSelect } from '../components/reliabilityGoal/SiteTypeSelect'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { parseDocument } from 'yaml'
import CampusFileForm from './CampusFileForm'
import { setInDocument } from './campusFileForm'
import { num } from './campusNumbers'
import { LoadPfLines, LoadPfSummary } from './LoadPfChecks'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, RefreshCw, Save, Square, Wand2, Workflow } from 'lucide-react'
import {
  campusApi, errorText, isActiveRun, isNoAnswer, isOtherKind, isWrongProjectKind, NO_LIMIT_DETAIL,
  type CampusRunJob, type CampusSettings, type CampusState, type EquipmentSchedule, type CheckStatus, type ComplianceRow, type InfiniteValue,
  type InvestedComplianceRow, type InvestmentRow, type MilpJobRecord, type PowerFactoryBundle, type PowerFactoryNotWritten, type PsseBundle, type TransformerSizing, type FaultLevel,
  NOT_CALCULATED,
} from '../api/campusElectrical'
import { solveQueueApi } from '../api/solveQueue'
import { useUIStore } from '../store/uiStore'
import { usePanelSectionScroll } from './usePanelSectionScroll'
import { openPanel } from './results/openPanel'
import { ALL_TABS } from './results/resultTabs'
import { withReturnFrom } from '../layout/flowNavigation'
import { GridCodeSelect } from '../components/GridCodeSelect'
import { cableShareError, settingsFromDraft, useCampusDraft, useCampusRunNotice, type LostRun } from '../store/campusSettingsDraft'
import { isNotSolvedRefusal, NotSolvedRefusal } from './results/NotSolved'
import { Btn, Field, PageBody, PageSection, Seg, Tag } from '../components/PageKit'
import EmptyState from '../components/EmptyState'
import { displayedResultsApi, type ShownPart } from '../api/displayedResults'
import ResultState from '../components/ResultState'
import { CHECK_LABEL, STATUS_TEXT } from '../components/gridReadiness/gridConnectionWords'
import { GridConnectionCard } from '../components/gridReadiness/GridConnectionCard'
import { ConnectionLimits } from '../components/gridReadiness/ConnectionLimits'
import { SiteConnectionEditor } from './economics/SiteConnectionLink'
import CampusGridCodeSection from './CampusGridCodeSection'
import IntentComparisonSection from './IntentComparisonSection'
import { ControlSettingsBlock, SHEET_SECTION } from './ControlSettingsSheet'
import CampusInvestmentSection, { TableScroll, formatEur, iterationsText } from './CampusInvestmentSection'
import CampusDipsRestartSection from './CampusDipsRestartSection'
import CampusHarmonicScanSection from './CampusHarmonicScanSection'
import CampusHarmonicEmissionSection from './CampusHarmonicEmissionSection'
import CampusUnitQCurveSection from './CampusUnitQCurveSection'
import { GRID_CODE_CHANGED } from '../components/gridReadiness/GridReadinessScorecard'
import { sentence } from '../components/series/SeriesKit'
import CampusIslandSection, { ISLAND_REPORT_KEY, islandNoteText, openCampusFile } from './CampusIslandSection'
import DcArchitectureSection from './DcArchitectureSection'
import { useIsDcProject } from './useIsDcProject'
import { DcCoolingPlantSection } from './hubDesign/cards/DcCoolingPlant'
import { DcLoadSection } from './hubDesign/cards/DcLoadCard'
import { LoadSmoothingSection } from './hubDesign/cards/LoadSmoothingCard'
import { PowerQualitySection } from './hubDesign/cards/PowerQualityCard'
import DcBackupSection from './DcBackupSection'
import SwitchgearRatingTable from './SwitchgearRatingTable'
import CampusLibrarySection from './CampusLibrarySection'
import { useCampusMilpJob } from './useCampusMilpJob'
import { elapsed, failureLine, itemText, stageLabel, stepText, useTick } from './campusRunProgress'

export const CAMPUS_KEY = (name: string) => ['campusElectrical', 'state', name] as const
/** How often the state is re-read while a run goes on without an answer. */
export const CAMPUS_RUN_POLL_MS = 1500
/** Electrical design's poll while its bound view answers 204 (nothing run yet; A5.2 S6d). */
export const CAMPUS_NOT_RUN_POLL_MS = 5000

function sameSettings(a: CampusSettings | null, b: CampusSettings): boolean {
  if (a == null) return false
  return (Object.keys(b) as (keyof CampusSettings)[]).every(k => a[k] === b[k])
}

const INPUT = 'px-2.5 py-1.5 text-sm border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20'
export const DEFAULT_SETTINGS: CampusSettings = {
  k: 3, pf: null, profile: 'eu_rfg_dcc_ce', margin: 0.2, n_minus_1: true, invest: true, pcc_switchgear_by_operator: false,
  pcc_tap_control: 'campus',
}

const STATUS_TONE: Record<CheckStatus, 'ok' | 'err' | 'neutral' | 'warn'> = {
  pass: 'ok', fail: 'err', not_rated: 'neutral', not_decided: 'warn', not_rechecked: 'warn', unknown: 'neutral',
}

/** Each different motor note once, with the periods it holds for in front ("2030, 2035: "); none where all periods share it. */
function motorNotes(rows: FaultLevel[]): [note: string, periods: string][] {
  const by = new Map<string, Set<number>>()
  for (const r of rows) by.set(r.motor_note ?? '', (by.get(r.motor_note ?? '') ?? new Set()).add(r.period))
  return [...by].filter(([note]) => note).map(([note, periods]) => [note, by.size > 1 ? `${[...periods].join(', ')}: ` : ''])
}

/** One figure, or both ends where they differ as shown. */
function range(low: number, high: number | undefined): string {
  return high == null || num(high) === num(low) ? num(low) : `${num(low)} to ${num(high)}`
}

/** A figure and its unit; a missing figure is "—" alone, with no unit after it. */
function numU(v: number | null | undefined, unit: string, digits = 2): string {
  return v == null || !isFinite(v) ? '—' : `${num(v, digits)}\u00A0${unit}`
}

function where(period: number | null | undefined, hour: number | null | undefined, kase?: string | null): string {
  if (period == null) return ''
  return [`${period}`, hour == null ? null : `h${hour}`, kase || null].filter(Boolean).join(' · ')
}

/** Which part of the study a panel shows: its inputs (section 3), its settings,
 *  run and island (section 8), or its results (section 10). */
type CampusPart = 'inputs' | 'study' | 'results'
const PART_TITLE: Record<CampusPart, string> = {
  inputs: 'Grid connection', study: 'Grid study', results: 'Grid study results',
}

/** The one link to the next part: 3 → 8 → 10. */
function NextPart({ part }: { part: CampusPart }) {
  const setSlidePanel = useUIStore(s => s.setSlidePanel)
  if (part === 'results') return null
  const next = part === 'inputs'
    ? { panel: 'campusStudy' as const, label: 'Next: study settings and run' }
    : { panel: 'campusResults' as const, label: 'Next: results' }
  return (
    <div className="flex justify-end">
      <Btn onClick={() => setSlidePanel(next.panel)}>
        <span data-testid={`campus-next-${part}`}>{next.label}</span>
      </Btn>
    </div>
  )
}

const PART_PANEL = { inputs: 'campusElectrical', study: 'campusStudy', results: 'campusResults' } as const

function CampusPanel({ part }: { part: CampusPart }) {
  const currentProject = useUIStore(s => s.currentProject)
  // No project: no section to show, so a requested section is dropped rather than kept for later.
  usePanelSectionScroll(PART_PANEL[part], !currentProject)
  if (!currentProject) {
    return (
      <PageBody>
        <PageSection title={PART_TITLE[part]}>
          <p className="text-[12px] text-muted">
            Open a solved hub project to take it to its electrical design.
          </p>
        </PageSection>
      </PageBody>
    )
  }
  return <CampusView name={currentProject} part={part} />
}

export default function CampusElectricalPanel() { return <CampusPanel part="inputs" /> }
export function CampusStudyPanel() { return <CampusPanel part="study" /> }
const bandEdge = (value: number) => num(value, 3).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '').replace('-', '\u2212')

export function CampusResultsPanel() { return <CampusPanel part="results" /> }

function CampusView({ name, part }: { name: string; part: CampusPart }) {
  const qc = useQueryClient()
  // The site connection is the project's, not the campus study's: it shows even when the campus read fails
  // or the project is not a hub, because Economics and Investment send the user here to set it.
  // The site type (W3b-R) heads the panel: the reliability goal's, which every
  // reliability study runs; Guided sets it on the Site card.
  const lead = part === 'inputs' ? (<>
    <PageSection title="Site type" hint="The grid connection every reliability study assumes">
      <SiteTypeSelect mode="expert" testId="campus-site-type" label="Grid connection" />
    </PageSection>
    <PageSection title="Site connection" hint="The point of connection the bill and the investment case read">
      <SiteConnectionEditor />
    </PageSection>
  </>) : null
  const notice = useCampusRunNotice(s => s.notices[name])
  const setNotice = useCampusRunNotice(s => s.set)
  const lost: LostRun | null = notice?.lost ?? null
  const outcome: string | null = notice?.outcome ?? null
  const setLost = (l: LostRun | null) => setNotice(name, { lost: l })
  const setOutcome = (o: string | null) => setNotice(name, { outcome: o })
  const state = useQuery({
    queryKey: CAMPUS_KEY(name), queryFn: () => campusApi.state(name), retry: false,
    refetchInterval: q => (lost != null || q.state.data?.run_in_progress || isActiveRun(q.state.data?.run_job)
      ? CAMPUS_RUN_POLL_MS : false),
  })
  // When the run's job ends, its results are new: the island report reads them too.
  const jobRef = useRef<CampusRunJob | null | undefined>(undefined)
  useEffect(() => {
    const job = state.data?.run_job
    const was = jobRef.current
    jobRef.current = job
    if (was != null && isActiveRun(was) && job != null && job.id === was.id && !isActiveRun(job)) {
      void qc.invalidateQueries({ queryKey: ISLAND_REPORT_KEY(name) })
    }
  }, [state.data?.run_job, qc, name])
  // Once a read made after the lost request (the effect runs on new data only) finds no run
  // going on, the backend has ended: say whether what it saved is the run asked for.
  const lostRef = useRef(lost)
  lostRef.current = lost
  useEffect(() => {
    const l = lostRef.current
    if (l == null || !state.data || state.data.run_in_progress) return
    setOutcome(sameSettings(state.data.settings, l.settings)
      ? 'The backend finished the run after the request went unanswered: the results below are that run\'s.'
      : 'The backend saved no results for the run asked for: the results below, if any, are from an earlier run. '
        + 'Run the study again.')
    setLost(null)
  }, [state.data, state.dataUpdatedAt])

  // A campus read that failed has no sections to scroll to; one that loaded has them on screen.
  usePanelSectionScroll(PART_PANEL[part], !state.isPending)

  if (state.isError && isOtherKind(state.error)) {
    return (
      <PageBody>
        {lead}
        <PageSection title={PART_TITLE[part]}>
          <p className="text-[12px] text-muted">
            The campus electrical study is for capacity-expansion (hub) projects. {errorText(state.error)}
          </p>
        </PageSection>
      </PageBody>
    )
  }
  if (!state.data) {
    return (
      <PageBody>
        {lead}
        <PageSection title={PART_TITLE[part]}>
          <p className="text-[12px] text-muted">{state.isError ? errorText(state.error) : 'Loading…'}</p>
        </PageSection>
      </PageBody>
    )
  }
  const refresh = (data?: CampusState) => {
    // A run writes the island-hours results the island report reads (I9b).
    void qc.invalidateQueries({ queryKey: ISLAND_REPORT_KEY(name) })
    return data ? qc.setQueryData(CAMPUS_KEY(name), data) : qc.invalidateQueries({ queryKey: CAMPUS_KEY(name) })
  }
  const onRunStart = () => { setOutcome(null); setLost(null) }
  const onRunLost = (settings: CampusSettings, why: string) => {
    setLost({ settings, why })
    void qc.invalidateQueries({ queryKey: CAMPUS_KEY(name) })
  }
  const pending = lost != null || state.data.run_in_progress === true || isActiveRun(state.data.run_job)

  return (
    <PageBody>
      {part === 'inputs' && (
        <div data-testid="campus-intro">
          <PageSection title={PART_TITLE[part]} hint="From the solved hub to its electrical design">
            <p className="text-[12px] text-muted">
              A steady-state AC load-flow study of every hour of the hub's run. It sizes the transformers and the
              reactive compensation, checks short circuit against the switchgear, and checks the PCC against
              the chosen grid code. The purchases and the outage (N-1) screen are checked at every hour of the
              project. It is not a dynamic study, and not a compliance certificate.
            </p>
          </PageSection>
        </div>
      )}
      {part === 'inputs' && (<>
        {lead}
        <CampusFileSection name={name} state={state.data} onChange={refresh} />
        <GridConnectionSection name={name} state={state.data} />
        <GridConnectionCard mode="expert" />
        <ConnectionLimits />
        <CampusGridCodeSection
          name={name}
          onProfilesChanged={() => qc.invalidateQueries({ queryKey: CAMPUS_KEY(name) })}
        />
        <CampusLibrarySection name={name} onChanged={() => qc.invalidateQueries({ queryKey: CAMPUS_KEY(name) })} />
        <DcLoadSection />
        <DcCoolingPlantSection />
        <LoadSmoothingSection />
        <PowerQualitySection />
      </>)}
      {part === 'study' && (<>
        {state.data.campus_yaml ? (
          <RunSection name={name} state={state.data} onChange={refresh} lost={lost} outcome={outcome} pending={pending}
                      onRunStart={onRunStart} onRunLost={onRunLost} />
        ) : (
          <PageSection title="Study settings">
            <p className="text-[12px] text-muted">
              The study runs on the campus file, a description of your site's electrical network. It is
              drafted from the project in Grid connection.{' '}
              <button type="button" className="text-link underline" data-testid="campus-draft-link"
                onClick={openCampusFile}>
                Draft the campus file ›
              </button>
            </p>
          </PageSection>
        )}
        <CampusIslandSection name={name} />
        <DcBackupSection name={name} />
        <DcArchitectureSection name={name} />
        <IntentComparisonSection name={name} gridCode={state.data.settings?.profile ?? null} />
      </>)}
      {part === 'results' && (state.data.results
        ? <ResultsSection state={state.data} pending={pending} name={name} />
        : (
          <PageSection title="Results">
            <p className="text-[12px] text-muted" data-testid="campus-no-results">
              No grid study results yet. Run the study from its settings.
            </p>
          </PageSection>
        ))}
      <NextPart part={part} />
    </PageBody>
  )
}

/** A refusal in words; an unsolved project gets the state and the action instead of a red sentence. */
function Refusal({ text, className }: { text: string; className: string }) {
  if (isNotSolvedRefusal(text)) {
    return <div className={className} data-testid="campus-not-solved"><NotSolvedRefusal what="The grid checks" refusal={text} bare /></div>
  }
  return <p className={`text-[12px] text-danger ${className}`}>{text}</p>
}

function CampusFileSection({ name, state, onChange }: {
  name: string; state: CampusState; onChange: (d?: CampusState) => unknown
}) {
  const [text, setText] = useState(state.campus_yaml ?? '')
  const [refusal, setRefusal] = useState<string | null>(null)
  const [view, setView] = useState<'form' | 'text'>('form')
  const expert = useUIStore(s => s.uiMode) === 'expert'
  useEffect(() => { setText(state.campus_yaml ?? '') }, [state.campus_yaml])
  // The form edits the YAML document in place (setIn / deleteIn), so comments and layout survive;
  // the text stays the one thing that is saved.
  const doc = useMemo(() => {
    const d = parseDocument(text)
    return d.errors.length === 0 && d.has('campus') ? d : null
  }, [text])
  const tree = useMemo(() => doc?.toJS() ?? null, [doc])
  const showForm = view === 'form' && tree !== null
  const editDoc = (change: (d: NonNullable<typeof doc>) => void) => {
    if (!doc) return
    const copy = parseDocument(text)
    change(copy)
    setText(copy.toString())
  }

  const draft = useMutation({
    mutationFn: (overwrite: boolean) => campusApi.draft(name, overwrite),
    onMutate: () => setRefusal(null),
    onSuccess: () => onChange(),
    onError: e => setRefusal(errorText(e)),
  })
  const save = useMutation({
    mutationFn: () => campusApi.save(name, text),
    onMutate: () => setRefusal(null),
    onSuccess: () => onChange(),
    onError: e => setRefusal(errorText(e)),
  })
  const has = state.campus_yaml != null
  const dirty = has && text !== state.campus_yaml

  const islandNotes = state.island_notes ?? []
  const islandDiffer = islandNotes.filter(n => n.reason === undefined).map(islandNoteText)
  return (
    <PageSection
      panelSection="campus_file"
      title="Campus file"
      hint={has ? 'Edit, then save; every value carries its source tag' : 'Draft it from the project, or paste your own'}
      right={has ? (
        <Btn
          onClick={() => { if (window.confirm('Draft again from the project? This replaces your edits.')) draft.mutate(true) }}
          disabled={draft.isPending}
        >
          <RefreshCw size={13} /> Draft again
        </Btn>
      ) : (
        <Btn variant="primary" onClick={() => draft.mutate(false)} disabled={draft.isPending}>
          <Wand2 size={13} /> Draft from project
        </Btn>
      )}
    >
      {refusal && <Refusal text={refusal} className="mb-2" />}
      {state.skipped.length > 0 && (
        <div className="text-[11.5px] text-muted mb-2">
          Left out of the draft: <ul className="list-disc ml-5">{state.skipped.map(s => <li key={s}>{s}</li>)}</ul>
        </div>
      )}
      <InfiniteValues values={state.site_infinite ?? []} />
      {islandNotes.length > 0 && (
        <div data-testid="campus-island-notes" className="text-[11.5px] text-warn mb-2">
          {islandDiffer.length > 0 && <>
            The island settings and the campus file hold different values. Set each to the same value in both and run the
            study again. Until then, a frequency or relay check is not judged where its limit differs:
            <ul className="list-disc ml-5">
              {islandDiffer.slice(0, NOTES_SHOWN).map(t => <li key={t}>{t}</li>)}
              {islandDiffer.length > NOTES_SHOWN && <li>and {islandDiffer.length - NOTES_SHOWN} more</li>}
            </ul>
          </>}
          {islandNotes.filter(n => n.reason !== undefined).map(n => <p key={n.reason}>{n.reason}</p>)}
        </div>
      )}
      {text.trim() !== '' && (
        <div className="mb-2">
          <Seg<'form' | 'text'> value={showForm ? 'form' : 'text'} onChange={setView}
              options={[{ value: 'form', label: 'Form', disabled: tree === null }, { value: 'text', label: 'Text' }]} />
          {tree === null && (
            <p className="text-[11.5px] text-muted mt-1">The text has no readable campus description yet. Fix it in the Text view.</p>
          )}
        </div>
      )}
      {showForm ? (
        <CampusFileForm tree={tree} siteLoadKinds={state.site_load_kinds} siteLoadDemands={state.site_load_demands} siteLoadsOpen={state.site_loads_open} siteValues={state.site_values} siteMissing={state.site_missing}
          onSet={(path, value) => editDoc(d => setInDocument(d, path, value))}
          onRemove={path => editDoc(d => d.deleteIn(path))} />
      ) : (
        <textarea
          aria-label="Campus file"
          className={`${INPUT} w-full font-mono text-[11.5px] h-[260px]`}
          spellCheck={false}
          value={text}
          onChange={e => setText(e.target.value)}
          placeholder="campus:\n  pcc: …"
        />
      )}
      {expert && has && (
        <p data-testid="campus-file-switches" className="text-[11.5px] text-muted mt-1">
          Switches can be entered in the file only; there are no fields for them yet.
        </p>
      )}
      <div className="flex justify-end mt-2">
        <Btn onClick={() => save.mutate()} disabled={save.isPending || !text.trim() || (has && !dirty)}>
          <Save size={13} /> Save campus file
        </Btn>
      </div>
    </PageSection>
  )
}

/** The grid connection of the study (section 3): the grid code the PCC is held to,
 *  the connection-agreement power factor, and who pays the bay of the grid connection
 *  and moves the taps. The study settings in section 8 read the same draft. */
function GridConnectionSection({ name, state }: { name: string; state: CampusState }) {
  const { draft, patch } = useCampusDraft(name, state.settings ?? DEFAULT_SETTINGS)
  return (
    <PageSection panelSection="grid_connection" title="Grid code and PCC" hint="Applies to the next run">
      <div className="flex flex-wrap items-start gap-3">
        {/* GRID-04: the project's grid code, written at once; it names unconfirmed published limits too */}
        <GridCodeSelect name={name} />
        <Field label="Connection-agreement power factor" hint="empty: the grid code's widest range">
          <input aria-label="Connection-agreement power factor" className={`${INPUT} w-[90px]`} inputMode="decimal" value={draft.pf}
                 placeholder="code" onChange={e => patch({ pf: e.target.value })} />
        </Field>
        <Field label="Grid operator pays the bay of the grid connection (not costed)" row>
          <input type="checkbox" aria-label="Grid operator pays the bay of the grid connection (not costed)" checked={draft.byOperator}
                 disabled={!draft.invest} onChange={e => patch({ byOperator: e.target.checked })} />
        </Field>
        <Field label="PCC transformer taps held by the grid operator (at the campus file's position)" row>
          <input type="checkbox" aria-label="PCC transformer taps held by the grid operator (at the campus file's position)"
                 checked={draft.tapsByOperator} disabled={!draft.invest}
                 onChange={e => patch({ tapsByOperator: e.target.checked })} />
        </Field>
      </div>
      {!draft.invest && (
        <p className="text-[11.5px] text-muted mt-2">
          Who pays the bay of the grid connection and moves the PCC taps only matters when the study buys assets from the
          library; that is set in the study settings.
        </p>
      )}
    </PageSection>
  )
}

function RunSection({ name, state, onChange, lost, outcome, pending, onRunStart, onRunLost }: {
  name: string; state: CampusState; onChange: (d?: CampusState) => unknown
  /** The run whose request got no answer, while the panel waits for the backend. */
  lost: LostRun | null
  /** Once it ended: whether the backend saved the run asked for. */
  outcome: string | null
  /** A run is going on in the backend: no second one is asked for. */
  pending: boolean
  onRunStart: () => void
  onRunLost: (settings: CampusSettings, why: string) => void
}) {
  const { draft, patch } = useCampusDraft(name, state.settings ?? DEFAULT_SETTINGS)
  const { k, margin, n1, invest, cableShare } = draft
  const shareError = cableShareError(draft)
  const [refusal, setRefusal] = useState<string | null>(null)
  // The grid connection (profile, power factor, PCC ownership) is edited in section 3.
  const settings = (): CampusSettings => settingsFromDraft(draft)
  const run = useMutation({
    mutationFn: (s: CampusSettings) => campusApi.run(name, s),
    onMutate: () => { setRefusal(null); onRunStart() },
    // The answer is the queued job: re-read the state, whose `run_job` the panel follows.
    onSuccess: () => onChange(),
    onError: (e, s) => (isNoAnswer(e) ? onRunLost(s, errorText(e)) : setRefusal(errorText(e))),
  })
  const abortRun = useMutation({
    mutationFn: (jobId: string) => solveQueueApi.abort(jobId),
    onSuccess: () => onChange(),
    onError: e => setRefusal(errorText(e)),
  })
  const job = state.run_job ?? null
  // The joint optimisation: a background job, polled while it runs; when it
  // ends the state is re-read so its results appear beside the least-cost ones.
  const milp = useCampusMilpJob(name, { onStarted: () => onChange(), onFinished: () => onChange() })
  const hasLeastCost = state.results?.investment != null
  const closed = state.owner_assets_not_calculated === true
  const startMilp = () => {
    setRefusal(null)
    milp.start(settings()).catch(e => setRefusal(isNoAnswer(e)
      ? `No answer from the backend to the start of the joint optimisation (${errorText(e)}). It may have started: `
        + 'its progress is read again.'
      : errorText(e)))
  }
  const cancelMilp = () => { milp.cancel().catch(e => setRefusal(errorText(e))) }
  const busy = run.isPending || milp.isStarting || milp.isRunning || pending

  return (
    <PageSection panelSection="study_settings" title="Study settings" hint="Applies to the next run">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Hours per criterion">
          <input aria-label="Hours per criterion" className={`${INPUT} w-[70px]`} inputMode="numeric" value={k} onChange={e => patch({ k: e.target.value })} />
        </Field>
        <Field label="Design margin (%)">
          <input aria-label="Design margin (%)" className={`${INPUT} w-[70px]`} inputMode="numeric" value={margin} onChange={e => patch({ margin: e.target.value })} />
        </Field>
        <Field label="Usable cable current (% of rated)">
          <input aria-label="Usable cable current (% of rated)" className={`${INPUT} w-[70px]`} inputMode="numeric" value={cableShare} onChange={e => patch({ cableShare: e.target.value })}
                 aria-invalid={shareError != null || undefined} aria-describedby={shareError ? 'cable-share-error' : undefined} />
        </Field>
        <Field label="Transformer N-1" row>
          <input type="checkbox" aria-label="Transformer N-1" checked={n1} onChange={e => patch({ n1: e.target.checked })} />
        </Field>
        <Field label="Buy assets from the library (least cost, AC-checked)" row>
          <input type="checkbox" aria-label="Buy assets from the library (least cost, AC-checked)" checked={invest}
                 onChange={e => patch({ invest: e.target.checked })} />
        </Field>
        <Btn variant="primary" onClick={() => run.mutate(settings())} disabled={busy || shareError != null}>
          <Play size={13} /> {run.isPending ? 'Queueing…' : isActiveRun(job) ? 'Running…' : 'Run study'}
        </Btn>
        <Btn
          onClick={startMilp}
          disabled={!hasLeastCost || busy || shareError != null}
          title={closed ? NOT_CALCULATED : hasLeastCost ? undefined : 'Run the study with assets bought from the library first'}
        >
          <Workflow size={13} /> {milp.isStarting ? 'Starting…' : 'Joint optimisation (MILP, slow — minutes)'}
        </Btn>
      </div>
      {shareError && <p id="cable-share-error" role="alert" className="text-[12px] text-warn mt-2">{shareError}</p>}
      {job != null && <RunJobStatus job={job} onAbort={() => abortRun.mutate(job.id)} aborting={abortRun.isPending} />}
      <p className="text-[11.5px] text-muted mt-2">
        Usable cable current: a library cable carries less than its rated current once laid, because of grouping, soil
        and temperature. 80 % is an assumed planning value. A cable with its own current in the campus file keeps it.
      </p>
      <p className="text-[11.5px] text-muted mt-2">
        The joint optimisation chooses every asset together instead of one need at a time, starting from the
        least-cost choice and re-checking each step by AC load flow. It takes minutes on a real site and runs in the
        background; if you cancel it, the least-cost choice is kept.
        {closed ? ' The purchases and the joint optimisation do not support switches yet.'
          : !hasLeastCost && ' It needs a least-cost run first: run the study with assets bought from the library.'}
      </p>
      {milp.record && (
        <MilpProgress record={milp.record} cancelling={milp.cancelling} onCancel={cancelMilp}
                      stale={state.milp?.stale === true} />
      )}
      {refusal && <Refusal text={refusal} className="mt-2" />}
      {lost && (
        <p data-testid="campus-run-lost" role="alert" className="text-[12px] text-warn mt-2">
          No answer from the backend to the run ({lost.why}). It may still be running the study, and saves its
          results when it ends; the panel reads them again until then.
        </p>
      )}
      {outcome && <p data-testid="campus-run-outcome" className="text-[12px] mt-2">{outcome}</p>}
    </PageSection>
  )
}

/** The job's line: while it runs, its iteration and best cost against the
 *  least-cost one, with Cancel; once ended, how it ended, or that its result is
 *  stale. Iteration 0 is the warm start (the least-cost choice re-solved), so it
 *  is named, not counted: the counts agree with the summary and the history. */
function MilpProgress({ record, cancelling, onCancel, stale }: {
  record: MilpJobRecord; cancelling: boolean; onCancel: () => void
  /** The least-cost run the finished result came from has changed since. */
  stale: boolean
}) {
  if (record.state === 'running') {
    const started = record.iteration != null && record.max_iter != null
    const best = `best ${formatEur(record.best_cost)}/a vs least cost ${formatEur(record.c8_cost)}/a`
    return (
      <div data-testid="milp-progress" className="flex items-center gap-3 mt-2 text-[12px]">
        <span className="tabular-nums">
          {!started
            ? `Joint optimisation running: ${record.message}`
            : record.iteration === 0
              ? `Warm start solved, 0 of ${record.max_iter} iterations · ${best}`
              : `Iteration ${record.iteration} of ${record.max_iter} · ${best}`}
          {cancelling && <span className="text-muted"> · cancelling…</span>}
        </span>
        <Btn onClick={onCancel} disabled={cancelling}><Square size={12} /> Cancel</Btn>
      </div>
    )
  }
  if (record.state === 'failed') {
    return (
      <p data-testid="milp-progress" role="alert" className="text-[12px] text-danger mt-2">
        The joint optimisation failed: {record.error ?? 'no reason given'}.
      </p>
    )
  }
  const ended = record.state === 'cancelled' ? 'The joint optimisation was cancelled' : 'The joint optimisation has finished'
  return (
    <p data-testid="milp-progress" className={`text-[12px] mt-2 ${stale ? 'text-warn' : 'text-muted'}`}>
      {stale
        ? `${ended}, but its result is out of date. Run it again before using it.`
        : record.state === 'cancelled'
          ? `${ended}; the least-cost choice is kept.`
          : `${ended}; its choice is shown under Joint optimisation.`}
    </p>
  )
}

/** The run's job, in words: queued or running (the stage, the time it takes, Abort),
 *  or how the last one ended. A finished run says nothing: its results show. */
function RunJobStatus({ job, onAbort, aborting }: { job: CampusRunJob; onAbort: () => void; aborting: boolean }) {
  useTick(isActiveRun(job))
  if (job.status === 'queued') {
    return (
      <p className="mt-2 text-[12px]" data-testid="campus-run-status" role="status">
        <Tag tone="accent">queued</Tag>{' '}
        The study is waiting for the solve queue{job.position != null ? ` (#${job.position})` : ''}. Please wait; it starts on its own.{' '}
        <Btn onClick={onAbort} disabled={aborting}><Square size={12} /> Abort</Btn>
      </p>
    )
  }
  // A GFM-settings job (GFM-b) is a campus job but not a run: the campus results stay current.
  const gfm = job.stage === 'gfm_settings'
  if (job.status === 'running' && gfm) {
    return (
      <p className="mt-2 text-[12px]" data-testid="campus-run-status" role="status">
        <Tag tone="accent">running</Tag>{' '}
        Recommending grid-forming settings{itemText(job) ? ` (${itemText(job)})` : ''} · {elapsed(job.started_at)}. The campus results
        below are current.{' '}
        <Btn onClick={onAbort} disabled={aborting}><Square size={12} /> Abort</Btn>
      </p>
    )
  }
  if (gfm && (job.status === 'failed' || job.status === 'interrupted' || job.status === 'aborted')) {
    const how = job.status === 'aborted' ? 'was stopped'
      : job.status === 'failed' ? `failed${job.error ? `: ${job.error}` : ''}` : 'was interrupted (the backend restarted)'
    return (
      <p className={`mt-2 text-[12px] ${job.status === 'aborted' ? 'text-muted' : 'text-danger'}`}
         data-testid="campus-run-status" role={job.status === 'aborted' ? undefined : 'alert'}>
        The grid-forming settings search {how}. The campus run's results are unchanged.
      </p>
    )
  }
  if (job.status === 'running') {
    const stage = job.stage ?? 'prepare'
    const step = stepText(job) ? ` (${stepText(job)})` : ''
    return (
      <p className="mt-2 text-[12px]" data-testid="campus-run-status" role="status">
        <Tag tone="accent">running</Tag>{' '}
        Running: {stageLabel(stage)}{step} · {elapsed(job.started_at)}. The study takes several minutes, and a few hours for a plan of a whole year.
        The results below are the previous run's until it finishes.{' '}
        <Btn onClick={onAbort} disabled={aborting}><Square size={12} /> Abort</Btn>
      </p>
    )
  }
  if (job.status === 'failed' || job.status === 'interrupted') {
    return (
      <p className="mt-2 text-[12px] text-danger" data-testid="campus-run-status" role="alert">
        {failureLine(job)} The results below, if any, are from an earlier run.
      </p>
    )
  }
  if (job.status === 'aborted') {
    return (
      <p className="mt-2 text-[12px] text-muted" data-testid="campus-run-status">
        The last run was aborted{job.stage ? ` during ${stageLabel(job.stage)}` : ''}. The results below, if any,
        are from an earlier run.
      </p>
    )
  }
  return null
}

/** The first purchase the investment step chose for a transformer group (its
 *  need is `transformer <group>`), or undefined when the run bought nothing. */
function boughtFor(rows: InvestmentRow[] | null, group: string): InvestmentRow | undefined {
  return rows?.find(i => i.need === `transformer ${group}` && i.status === 'chosen' && !i.existing
                         && (i.purchase ?? 1) === 1)
}

/** The sizing verdict describes the campus file's drafted rating. When the
 *  investment buys the group anyway (for N-1, or because the drafted rating is
 *  a placeholder), the group is planned, and the verdict is shown as context.
 *  A rating is never adequate while an hour has no load-flow solution; the
 *  solved hours are enough to show that it is undersized. */
function TrafoVerdict({ t, bought }: { t: TransformerSizing; bought: InvestmentRow | undefined }) {
  // Its transformers may be parts of one connection: the reason below the table says which links to settle.
  if (t.note) return (
    <>
      {t.adequate === false ? <Tag tone="err">undersized</Tag> : <Tag tone="neutral">not judged</Tag>}{' '}
      <span className="text-muted">{t.adequate === false
        ? 'The split of the flow over two links may be the only cause.' : 'Two links may be one connection.'}</span>
      {t.not_judged_short && <span className="block text-[11px] text-muted">{t.not_judged_short}</span>}
    </>
  )
  const cut = !!t.not_judged && !(t.utilisation != null && t.utilisation > 1)
  const open = cut || (t.unconverged_hours > 0 && (t.adequate || (t.utilisation != null && t.utilisation <= 1)))
  const verdict = open ? 'not confirmed' : t.adequate ? 'adequate' : 'undersized'
  const why = cut && <span className="block text-[11px] text-muted">{t.not_judged_short ?? t.not_judged}</span>
  if (!bought) return <><Tag tone={open ? 'warn' : t.adequate ? 'ok' : 'err'}>{verdict}</Tag>{why}</>
  return (
    <>
    <span className="whitespace-nowrap">
      <Tag tone="accent">planned</Tag>{' '}
      <span className="text-muted">
        (drafted rating {verdict} · bought as {bought.units} × <span title={bought.library_id ?? undefined}>{bought.library_id ? assetLabel(bought.library_id) : '—'}</span>{t.n_minus_1 ? ' for N-1' : ''})
      </span>
    </span>
      {why}
    </>
  )
}

/** Hands a downloaded zip to the browser as `<bundle>_<tool>.zip`, so the PSS/E and the PowerFactory case
 *  of one hour do not share a file name. */

/** The PSS/E hand-off of the latest run (grid-compliance 23): one case per island critical hour, each a zip
 *  of the .raw, the .dyr, the grid-forming converter parameters and the README. A case from a run older than the last edit says so. */
/** A hand-off case's island critical hour, in words ("Period 3 · hour 7"), or its name when it has none. One
 *  function for the PSS/E and PowerFactory homes and the study-chain card: both tools' cases carry the same
 *  `hour` (the snapshot's place in the period, from the same run manifest), so one word, "hour", names it. */
export function caseWhen(b: { name: string, period: number | null, hour: number | null }): string {
  return b.period != null && b.hour != null ? `Period ${b.period} · hour ${b.hour}` : b.name
}
/** What cases from before an app update get wrong, or null: every load with data-centre parameters, and the capacitor
 *  banks and shunt reactors left out. One notice for both. */
function oldCaseNotice(bundles: { load_kinds_known?: boolean | null; shunts?: string }[]): string | null {
  const loads = bundles.some(b => b.load_kinds_known === false)
  const shunts = bundles.some(b => b.shunts === 'left_out')
  if (!loads && !shunts) return null
  const one = bundles.length === 1
  return [
    one ? 'This case was written before an app update.' : 'These cases were written before an app update.',
    loads && `${one ? 'It gives' : 'They give'} every load data-centre load parameters, also a load that is not IT.`,
    shunts && `${one ? 'It' : 'They'} ${loads ? 'also ' : ''}${one ? 'leaves' : 'leave'} out the campus’s capacitor banks and shunt reactors.`,
    `Run the study again in the Grid study panel to correct ${one ? 'it' : 'them'}.`,
  ].filter(Boolean).join(' ')
}

/** The same words as a button's accessible name tail ("period 3, hour 7"). */
export const caseWhenAria = (b: { name: string, period: number | null, hour: number | null }): string =>
  caseWhen(b).replace(/^Period/, 'period').replace(' · ', ', ')

/** At most five, then how many more. */
const firstFive = (words: string[]): string =>
  words.length > 5 ? `${words.slice(0, 5).join(', ')} and ${words.length - 5} more` : words.join(', ')

/** The hours for which the installed equipment does not reach the required reactive range, the largest gap first. */
function PsseShortfall({ bundles }: { bundles: PsseBundle[] }) {
  const gap = (b: PsseBundle) => b.reactive?.not_installed_mvar ?? 0
  const short = bundles.filter(b => gap(b) !== 0).sort((a, b) => Math.abs(gap(b)) - Math.abs(gap(a)))
  if (short.length === 0) return null
  const size = (b: PsseBundle) => `${num(Math.abs(gap(b)))} Mvar`
  const kind = (b: PsseBundle) => gap(b) > 0 ? 'capacitive' : 'inductive'
  return (
    <p data-testid="psse-shortfall" className="text-[12px] text-warn mb-2">
      {short.length === 1
        ? `In ${caseWhen(short[0])} the installed equipment is ${size(short[0])} (${kind(short[0])}) short of the required range. The case holds only what is installed.`
        : `In ${short.length} cases the installed equipment is short of the required range: ${firstFive(short.map(b => `${caseWhen(b)} (${size(b)} ${kind(b)})`))}. These cases hold only what is installed.`}
    </p>
  )
}

/** The harmonic filter in the cases, which the study's reactive check does not count. Every case holds the same one. */
function PsseFilter({ bundles }: { bundles: PsseBundle[] }) {
  const filters = bundles.map(b => b.reactive?.filters ?? []).find(f => f.length > 0)
  if (!filters) return null
  return (
    <p data-testid="psse-filter" className="text-[12px] text-warn mb-2">
      The harmonic filter comes on top of the hour in each case: {firstFive(filters.map(f => `${f.name} at ${f.bus} (${num(f.q_mvar)} Mvar)`))}. The study's reactive check does not count it, so the exchange at the connection point differs from the study's results.
    </p>
  )
}

/** Why these cases are not corrected: one sentence for each reason, with its hours when there are several reasons. */
function whyUncorrected(before: PsseBundle[]): string {
  const hours = new Map<string, string[]>()
  for (const b of before) {
    const why = b.reactive ? b.reactive.why ?? 'The README says why.' : 'Run the study again to get the corrected hour.'
    hours.set(why, [...(hours.get(why) ?? []), caseWhen(b)])
  }
  if (hours.size === 1) return [...hours.keys()][0]
  return [...hours].map(([why, when]) => `${firstFive(when)}: ${why}`).join(' ')
}

/** Whether the cases are their hours before or after the study's reactive correction. */
function PsseReactive({ bundles }: { bundles: PsseBundle[] }) {
  const banks = (of: PsseBundle[]) => of.some(b => b.shunts === 'written')
  const after = bundles.filter(b => b.reactive?.state === 'after')
  if (after.length > 0 && after.length === bundles.length) return (
    <p data-testid="psse-corrected" className="text-[12px] text-muted mb-2">
      Each case holds its hour after reactive correction: {banks(after) && 'the steps of the capacitor banks and shunt reactors, and '}the converters' reactive power {banks(after) ? 'are those' : 'is that'} of the study's reactive check. The README names the values.
    </p>
  )
  const before = bundles.filter(b => b.reactive?.state !== 'after' && (b.shunts === 'written' || b.shunts === 'none'))
  if (before.length === 0) return null
  const which = after.length === 0
    ? 'Each case holds its hour before reactive correction:'
    : `Before reactive correction: ${firstFive(before.map(caseWhen))}. In a case like this`
  return (
    <p data-testid="psse-uncorrected" className="text-[12px] text-warn mb-2">
      {which} {banks(before) && 'the capacitor banks and shunt reactors are switched off, and '}the converters give no reactive power. Voltages and reactive power in the case can therefore differ from the study's results with the correction.
      {' '}{whyUncorrected(before)}
    </p>
  )
}

export function CampusPsseSection({ name }: { name: string }) {
  const psse = useQuery({ queryKey: ['campus-psse', name], queryFn: () => campusApi.psse(name), retry: false })
  const guided = useUIStore(st => st.uiMode) === 'guided'
  const [failure, setFailure] = useState<string | null>(null)
  const d = psse.data
  const oldCases = oldCaseNotice(d?.bundles ?? [])
  // Said once above the list when every case lacks the same, else beside each case that lacks something.
  const gaps = (d?.bundles ?? []).map(b => incompleteWords(b.incomplete))
  const sharedGap = gaps.length > 1 && gaps[0] != null && gaps.every(g => g === gaps[0])
  let body: ReactNode
  if (psse.isError) body = <p data-testid="psse-error" className="text-[12px] text-warn">The PSS/E cases could not be loaded. Reload the page to try again.</p>
  else if (!d) body = <p className="text-[12px] text-muted">Loading the PSS/E cases</p>
  else if (!d.has_run) body = <p data-testid="psse-none" className="text-[12px] text-muted">No grid study has run yet. Run the study in the Grid study panel. It then writes one PSS/E case for each island critical hour.</p>
  else if (d.error) body = <p data-testid="psse-write-error" className="text-[12px] text-warn">The study could not write the PSS/E cases. The other results are not affected. Run the study again.</p>
  else if (d.bundles.length === 0) body = <p data-testid="psse-skipped" className="text-[12px] text-muted">This run has no island critical hours, so there is no PSS/E case. Add island data to the campus, then run the study again.</p>
  else body = (
    <>
      {d.stale && (
        <p data-testid="psse-stale" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">
          These cases are out of date: the campus, the project or the app's own checks changed after this run. Run the study again before sending them.
        </p>
      )}
      {d.hours_note && <p data-testid="psse-hours-note" className="text-[12px] text-warn mb-2">{d.hours_note}</p>}
      {oldCases && (
        <p data-testid="psse-old-loads" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">{oldCases}</p>
      )}
      {d.bundles.some(b => b.shunts === 'unknown') && (
        <p data-testid="psse-shunts-unknown" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">
          A file of this run cannot be read, so a case may leave out capacitor banks and shunt reactors. Run the study again in the Grid study panel.
        </p>
      )}
      <PsseReactive bundles={d.bundles} />
      <PsseShortfall bundles={d.bundles} />
      <PsseFilter bundles={d.bundles} />
      {sharedGap && (
        <p data-testid="psse-incomplete" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">{incompleteWords(d.bundles[0].incomplete, true)}</p>
      )}
      <ul className="space-y-1">
        {d.bundles.map(b => (
          <li key={b.name} data-testid={`psse-bundle-${b.name}`} className="text-[12px]">
           <div className="flex items-center gap-3">
            <span className="whitespace-nowrap">{caseWhen(b)}</span>
            <span className="text-muted tabular-nums">{b.files.length} {b.files.length === 1 ? 'file' : 'files'}, {Math.max(1, Math.round(b.size / 1024))} kB</span>
            <CaseDownloadButton tool="psse" project={name} bundle={b.name} onStart={() => setFailure(null)} onFailure={setFailure}
              when={caseWhenAria(b)} />
           </div>
           {!sharedGap && incompleteWords(b.incomplete) && (
             <p data-testid={`psse-incomplete-${b.name}`} className="text-[12px] text-warn mt-0.5">{incompleteWords(b.incomplete)}</p>
           )}
           <ModelAssignment rows={b.assignment} guided={guided} />
           <EmtResults name={name} bundle={b.name} />
          </li>
        ))}
      </ul>
      {d.run_at && <p className="text-[11px] text-muted mt-1">From the run of {d.run_at.slice(0, 16).replace('T', ' ')} UTC.</p>}
      {failure && <p data-testid="psse-download-error" className="text-[12px] text-warn mt-1">{failure}</p>}
    </>
  )
  return (
    <PageSection title="PSS/E case" hint="the island critical hours, grid-connected before the trip, for the TSO's PSS/E">
      {body}
      {/* Always on screen, so a link's scroll request finds it before the listing loads. */}
      <div data-panel-section={SHEET_SECTION}>
        {d?.control_settings && <ControlSettingsBlock name={name} sheet={d.control_settings} />}
      </div>
    </PageSection>
  )
}

/** A long list folds after this many names, behind "(N more) Show all" (the banner-list rule). */
export const FOLD_AFTER = 5

/** The quantity each attribute the DGS writer can leave out names (gridspine `NOT_WRITTEN_COLUMNS`'
 *  `attribute`); the engine key itself never reaches the user. */
const PF_QUANTITY: Record<string, string> = { p_mw: 'active power', q_mvar: 'reactive power' }

/** The manifest's own words for the check every case waits on (gridspine `PENDING_VERIFICATION`). */
const PF_PENDING_ATTRIBUTE_NAMES = 'attribute names pending verification on first PowerFactory import'

/** A value a PowerFactory case leaves out, by its element and quantity ("PV 1 reactive power");
 *  an unknown attribute reads as the element alone. */
export function powerFactoryValueName(i: PowerFactoryNotWritten): string {
  return [i.element, PF_QUANTITY[i.attribute]].filter(Boolean).join(' ') || 'An unnamed element'
}


/** The checks a PowerFactory case waits on, one line each; an unreadable manifest is one line too.
 *  A case with any of them, or with a value not written, never reads as complete. */
export function powerFactoryGaps(b: PowerFactoryBundle): string[] {
  if (b.not_written == null || b.pending_verification == null) {
    return ["This case's manifest cannot be read, so what it leaves out is unknown. Run the study again before sending it."]
  }
  return b.pending_items.map(item => (item.trim() === PF_PENDING_ATTRIBUTE_NAMES
    ? 'Check on first import into PowerFactory: the attribute names are not yet verified.'
    : `Check on first import into PowerFactory: ${item.trim().replace(/\.$/, '')}.`))
}

/** The values a case leaves out, by name, folded after five behind "(N more) Show all". */
function PowerFactoryNotWritten({ b }: { b: PowerFactoryBundle }) {
  const [open, setOpen] = useState(false)
  const names = b.not_written_items.map(powerFactoryValueName)
  if (b.not_written == null || names.length === 0) return null
  const folded = names.length > FOLD_AFTER && !open
  return (
    <p data-testid={`pf-not-written-${b.name}`} className="text-[12px] text-warn mt-0.5">
      {names.length} {names.length === 1 ? 'value' : 'values'} not written:{' '}
      <span data-testid={`pf-not-written-names-${b.name}`}>{(folded ? names.slice(0, FOLD_AFTER) : names).join(', ')}</span>
      {names.length > FOLD_AFTER && (
        <>
          {' '}
          <button type="button" data-testid={`pf-not-written-toggle-${b.name}`} aria-expanded={open}
            className="text-text" onClick={() => setOpen(o => !o)}>
            {open
              ? <span className="underline">Show fewer</span>
              : <><span className="text-muted">({names.length - FOLD_AFTER} more)</span> <span className="underline">Show all</span></>}
          </button>
        </>
      )}
      . See manifest.json in the zip.
    </p>
  )
}

/** How long the download-failed notice stays before it clears. */
const PF_NOTICE_MS = 8000
/** Differing island values the campus file's note lists before "and N more". */
const NOTES_SHOWN = 5

const INFINITE: Record<InfiniteValue['what'], string> = {
  reactive_demand: 'The reactive demand of', demand: 'The power demand of', size: 'The size of', hours: 'The storage hours of',
  length: 'The length of', resistance: 'The resistance of', reactance: 'The reactance of', susceptance: 'The susceptance of',
  efficiency: 'The efficiency of', lowest_limit: 'The minimum flow of', voltage: 'The voltage of bus',
  fault_level: 'The grid’s fault level at',
}
function InfiniteValues({ values }: { values: InfiniteValue[] }) {
  if (!values.length) return null
  const more = values.length - NOTES_SHOWN
  return (
    <div data-testid="campus-infinite-values" className="text-[11.5px] text-warn mb-2">
      {values.slice(0, NOTES_SHOWN).map(v => (
        <p key={`${v.what} ${v.name}`}>{INFINITE[v.what]} “{v.name}” {v.what === 'hours' ? 'are infinite, so they are not used here. Correct them' : 'is infinite, so it is not used here. Correct it'} in the project.</p>
      ))}
      {more > 0 && <p>and {more} more infinite {more === 1 ? 'value is' : 'values are'} not used here.</p>}
    </div>
  )
}

/** Opens the Grid study panel with a Back pill to the results tab the link sits in. */
function openGridStudyFrom(tab: Exclude<CampusResultsPart, 'all'>) {
  withReturnFrom(() => openPanel('scenarios', 'campusStudy'), ALL_TABS.find(t => t.id === tab)?.label)
}

export function CampusPowerFactorySection({ name }: { name: string }) {
  const pf = useQuery({ queryKey: ['campus-powerfactory', name], queryFn: () => campusApi.powerfactory(name), retry: false })
  const [failure, setFailure] = useState<string | null>(null)
  // The notice clears after a while, or when the next download starts; it never sits stale.
  useEffect(() => {
    if (!failure) return
    const t = setTimeout(() => setFailure(null), PF_NOTICE_MS)
    return () => clearTimeout(t)
  }, [failure])
  const d = pf.data
  const gridStudy = { label: 'Grid study ›', onClick: () => openGridStudyFrom('grid_code') }
  let body: ReactNode
  if (pf.isError) body = <div data-testid="pf-error"><ResultState state="unavailable" reason="The PowerFactory cases could not be read. Try again in a moment." /></div>
  else if (!d) body = <p className="text-[12px] text-muted">Loading the PowerFactory cases</p>
  else if (!d.has_run) body = <div data-testid="pf-none"><ResultState state="not_run" action={gridStudy} reason="No grid study has run yet. Run the study in the Grid study panel. It then writes one PowerFactory case for each island critical hour." /></div>
  else if (!d.has_powerfactory) body = <div data-testid="pf-older-run"><ResultState state="not_run" action={gridStudy} reason="This run was made before the PowerFactory export. Run the study again to write the PowerFactory cases." /></div>
  else if (d.error) body = <p data-testid="pf-write-error" className="text-[12px] text-warn">The study could not write the PowerFactory cases. The other results are not affected. Run the study again.</p>
  else if (d.bundles.length === 0) body = (
    <p data-testid="pf-skipped" className="text-[12px] text-muted">
      This run has no island critical hours, so there is no PowerFactory case. Add island data in the Island
      section of the Grid study panel, then run the study again.{' '}
      <button type="button" data-testid="pf-grid-study-link" className="underline" onClick={gridStudy.onClick}>
        {gridStudy.label}
      </button>
    </p>
  )
  else body = (
    <>
      {d.stale && (
        <p data-testid="pf-stale" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2 mb-2">
          These cases are out of date: the campus, the project or the app's own checks changed after this run. Run the study again before sending them.
        </p>
      )}
      {d.hours_note && <p data-testid="pf-hours-note" className="text-[12px] text-warn mb-2">{d.hours_note}</p>}
      <ul className="space-y-2">
        {d.bundles.map(b => (
          <li key={b.name} data-testid={`pf-bundle-${b.name}`} className="text-[12px]">
            <div className="flex items-center gap-3">
              <span data-testid={`pf-row-${b.name}`} className="whitespace-nowrap tabular-nums">
                {caseWhen(b)}
                <span className="text-muted"> · {b.files.length} {b.files.length === 1 ? 'file' : 'files'} · {Math.max(1, Math.round(b.size / 1024))} kB</span>
              </span>
              <CaseDownloadButton tool="powerfactory" project={name} bundle={b.name} onStart={() => setFailure(null)} onFailure={setFailure}
                when={caseWhenAria(b)} />
            </div>
            <PowerFactoryNotWritten b={b} />
            {powerFactoryGaps(b).map((line, i) => (
              <p key={i} data-testid={`pf-gap-${b.name}`} className="text-[12px] text-warn mt-0.5">{line}</p>
            ))}
          </li>
        ))}
      </ul>
      {d.run_at && <p className="text-[11px] text-muted mt-1">From the run of {d.run_at.slice(0, 16).replace('T', ' ')} UTC.</p>}
      <div role="status" aria-live="polite">
        {failure && <p data-testid="pf-download-error" className="text-[12px] text-warn mt-1">{failure}</p>}
      </div>
    </>
  )
  return (
    <PageSection title="PowerFactory case" hint="the island critical hours as DGS files, for the TSO's PowerFactory">
      {body}
    </PageSection>
  )
}

/** A check row with no limit never reads pass: it reads "not checked". */
export function passNeedsLimit(s: CheckStatus, limit: number | null | undefined, lo?: number | null, hi?: number | null): CheckStatus {
  return s === 'pass' && limit == null && (lo == null || hi == null) ? 'unknown' : s
}

/** "Fails in 3 of 168 hours", under a verdict; null for a check of no hour and for an older run. */
export function hoursText(judged?: number | null, failing?: number | null, unsolved?: number | null, total?: number): string | null {
  if (judged == null || failing == null) return null
  // `total`: the hours of the run, for a check that judged chosen ones
  const some = total != null && judged + (unsolved ?? 0) < total
  const found = some ? `${failing > 0 ? `Fails in ${failing}, ` : ''}${judged} of ${total} hours judged`
    : failing > 0 ? `Fails in ${failing} of ${judged} hours` : `${judged} ${judged === 1 ? 'hour' : 'hours'} judged`
  return unsolved ? `${found}, ${unsolved} without a solution` : found
}

/** The backend's words for a verdict on chosen hours; the page says it under the verdict and below the table. */
const CHOSEN_HOURS = /\s*Judged at the chosen hours only, \d+ of \d+\.$/

function HoursNote({ text }: { text: string | null }) {
  return text ? <span className="block text-[11px] text-muted whitespace-nowrap tabular-nums mt-0.5">{text}</span> : null
}

function StatusTag({ s, detail }: { s: CheckStatus; detail?: string | null }) {
  // unknown is "no limit" only when the profile sets none; a missing input is "not checked", its detail says which
  const text = s === 'unknown' && detail === NO_LIMIT_DETAIL ? 'no limit' : STATUS_TEXT[s]
  return <Tag tone={STATUS_TONE[s]}>{text}</Tag>
}

/** `show` picks the part of the results a Results tab mounts: the grid-code compliance
 *  (Grid code & connection), or the electrical design (investment, transformers,
 *  compensation, short circuit, critical hours); the Grid study results panel shows both. */
export type CampusResultsPart = 'all' | 'grid_code' | 'electrical_design'

function ResultsSection({ state, pending, name, show = 'all', schedule }: {
  state: CampusState; pending: boolean; name: string; show?: CampusResultsPart
  /** The Electrical design tab's bound equipment schedule (A5.2 S6d), for the switchgear table. */
  schedule?: ShownPart<EquipmentSchedule>
}) {
  const grid = show !== 'electrical_design'
  const design = show !== 'grid_code'
  const r = state.results!
  const isDc = useIsDcProject(name)
  const req = r.requirement
  // The investment's table re-solves every check with the assets in place; without it
  // the "with measures" column is part one's recommendation, and some checks are not re-checked.
  const invested = r.compliance_invested != null
  const rows: ComplianceRow[] = r.compliance_invested ?? r.compliance
  const noResult = rows.find(c => c.no_result)?.no_result
  // As is, the sizing judged every hour; the investment's own table solves the chosen ones.
  const everyHour = new Map(r.compliance.map(c => [c.check, c]))
  // What the grid code asks that no steady-state check here can show, each named once.
  const rms = [...new Set((r.reported_requirements ?? []).map(q => q.requirement))]
  return (
    <>
      {pending && (
        <p data-testid="campus-run-pending" role="status"
           className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2">
          A study run is going on in the backend: the results below are from the previous run, not the one being
          run. They are replaced when it ends.
        </p>
      )}
      {(state.stale || state.grid_code_changed) && (
        <p data-testid="campus-results-stale" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2">
          {state.stale && (state.chosen_hours_only
            ? 'This run judged the chosen hours only, not every hour, so it can miss the worst one. Run the study again before using these numbers.'
            : state.island_out_of_date
              ?? "The campus file, the project or the app's own checks have changed since this run. Run the study again before using these numbers.")}
          {state.stale && state.grid_code_changed && ' '}
          {state.grid_code_changed && GRID_CODE_CHANGED}
        </p>
      )}
      {(r.branch_years ?? []).length > 0 && (
        <div data-testid="campus-branch-years" role="status"
             className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2">
          {(r.branch_years ?? []).map(note => <p key={note}>{note}</p>)}
        </div>
      )}
      {r.not_calculated && (
        <p data-testid="campus-not-calculated" role="status" className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2">
          {r.not_calculated}
        </p>
      )}
      {design && <CampusInvestmentSection state={state} />}
      {!design && r.investment_out_of_date && (
        <p data-testid="grid-code-out-of-date" role="status"
           className="text-[12px] text-warn border border-warn/40 rounded px-3 py-2">
          Out of date: the checks with the purchased assets looked at the critical hours only, so they can fail at
          another hour. Run the study again before using them.
        </p>
      )}

      {grid && <PageSection
        panelSection="grid_code_results"
        title="PCC compliance"
        hint={invested ? 'as the campus is, and with the purchased assets, re-solved' : 'as the campus is, and with the recommended measures'}
      >
        <TableScroll>
          <table className="w-full text-[12px]">
            <thead>
              <tr className="text-left text-muted">
                <th className="font-normal pr-3">Check</th><th className="font-normal pr-3">As is</th>
                <th className="font-normal pr-3">{invested ? 'With the assets (AC re-solved)' : 'With measures'}</th>
                <th className="font-normal pr-3">{invested ? 'Worst with the assets' : 'Worst'}</th>
                <th className="font-normal pr-3">Limit</th><th className="font-normal">Detail · rule</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(c => {
                // With the investment, the "with" side is an AC result of the campus as bought, read at its
                // own worst hour and case (a run from before they were kept has none: no hour is shown
                // rather than the as-is one).
                const w = c as InvestedComplianceRow
                const now = everyHour.get(c.check) ?? c
                const value = invested ? w.value_with_measures : c.value
                const whole = invested
                  ? (r.hours ? w.detail_with_measures?.replace(CHOSEN_HOURS, '') : w.detail_with_measures) : c.detail
                // the same reason in every row: short here, whole once below the table
                const detail = c.no_result ? whole?.replace(c.no_result, c.no_result_short ?? c.no_result) : whole
                // the limit the displayed verdict used: the re-solved one when it was kept
                const limit = invested ? (w.limit_with_measures ?? c.limit) : c.limit
                const limitMin = invested ? (w.limit_min_with_measures ?? c.limit_min) : c.limit_min
                const limitMax = invested ? (w.limit_max_with_measures ?? c.limit_max) : c.limit_max
                const at = invested
                  ? where(w.worst_period_with_measures, w.worst_hour_with_measures, w.worst_case_with_measures)
                  : where(c.worst_period, c.worst_hour, c.worst_case)
                return (
                  <tr key={c.check} data-testid={`compliance-${c.check}`} className="border-t border-border">
                    <td className="py-1 pr-3 whitespace-nowrap align-top">{CHECK_LABEL[c.check] ?? c.check}</td>
                    <td className="pr-3 align-top"><StatusTag s={passNeedsLimit(now.status_as_is, now.limit, now.limit_min, now.limit_max)} detail={now.detail} />
                      <HoursNote text={hoursText(now.hours_judged, now.hours_failing, now.hours_unsolved)} />
                      {/* the Worst and Limit columns are the re-solved ones: the as-is value stands with its own verdict */}
                      {invested && now.value != null && (
                        <HoursNote text={`Worst ${num(now.value, 3)} ${now.unit ?? ''}`.trim()
                          + (now.limit != null && now.limit !== limit ? `, limit ${num(now.limit, 3)}` : '')} />
                      )}</td>
                    <td className="pr-3 align-top">{invested && r.investment_out_of_date
                      ? <span className="whitespace-nowrap"><Tag tone="neutral">out of date</Tag></span>
                      : <><StatusTag s={passNeedsLimit(c.status_with_measures, limit, limitMin, limitMax)} detail={detail} />
                        {invested && <HoursNote text={hoursText(w.hours_judged_with_measures, w.hours_failing_with_measures, w.hours_unsolved_with_measures, r.hours?.hours_total)} />}</>}</td>
                    <td data-testid={`compliance-worst-${c.check}`} className="pr-3 whitespace-nowrap align-top tabular-nums">
                      {value == null ? '—' : `${num(value, 3)} ${c.unit ?? ''}`} <span className="block text-muted">{at}</span>
                    </td>
                    <td data-testid={`compliance-limit-${c.check}`} className="pr-3 whitespace-nowrap align-top tabular-nums text-muted">
                    {/* a unitless row (the power factor) reads back from the CSV with a null unit */}
                    {/* a band with a negative edge reads "−a to b": an en dash beside a minus is hard to read */}
                    {limitMin != null && limitMax != null
                      ? (limitMin < 0
                        ? `${bandEdge(limitMin)} to ${bandEdge(limitMax)} ${c.unit ?? ''}`
                        : `${num(limitMin, 3)}–${num(limitMax, 3)} ${c.unit ?? ''}`).trim()
                      : limit == null ? (c.no_result && c.check === 'campus_voltage' || c.check.startsWith('switch_') ? '—' : 'no limit set') : `${num(limit, 3)} ${c.unit ?? ''}`.trim()}
                  </td>
                    <td className="align-top min-w-[16rem]">
                      <div>{c.links_note ? [c.links_note, c.as_drawn && `As drawn: ${c.as_drawn}`].filter(Boolean).join(' ') : detail}</div>
                      {/* the cases are solved with the bought equipment when there is any, else with the campus as it is */}
                      <LoadPfLines check={c.check} results={r.load_pf}
                                   base={invested ? c.status_with_measures : c.status_as_is} withMeasures={c.status_with_measures} />
                      {/* a row without a limit has no clause, and so no source to tag */}
                      {c.clause && (
                        <div className="text-[11px] text-muted flex items-start gap-1.5 mt-0.5">
                          <Tag tone={c.source === 'code' ? 'accent' : 'warn'}>{c.source}</Tag><span>{c.clause}</span>
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </TableScroll>
        {noResult && (
          <p data-testid="compliance-no-supply" className="text-[11px] text-muted mt-2">{noResult}</p>
        )}
        {r.links_reason && rows.some(c => c.links_note) && (
          <p data-testid="compliance-links-reason" className="text-[12px] mt-2">{sentence(r.links_reason)}</p>
        )}
        {r.unsolved?.out && (
          <p data-testid="compliance-no-solution" className="text-[11px] text-muted mt-2">
            No solution can mean that the remaining equipment cannot carry the load. It is not proof of it.
          </p>
        )}
        {r.unsolved?.older && (
          <p data-testid="compliance-older-run" className="text-[11px] text-warn mt-2">
            This run is from before the app checked for hours without a solution. Run the campus study again.
          </p>
        )}
        <p className="text-[11px] text-muted mt-2">
          PCC reactive band {req.q_limit_mvar == null ? '—' : `±${numU(req.q_limit_mvar, 'Mvar')}`} ({req.clause}); P_ref {numU(req.p_ref_mw, 'MW')}, {req.p_ref_from}.
        </p>
        {r.hours && (
          <p data-testid="compliance-hours" className="text-[11px] text-muted mt-1">
            {r.hours.hours_judged < r.hours.hours_total
              ? `The checks as is cover the ${r.hours.hours_total} hours of the run; ${r.hours.hours_total - r.hours.hours_judged} of them have no load-flow solution.`
              : `The checks as is cover all ${r.hours.hours_total} hours of the run.`}
            {invested && r.hours.studied_further < r.hours.hours_total
              && ` The re-check with the assets judged ${r.hours.studied_further} chosen hours, the worst ones of the sizing among them.`}
            {!!r.load_pf?.rows?.length && r.hours.studied_further < r.hours.hours_total
              && ' The checks at other load power factors judged chosen hours only.'}
          </p>
        )}
        <LoadPfSummary results={r.load_pf} joint={!!state.milp?.results} />
        {rms.length > 0 && (
          <p data-testid="compliance-rms" className="text-[11px] text-muted mt-1">
            Needs an RMS study (not checked here): {rms.join(' · ')}
          </p>
        )}
      </PageSection>}

      {grid && <CampusUnitQCurveSection rows={r.ibr_q_curve} notComputed={r.ibr_q_curve_not_computed} />}

      {grid && <CampusHarmonicScanSection scan={r.harmonic_scan} filter={r.harmonic_filter} />}

      {grid && <CampusHarmonicEmissionSection emission={r.harmonic_emission} />}

      {grid && <CampusDipsRestartSection dips={r.dips_restart} dc={isDc} />}

      {grid && r.not_calculated && (
        <PageSection title="PSS/E and PowerFactory cases">
          <p data-testid="campus-cases-closed" className="text-[12px] text-muted">{NOT_CALCULATED}</p>
        </PageSection>
      )}
      {grid && !r.not_calculated && <CampusPsseSection name={name} />}
      {grid && !r.not_calculated && <CampusPowerFactorySection name={name} />}

      {design && <>
      <PageSection panelSection="electrical_design" title="Transformers" hint="worst hour, intact and N-1, with the design margin">
        <TableScroll>
          <table className="w-full text-[12px]">
            <thead>
              <tr className="text-left text-muted">
                <th className="font-normal pr-3">Group</th><th className="font-normal pr-3">Now</th>
                <th className="font-normal pr-3">Peak S intact</th><th className="font-normal pr-3">Peak S N-1</th>
                <th className="font-normal pr-3">Required per unit</th><th className="font-normal pr-3">Recommended</th>
                <th className="font-normal">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {r.transformers.map(t => (
                <tr key={t.group} data-testid={`trafo-${t.group}`} className="border-t border-border">
                  <td className="py-1 pr-3 whitespace-nowrap">{t.group}</td>
                  <td className="pr-3 whitespace-nowrap tabular-nums">{t.unit_ratings_mva || `${t.units} × ${num(t.unit_rating_mva)}`} MVA</td>
                  <td className="pr-3 tabular-nums">{num(t.max_s_intact_mva)} MVA</td>
                  <td className="pr-3 tabular-nums">{t.n_minus_1 ? `${num(t.max_s_n1_mva)} MVA` : '—'}</td>
                  <td className="pr-3 tabular-nums">{num(t.required_unit_mva)} MVA</td>
                  <td className="pr-3 whitespace-nowrap tabular-nums">{t.recommended_unit_mva == null ? '—' : `${t.units} × ${num(t.recommended_unit_mva)} MVA`}
                    {t.recommended_unit_mva != null && t.unconverged_hours > 0 && <span className="block max-w-[11rem] whitespace-normal text-muted">
                      Not confirmed: {t.unconverged_hours === 1 ? '1 hour without a load-flow solution is'
                        : `${t.unconverged_hours} hours without a load-flow solution are`} left out.</span>}</td>
                  <td data-testid={`trafo-verdict-${t.group}`}><TrafoVerdict t={t} bought={boughtFor(r.investment, t.group)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
        {r.links_reason && r.transformers.some(t => t.note) && (
          <p data-testid="trafo-links-reason" className="text-[12px] mt-2">{sentence(r.links_reason)}</p>
        )}
      </PageSection>

      <PageSection title="Reactive compensation" hint="after the inverters' own headroom, sized to the worst hour. Recommended is an estimate with the design margin. The purchase has no margin: the limit itself decides">
        <TableScroll>
          <table className="w-full text-[12px]">
            <tbody>
              {r.compensation.map(c => (
                <tr key={c.direction} data-testid={`comp-${c.direction}`} className="border-t border-border first:border-0">
                  <td className="py-1 pr-3 capitalize">{c.direction}</td>
                  <td className="pr-3 tabular-nums">required {numU(c.required_mvar, 'Mvar')}</td>
                  <td className="pr-3 tabular-nums font-semibold">recommended {numU(c.recommended_mvar, 'Mvar')}</td>
                  <td className="text-muted">{where(c.worst_period, c.worst_hour)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
        {r.compensation[0]?.not_judged && (
          <p data-testid="comp-not-judged" className="mt-1 text-[11px] text-muted">{r.compensation[0].not_judged}</p>
        )}
      </PageSection>

      <PageSection title="Short circuit" hint="IEC 60909, every installed unit energised, per period">
        <TableScroll>
          <table className="w-full text-[12px]">
            <thead>
              <tr className="text-left text-muted">
                <th className="font-normal pr-3">Period</th><th className="font-normal pr-3">Bus</th>
                <th className="font-normal pr-3">kV</th><th className="font-normal pr-3">Ik'' max</th>
                <th className="font-normal pr-3">ip</th><th className="font-normal pr-3">Ik'' min</th>
                <th className="font-normal pr-3" title="Voltage factors of IEC 60909-0:2016. Voltage tolerance at low voltage: 10 % (assumed). Taken from published descriptions of the standard, not from its text.">Ik'' min, hot cables</th>
                <th className="font-normal pr-3">Rating</th><th className="font-normal">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {r.short_circuit.map(f => (
                <tr key={`${f.bus}-${f.period}`} data-testid={`fault-${f.bus}-${f.period}`} className="border-t border-border">
                  <td className="py-1 pr-3">{f.period}</td><td className="pr-3">{f.bus}</td>
                  <td className="pr-3 tabular-nums">{num(f.vn_kv)}</td>
                  <td className="pr-3 tabular-nums">
                    {f.position != null && f.ikss_max_ka == null ? 'No supply' : `${range(f.ikss_max_ka, f.ikss_max_high_ka)} kA`}
                    {f.position && <span className="block text-[11px] text-muted">Highest {f.position}</span>}
                  </td>
                  <td className="pr-3 tabular-nums">{f.ip_max_ka == null ? '—' : `${range(f.ip_max_ka, f.ip_max_high_ka)} kA`}</td>
                  <td className="pr-3 tabular-nums">{numU(f.ikss_min_ka, 'kA')}</td>
                  <td className={`pr-3 ${f.ikss_min_end_ka == null ? 'text-muted' : 'tabular-nums'}`}>{f.ikss_min_end_ka == null ? 'Not calculated' : `${num(f.ikss_min_end_ka)} kA`}</td>
                  <td className={`pr-3 ${f.rated_ka == null ? 'text-muted' : 'tabular-nums'}`}>{f.rated_ka == null ? 'Not declared' : `${num(f.rated_ka)} kA`}</td>
                  <td>{f.adequate == null ? (f.rated_ka == null ? <Tag tone="neutral">nothing to judge against</Tag>
                    : f.position != null && !f.detail.startsWith('not decided')
                    ? <><Tag tone="neutral">not checked</Tag><span className="block text-[11px] text-muted">{f.detail}</span></>
                    : <Tag tone="warn">{[f.ikss_max_ka, f.ip_max_ka, f.ikss_max_high_ka, f.ip_max_high_ka].some(ka => ka === null) ? 'current not known' : 'not decided'}</Tag>)
                    : <Tag tone={f.adequate ? 'ok' : 'err'}>{f.adequate ? 'within rating' : 'over rating'}</Tag>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
        {motorNotes(r.short_circuit).map(([note, periods]) => (
          <p key={note} data-testid="fault-motor-note" className="text-[11px] text-muted mt-1">{`${periods}Ik'' max and ip: ${note}.`}</p>
        ))}
        {r.short_circuit.length > 0 && (
          <p className="text-[11px] text-muted mt-1" data-testid="fault-minima-note">
            {r.short_circuit.every(f => f.ikss_min_end_ka === null)
              ? "Ik'' min has the cables at 90 °C. The minimum with hot cables is not calculated for a campus with switches."
              : r.short_circuit.every(f => f.ikss_min_end_ka == null)
              ? "This run is from before the change: its Ik'' min has the cables at 80 °C. Run the campus study again to get both minima."
              : "Ik'' min has the cables at 90 °C, for figures of normal operation. The minimum with hot cables has them as hot as a fault of 1 s leaves them, copper assumed. Relays are judged with hot cables, each with its own clearing time."}
          </p>
        )}
        {r.not_calculated ? (
          <p data-testid="switchgear-closed" className="text-[12px] text-muted mt-3">Switchgear rating to buy. {NOT_CALCULATED}</p>
        ) : <SwitchgearRatingTable shown={schedule} />}
      </PageSection>

      <PageSection title="Critical hours" count={r.selection.length} hint="selected per investment period">
        <ul className="text-[12px] space-y-0.5">
          {r.selection.map(s => (
            <li key={`${s.period}-${s.hour}`} className="tabular-nums">
              {s.period} · h{s.hour} <span className="text-muted">— {s.reasons.map(criticalHourWords).join(', ')}</span>
            </li>
          ))}
        </ul>
      </PageSection>
      </>}
    </>
  )
}

/** The campus study's results as a Results tab (W10 R2): the same state the Grid study
 *  results panel reads, one part of it. A project the campus study is not for, or one
 *  without a run, says so; it never shows an empty table. */
export function CampusResultsTab({ name, part }: { name: string; part: Exclude<CampusResultsPart, 'all'> }) {
  return part === 'electrical_design' ? <ElectricalDesignBound name={name} /> : <CampusResultsRead name={name} part={part} />
}

function NotHub() {
  return (
    <EmptyState testId="campus-tab-state" title="Not available for this project">
      The campus electrical study is for capacity-expansion (hub) projects.
    </EmptyState>
  )
}

function NotRunYet({ part }: { part: Exclude<CampusResultsPart, 'all'> }) {
  return (
    <EmptyState testId="campus-tab-state" title="Not run yet"
      action={{ label: 'Run the grid checks in Grid study ›', onClick: () => openGridStudyFrom(part) }}>
      The grid study has not produced results for this project.
    </EmptyState>
  )
}

const runGoing = (s: CampusState | null | undefined) => s?.run_in_progress === true || isActiveRun(s?.run_job)

/** Electrical design reads the campus state and the equipment schedule as one bound view (A5.2 S6d): the root
 *  wears its binding, a part that could not be read says so in its own place, never as "Not run yet". */
function ElectricalDesignBound({ name }: { name: string }) {
  // Under the campus key, so whatever refreshes the campus state (a run, an apply) refreshes this view.
  const view = useQuery({
    queryKey: [...CAMPUS_KEY(name), 'displayed', 'electrical_design'], queryFn: displayedResultsApi.electricalDesign,
    retry: false,
    // While a run goes, and while the view answers 204 (not run): a first run that ends then shows its results
    // without a remount (GK B (112) #3037 ask 3); the 204 carries no run state, so it polls at the idle pace. An
    // unreadable state keeps the wait, and so does a refused read (a 409 while a run's files moved), first or
    // later; a project that is not a hub is read once.
    refetchInterval: q => (runGoing(q.state.data?.data.state) ? CAMPUS_RUN_POLL_MS
      : (q.state.data !== undefined && q.state.data?.data.state == null)
        || (isOtherKind(q.state.error) && !isWrongProjectKind(q.state.error)) ? CAMPUS_NOT_RUN_POLL_MS : false),
  })
  // A re-read with no data yet goes back to pending and drops its error: the refusal line stays until an answer,
  // so it does not flicker to "Loading…" on every poll (UX (59) #3037).
  const refused = useRef<{ name: string; error: unknown } | null>(null)
  if (view.isError) refused.current = { name, error: view.error }
  else if (view.isSuccess) refused.current = null
  const refusal = refused.current?.name === name ? refused.current : null
  if (refusal && (view.isError || view.isPending)) {
    return isWrongProjectKind(refusal.error) ? <NotHub />
      : <p className="text-[12px] text-muted" data-testid="campus-tab-state">{errorText(refusal.error)}</p>
  }
  if (view.isPending) return <p className="text-[12px] text-muted" data-testid="campus-tab-state">Loading…</p>
  // 204: the campus state has no results (the schedule is not rendered under the gate). A state that could not
  // be read is served, never this gate.
  const displayed = view.data
  if (!displayed) return <NotRunYet part="electrical_design" />
  const b = displayed.binding
  const state = displayed.data.state
  const schedule = { data: displayed.data.equipment_schedule, state: b.equipment_schedule_state ?? 'unreadable' }
  return (
    <div className="space-y-3" data-result-tab="electrical_design" data-result-binding={JSON.stringify(b)}>
      {b.state_state === 'shown' && state ? (<>
        <p className="text-[11px] text-muted" data-testid="campus-tab-from">From the Grid study (latest run).</p>
        <ResultsSection state={state} pending={runGoing(state)} name={name} show="electrical_design"
          schedule={schedule} />
      </>) : (<>
        <div data-testid="campus-tab-unreadable">
          <ResultState state="read_failed" reason="The electrical design could not be read. Try again in a moment." />
        </div>
        {schedule.state !== 'not_run' && <SwitchgearRatingTable shown={schedule} />}
      </>)}
    </div>
  )
}

function CampusResultsRead({ name, part }: { name: string; part: Exclude<CampusResultsPart, 'all'> }) {
  const state = useQuery({
    queryKey: CAMPUS_KEY(name), queryFn: () => campusApi.state(name), retry: false,
    refetchInterval: q => (q.state.data?.run_in_progress || isActiveRun(q.state.data?.run_job)
      ? CAMPUS_RUN_POLL_MS : false),
  })
  if (state.isError) {
    return isOtherKind(state.error) ? <NotHub />
      : <p className="text-[12px] text-muted" data-testid="campus-tab-state">{errorText(state.error)}</p>
  }
  if (!state.data) return <p className="text-[12px] text-muted" data-testid="campus-tab-state">Loading…</p>
  if (!state.data.results) return <NotRunYet part={part} />
  const pending = runGoing(state.data)
  return (
    <div className="space-y-3">
      <p className="text-[11px] text-muted" data-testid="campus-tab-from">From the Grid study (latest run).</p>
      <ResultsSection state={state.data} pending={pending} name={name} show={part} />
    </div>
  )
}
