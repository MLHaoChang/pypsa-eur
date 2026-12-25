// The grid-readiness scorecard (DC grid readiness 02, PR B): the advisory
// red-flag screening of GET /campus-electrical/{name}/grid-readiness, read
// only. One component, two mounts (UX review of the placement):
//
// * Expert, RUN › Issues: each row's "Go to field" opens its component, the
//   same jump the Issues rows use.
// * Guided, the Site card: no jump (it would drop the user out of Guided);
//   each row offers the card's Ask action and, where the input is a real
//   field, says where it is edited in Expert.
//
// Nothing here blocks Run (project workflow R1). A row's verdict is a word and
// an icon, never a colour alone; an unknown row says first what is missing.
import { fieldWord, type FieldWord } from '../../catalogue/fieldWords'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { networkApi } from '../../api/network'
import { nk } from '../../utils/queryKeys'
import { AlertCircle, AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, HelpCircle,
  MessageCircleQuestion } from 'lucide-react'
import { create } from 'zustand'
import { useState } from 'react'
import { campusApi, type GridReadiness, type GridReadinessAfterUnit, type GridReadinessRow,
  type GridReadinessVerdict } from '../../api/campusElectrical'
import type { FlowTarget } from '../../api/flow'
import { openFlowTargetInPlace, openPocXr } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import { useChatReadiness } from '../../hooks/useChatProfiles'
import { ask, ASK_TITLE } from '../../pages/hubDesign/delegate'
import { NO_ASSISTANT } from '../../pages/hubDesign/shared/CardShell'
import { displayName } from '../../utils/displayName'
import { ServiceSources } from './ServiceSources'
import { AfterRunChecks } from './AfterRunChecks'
import { CONNECTION_WORDS, VERDICT_WORDS } from './gridConnectionWords'
import GridComplianceSection from '../GridComplianceSection'
import { GRID_COMPLIANCE_KEY, gridComplianceApi } from '../../api/gridCompliance'

export type ScorecardMode = 'expert' | 'guided'

/** The project flow's section labels (design §2.1), for the row groups. */
export const SECTION_LABELS: Record<string, string> = {
  project: 'Project & site',
  carriers: 'Carriers & processes',
  connection: 'Connection & grid',
  loads: 'Loads & demand',
  assets: 'Assets & sizing',
  profiles: 'Time series & profiles',
  commercial: 'Commercial & parties',
  scenarios: 'Scenarios & optimisation',
  readiness: 'Readiness and run',
  results: 'Results & reports',
}

const VERDICT_STYLE: Record<GridReadinessVerdict, { Icon: typeof CheckCircle2; cls: string }> = {
  pass: { Icon: CheckCircle2, cls: 'bg-success/10 text-success border-success/25' },
  warn: { Icon: AlertTriangle, cls: 'bg-warn/10 text-warn border-warn/25' },
  fail: { Icon: AlertCircle, cls: 'bg-danger/10 text-danger border-danger/25' },
  unknown: { Icon: HelpCircle, cls: 'bg-bg-2 text-muted border-border' },
}

/** Which groups and rows are open: kept across remounts, so the Issues
 *  panel reopens as the user left it (UX review). */
interface OpenState {
  open: Record<string, boolean>
  toggle: (key: string, fallback: boolean) => void
}
export const useScorecardOpen = create<OpenState>(set => ({
  open: {},
  toggle: (key, fallback) => set(s => ({ open: { ...s.open, [key]: !(s.open[key] ?? fallback) } })),
}))

/** While a run holds the network the answer is the saved file's ("out_of_date"). A solve does not move
 *  the edit counter, so the scorecard asks again on this beat until the run lets go (GK A review). */
export const OUT_OF_DATE_REFETCH_MS = 3000

export function useGridReadiness(enabled = true) {
  const project = useUIStore(s => s.currentProject)
  // The project's edit counter, the sample the always-mounted readers poll
  // (useNetworkRevisionInvalidation): any network edit, saved or not, moves it,
  // and the scorecard reads the loaded network (DC grid-readiness walkthrough 04).
  const { data: undo, isPending: undoPending } = useQuery({
    queryKey: nk(project, 'undoInfo'),
    queryFn: () => networkApi.undoInfo(),
    refetchInterval: 3000,
    enabled: !!project && enabled,
  })
  const revision = typeof undo?.network_revision === 'number' ? undo.network_revision : null
  // Under the campus root, so a campus run's invalidation refreshes it too;
  // read again on each mount and each edit. The last verdicts stay shown while the next loads.
  // It waits for the first sample (or its failure), so a load is not read twice.
  return useQuery({
    queryKey: ['campusElectrical', 'grid_readiness', project, revision],
    queryFn: () => campusApi.gridReadiness(project ?? ''),
    enabled: !!project && enabled && !undoPending,
    staleTime: 0,
    refetchOnMount: 'always',
    // The last verdicts stay shown while the same project's next read loads; never another project's (GK B3).
    placeholderData: (prev, prevQuery) => (prevQuery?.queryKey[2] === project ? keepPreviousData(prev) : undefined),
    refetchInterval: q => (q.state.data?.network === 'out_of_date' ? OUT_OF_DATE_REFETCH_MS : false),
  })
}

export function fmt(v: GridReadinessRow['limit'] | GridReadinessRow['project_value'], unit: string | null): string {
  if (v == null) return 'not known'
  if (typeof v === 'number') return `${Number(v.toPrecision(4))}${unit ? `\u00A0${unit}` : ''}`
  if (typeof v === 'string') return v
  const lole = v as { lole_h_per_year?: number; horizon_years?: number; period?: string }
  if (typeof lole.lole_h_per_year === 'number') {
    // DC COH 03: a period count summed from snapshot weights (4.000000000000004) prints whole.
    const years = typeof lole.horizon_years === 'number' ? Number(lole.horizon_years.toPrecision(6)) : null
    return `${Number(lole.lole_h_per_year.toPrecision(3))}\u00A0h/yr${years == null ? ''
      : ` over ${years}\u00A0year${years === 1 ? '' : 's'}`}${lole.period ? ` (${lole.period} period)` : ''}`
  }
  return JSON.stringify(v)
}

/** The run's grid code was published again with other content (SCORECARD-STALE-1); the scorecard header and
 *  the campus results banner say it in the same words. */
export const GRID_CODE_CHANGED = 'Grid code changed since the last campus study run. Rerun the study to update.'

/** The notice under "Screening against …" when the profile is not the code the last campus run was held to. */
function sinceRunText(since: GridReadiness['profile']['since_run']): string | null {
  if (since?.status === 'changed') return GRID_CODE_CHANGED
  if (since?.status === 'other_profile') {
    return `The last campus study run used ${since.run_profile_title ?? since.run_profile}. Rerun the study with this grid code to update.`
  }
  return null
}

/** `word` replaces the verdict's own word, where a table says why it is unknown. */
export function VerdictChip({ verdict, word = VERDICT_WORDS[verdict] }: { verdict: GridReadinessVerdict; word?: string }) {
  const { Icon, cls } = VERDICT_STYLE[verdict]
  return (
    <span data-testid="gr-verdict" data-verdict={verdict}
      className={`shrink-0 inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10.5px] font-medium ${cls}`}>
      <Icon size={11} aria-hidden /> {word}
    </span>
  )
}

/** The summary line, the sentence the backend built once (`count.text`): "red flags" in Expert and the
 *  report, plain words in Guided. It counts the before-mitigation verdicts, the rows that pass only after
 *  the battery/UPS, and the campus run's PCC grid checks as the after-the-run rows (DC 03, coherence 07). */
export function summaryText(count: GridReadiness['count'], mode: ScorecardMode): string {
  return mode === 'guided' ? count.text.guided : count.text.expert
}

/** "After battery “B”" or "After the UPS battery" for one UPS (its name as displayName reads it), "After batteries/UPS" for several. */
export function afterLabel(after: NonNullable<GridReadinessRow['after_battery']>): string {
  if (after.units.length !== 1) return 'After batteries/UPS'
  const kind = after.unit_detail?.find(u => u.unit === after.units[0])?.kind
  return kind === 'ups' ? 'After the UPS battery' : `After battery “${displayName(after.units[0])}”`
}

/** Each unit's assumed response latency, its name a link to the asset (DC 03,
 *  UX review): "'u' responds in 0 s (UPS, assumed)", or several in one line. */
function LatencyLine({ row, mode, onJump }: {
  row: GridReadinessRow; mode: ScorecardMode; onJump: (type: string, name: string) => void
}) {
  const units = row.after_battery?.unit_detail ?? []
  if (!units.length) return null
  const open = (u: GridReadinessAfterUnit) => mode === 'expert'
    ? onJump(u.target.component ?? 'StorageUnit', u.unit)
    : openFlowTargetInPlace(u.target as FlowTarget)
  const secs = (u: GridReadinessAfterUnit) => (u.latency_s == null ? 'not known' : `${u.latency_s} s`)
  // A UPS answers through its rectifier's walk-in, not a latency (GK review).
  const walk = (u: GridReadinessAfterUnit) => `walks in over ${u.walk_in_s == null ? 'an unknown time' : `${u.walk_in_s} s`}`
  const what = (u: GridReadinessAfterUnit, lead: boolean) => (u.kind === 'ups'
    ? walk(u) : `${lead ? 'responds in ' : ''}${secs(u)}`)
  const basis = (u: GridReadinessAfterUnit) => (u.kind === 'ups' ? 'UPS' : u.basis)
  const name = (u: GridReadinessAfterUnit) => (
    <button type="button" data-testid={`gr-latency-unit-${u.unit}`} onClick={() => open(u)}
      title={`Open ${u.unit}, where its control is set`}
      className="text-link underline underline-offset-2">'{u.unit}'</button>
  )
  return (
    <div data-testid={`gr-latency-${row.id}`}>
      {units.length === 1
        ? <>{name(units[0])} {what(units[0], true)} ({basis(units[0])}, assumed)</>
        : <>{units.map((u, i) => (
          <span key={u.unit}>{i > 0 && ', '}{name(u)} {what(u, false)} ({basis(u)})</span>
        ))}; all assumed</>}
    </div>
  )
}

function AfterLine({ row }: { row: GridReadinessRow }) {
  const after = row.after_battery
  if (!after) return null
  if (after.value == null) {
    return (
      <div data-testid={`gr-after-${row.id}`} className="text-muted">
        After battery/UPS: not known yet (run the study)
      </div>
    )
  }
  const { Icon, cls } = VERDICT_STYLE[after.verdict]
  const word = VERDICT_WORDS[after.verdict]
  return (
    <div data-testid={`gr-after-${row.id}`} className="flex flex-wrap items-center gap-1 text-muted">
      {afterLabel(after)}: <span className="text-text">{fmt(after.value, row.unit)}</span>
      <span>·</span>
      <span data-testid="gr-after-verdict" data-verdict={after.verdict}
        className={`inline-flex items-center gap-1 rounded-md border px-1 py-0 text-[10px] font-medium ${cls}`}>
        <Icon size={10} aria-hidden /> {word}
      </span>
    </div>
  )
}

function editableIn(row: GridReadinessRow, words: FieldWord): string | null {
  const t = row.target
  // Only a field a panel edits: a catalogue entry or a flow target.
  if (!t.field || fieldWord(t.field, t.component) === undefined) return null
  const field = words(t.field, t.component)
  return [SECTION_LABELS[t.section] ?? t.section, t.entity, field].filter(Boolean).join(' › ')
}

function ScoreRow({ row, mode, onJump, fieldWords, noAssistant }: {
  row: GridReadinessRow; mode: ScorecardMode
  onJump: (type: string, name: string) => void
  fieldWords: FieldWord; noAssistant: boolean
}) {
  const key = `row:${mode}:${row.id}`
  const open = useScorecardOpen(s => s.open[key] ?? false)
  const toggle = useScorecardOpen(s => s.toggle)
  const where = editableIn(row, fieldWords)
  const t = row.target
  const missing = row.verdict === 'unknown' && row.note
  return (
    <li data-testid={`gr-row-${row.id}`} className="flex flex-col gap-1 px-4 py-2.5 border-t border-border first:border-t-0">
      <div className="flex flex-wrap items-start gap-2">
        <VerdictChip verdict={row.verdict} />
        <div className="flex-1 min-w-[14rem] text-[12px]">
          <div className="font-semibold text-text">{row.requirement}</div>
          {missing && <div data-testid="gr-missing" className="text-muted">{row.note}</div>}
          <div className="text-muted">
            Limit:{'\u00A0'}<span className="text-text">{fmt(row.limit, row.unit)}</span>
            {row.assumed && (
              <span data-testid="gr-assumed"
                className="ml-1 rounded border border-warn/30 bg-warn/5 px-1 text-[10px] text-warn">assumed</span>
            )}
            {row.xr_assumed && (
              <button type="button" data-testid={`gr-set-xr-${row.id}`} onClick={openPocXr}
                title="Open the point-of-connection X/R field in Project info, Settings"
                className="ml-1.5 text-[11px] text-link underline underline-offset-2">Set point-of-connection X/R ›</button>
            )}
            <span className="mx-1.5">·</span>
            Project:{'\u00A0'}<span className="text-text">
              {row.sources?.length
                ? <ServiceSources sources={row.sources} rest={row.value_rest} testId={`gr-sources-${row.id}`} />
                : <>{row.project_value_is_lower_bound ? '≥\u00A0' : ''}{fmt(row.project_value, row.unit)}</>}</span>
          </div>
          <AfterLine row={row} />
        </div>
        {mode === 'expert' && t.component && t.entity && (
          <button type="button" data-testid={`gr-jump-${row.id}`} onClick={() => onJump(t.component!, t.entity!)}
            title={`Open ${t.component} "${t.entity}" in the editor`}
            className="shrink-0 flex items-center gap-1 rounded-md border border-accent/30 bg-accent/5 px-2 py-1 text-[10.5px] font-medium text-accent hover:bg-accent/10">
            Go to field ›
          </button>
        )}
        {mode === 'guided' && (
          <button type="button" data-testid={`gr-ask-${row.id}`}
            aria-label={`Ask the assistant about ${row.requirement}`}
            onClick={() => ask(`On the grid-readiness scorecard, explain "${row.requirement}": `
              + `why it reads ${VERDICT_WORDS[row.verdict].toLowerCase()}, what the limit and its source are, `
              + 'and what I could change.'
              // DC 03: the after-mitigation value too, so both numbers are explained (UX review).
              + (row.after_battery?.value != null
                ? ` ${afterLabel(row.after_battery)} it reads ${fmt(row.after_battery.value, row.unit)} `
                  + `(${VERDICT_WORDS[row.after_battery.verdict].toLowerCase()}): explain that number too.`
                : '')
              // An unknown row's next step is its missing input (a study to run, a value
              // to enter): the Ask carries it, since Guided has no jump (UX review).
              + (row.verdict === 'unknown' ? ` It is not known yet (${(row.note ?? 'an input is missing').replace(/\.$/, '')}): `
                + 'what is needed, and can you do it for me?' : ''))}
            disabled={noAssistant} title={noAssistant ? NO_ASSISTANT : ASK_TITLE}
            className="shrink-0 inline-flex items-center gap-1 px-2 py-1 border border-border rounded text-[11px] text-muted hover:border-accent hover:text-accent disabled:opacity-50 disabled:hover:border-border disabled:hover:text-muted">
            <MessageCircleQuestion size={12} /> Ask the assistant
          </button>
        )}
        <button type="button" data-testid={`gr-more-${row.id}`} aria-expanded={open}
          aria-controls={`gr-detail-${mode}-${row.id}`}
          aria-label={`${open ? 'Hide' : 'Show'} the source of ${row.requirement}`}
          onClick={() => toggle(key, false)}
          className="shrink-0 text-[11px] text-muted hover:text-accent inline-flex items-center gap-0.5">
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} {open ? 'Less' : 'Source'}
        </button>
      </div>
      {open && (
        <div id={`gr-detail-${mode}-${row.id}`} data-testid={`gr-detail-${row.id}`} className="ml-[4.5rem] flex flex-col gap-0.5 text-[11px] text-muted">
          <div><span className="text-text">Source:</span> {row.source}</div>
          {row.note && !missing && <div>{row.note}</div>}
          {row.after_battery && (
            <div data-testid={`gr-after-note-${row.id}`}>
              <span className="text-text">{afterLabel(row.after_battery)}:</span> {row.after_battery.note}
            </div>
          )}
          <LatencyLine row={row} mode={mode} onJump={onJump} />
          {mode === 'guided' && where && (
            <div data-testid={`gr-editable-${row.id}`}>Editable in Expert: {where}</div>
          )}
        </div>
      )}
    </li>
  )
}

function Group({ id, title, rows, mode, onJump, fieldWords, noAssistant, defaultOpen }: {
  id: string; title: string; rows: GridReadinessRow[]; mode: ScorecardMode
  onJump: (type: string, name: string) => void; fieldWords: FieldWord
  noAssistant: boolean; defaultOpen: boolean
}) {
  const key = `group:${mode}:${id}`
  const open = useScorecardOpen(s => s.open[key] ?? defaultOpen)
  const toggle = useScorecardOpen(s => s.toggle)
  if (!rows.length) return null
  return (
    <div data-testid={`gr-group-${id}`} className="border-t border-border first:border-t-0">
      <button type="button" aria-expanded={open} onClick={() => toggle(key, defaultOpen)}
        className="w-full flex items-center gap-1.5 px-4 py-2 bg-bg-2 text-left text-[11.5px] font-semibold text-text">
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} {title}
        <span className="font-mono font-normal text-muted">{rows.length}</span>
      </button>
      {open && (
        <ul className="flex flex-col">
          {rows.map(r => <ScoreRow key={r.id} row={r} mode={mode} onJump={onJump}
            fieldWords={fieldWords} noAssistant={noAssistant} />)}
        </ul>
      )}
    </div>
  )
}

/** Rows that do not apply to this project, each with its reason; no verdict and outside the summary counts. */
function Excluded({ rows }: { rows: NonNullable<GridReadiness['excluded']> }) {
  if (!rows.length) return null
  return (
    <div data-testid="gr-excluded" className="border-t border-border px-4 py-2 text-[11px] text-muted">
      <div className="font-semibold">Not applicable to this project</div>
      <ul className="mt-1 flex flex-col gap-0.5">
        {rows.map(r => (
          <li key={r.id} data-testid={`gr-excluded-${r.id}`}>
            <span className="text-text">{r.requirement}</span>: {r.reason}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The scorecard body. `fieldWords` names a target field (Guided's "Editable in
 *  Expert" line) by its catalogue plain name, so no item id shows. */
export function GridReadinessScorecard({ data, mode, onJump = () => {}, fieldWords = fieldWord }: {
  data: GridReadiness; mode: ScorecardMode
  onJump?: (type: string, name: string) => void
  fieldWords?: FieldWord
}) {
  const noAssistant = useChatReadiness().ready === false
  const screening = data.rows.filter(r => !r.id.startsWith('dynamic:'))
  const dynamic = data.rows.filter(r => r.id.startsWith('dynamic:'))
  const sections = [...new Set(screening.map(r => r.section))]
  const project = useUIStore(s => s.currentProject)
  // 07b: Grid compliance (TRGC) is a tab of the scorecard, there only when the grid code puts the chain in force.
  const compliance = useQuery({
    queryKey: GRID_COMPLIANCE_KEY(project ?? ''), queryFn: () => gridComplianceApi.state(project ?? ''),
    enabled: !!project, retry: false,
  })
  const hasCompliance = compliance.data?.applies === true
  const [tab, setTab] = useState<'checks' | 'compliance'>('checks')
  const shown = hasCompliance ? tab : 'checks'
  return (
    <div data-testid="grid-readiness-scorecard" className="flex flex-col">
      {hasCompliance && (
        <div role="tablist" className="flex gap-3 border-b border-border px-4">
          {(['checks', 'compliance'] as const).map(t => (
            <button key={t} type="button" role="tab" aria-selected={shown === t} data-testid={`gr-tab-${t}`}
              tabIndex={shown === t ? 0 : -1} onClick={() => setTab(t)}
              onKeyDown={e => { if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                const next = t === 'checks' ? 'compliance' : 'checks'
                setTab(next); (e.currentTarget.parentElement?.querySelector(`[data-testid="gr-tab-${next}"]`) as HTMLElement | null)?.focus()
              } }}
              className={`py-1.5 text-[12px] ${shown === t ? 'border-b-2 border-accent font-semibold text-text' : 'text-muted'}`}>
              {t === 'checks' ? CONNECTION_WORDS.checksTab : CONNECTION_WORDS.complianceTab}
            </button>
          ))}
        </div>
      )}
      {shown === 'compliance' && project && <GridComplianceSection name={project} />}
      {shown === 'checks' && <>
      <div className="flex flex-col gap-0.5 px-4 py-2.5 text-[12px]">
        <div className="text-text">
          Screening against <span data-testid="gr-profile" className="font-semibold">
            {data.profile.title ?? data.profile.id}</span>
        </div>
        {/* Guided shows the summary on its own collapsed line already. */}
        {mode === 'expert' && (
          <div data-testid="gr-summary" className="text-muted">{summaryText(data.count, mode)}</div>
        )}
        <div className="text-[11px] text-muted">Advisory: nothing here blocks Run.</div>
        {sinceRunText(data.profile.since_run) && (
          <div data-testid="gr-since-run" className="text-[11px] text-warn">{sinceRunText(data.profile.since_run)}</div>
        )}
        {data.network === 'out_of_date' && (
          <div data-testid="gr-out-of-date" role="status" className="text-[11px] text-warn">
            A run is using the project, so this reads the last saved project. It updates when the run finishes.
          </div>
        )}
        {data.profile.error && (
          <div data-testid="gr-profile-error" className="text-[11px] text-warn">{data.profile.error}</div>
        )}
      </div>
      {sections.map(s => (
        <Group key={s} id={s} title={SECTION_LABELS[s] ?? s} mode={mode} onJump={onJump}
          rows={screening.filter(r => r.section === s)} fieldWords={fieldWords}
          noAssistant={noAssistant} defaultOpen />
      ))}
      <Group id="dynamic" title="Needs a dynamic (EMT) study" rows={dynamic} mode={mode} onJump={onJump}
        fieldWords={fieldWords} noAssistant={noAssistant} defaultOpen={false} />
      <Excluded rows={data.excluded ?? []} />
      <AfterRunChecks count={data.count} />
      </>}
    </div>
  )
}
