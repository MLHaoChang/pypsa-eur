/**
 * DC chain 46b: "Power quality at the connection". The data-centre load's harmonic, current-distortion and
 * flicker emissions judged at the point of connection against the study basis (GET .../study-chain/power-quality).
 * Guided shows the verdict and the worst limit; Expert adds the limit table with margins and sources, the
 * emission table, the flicker intervals and the missing inputs. Both read the one query, so they always agree.
 * The one write is "Record check" (46c), which records the check beside the stage records; an out-of-date load
 * profile is pointed at Load smoothing, never regenerated.
 */
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, CheckCircle2, HelpCircle } from 'lucide-react'
import {
  powerQualityApi, powerQualityKey, studyAssumptionsKey, type PowerQualityCheck, type PqDataGap, type PqLimitRow,
} from '../../../api/studyChain'
import {
  openDrawerInExpert, openFaultLevelEditor, openFlowTargetInPlace, openPocXr,
} from '../../../layout/flowNavigation'
import { refusalMessage } from '../../../api/icSensitivities'
import { errorKind } from '../../../api/profiles'
import { PageSection } from '../../../components/PageKit'
import ResultState, { StatePill } from '../../../components/ResultState'
import { useUIStore } from '../../../store/uiStore'
import {
  PQ_CHIP_KEY, PQ_GAPS_FOLD, PQ_HEADLINE, PQ_HINT, PQ_INDICATIVE_CHIP, PQ_MARGIN_KEY, PQ_NOT_OPEN, PQ_READING,
  PQ_RECORD_ACTION, PQ_RECORD_NEXT, PQ_RECORD_READ_ONLY, PQ_RECORD_WORDS, PQ_RECORDING,
  PQ_ROW_WORDS, PQ_SHOW_FEWER, PQ_TITLE, PQ_UNAVAILABLE, PQ_VERDICT_WORDS, PQ_WINDOWS_NONE, PQ_WINDOWS_STALE,
  gapLabel, gapReason, pqGapHome, pqRecordKey, marginPct, pqFigure, pqGapsSummary, pqIndicativeKey, pqMore, spectrumWords, unitWords,
  withUnit, worstLine,
} from '../powerQualityWords'
import { failedReadState } from '../../../components/ResultState'
import { BusyRead, busyRetry, isNetworkBusy } from '../../../components/BusyRead'

export function usePowerQuality(project: string | null | undefined) {
  return useQuery<PowerQualityCheck>({
    queryKey: powerQualityKey(project ?? ''),
    queryFn: () => powerQualityApi.get(project as string),
    enabled: !!project, ...busyRetry(),
  })
}

type Tone = 'pass' | 'fail' | 'open'
const TONE: Record<Tone, { Icon: typeof CheckCircle2, cls: string }> = {
  pass: { Icon: CheckCircle2, cls: 'bg-success/10 text-success border-success/25' },
  fail: { Icon: AlertCircle, cls: 'bg-danger/10 text-danger border-danger/25' },
  open: { Icon: HelpCircle, cls: 'bg-bg-2 text-muted border-border' },
}
const toneOf = (v: string): Tone => (v === 'pass' ? 'pass' : v === 'fail' ? 'fail' : 'open')

function Chip({ verdict, word, testId }: { verdict: string, word: string, testId?: string }) {
  const { Icon, cls } = TONE[toneOf(verdict)]
  return (
    <span data-testid={testId} data-verdict={verdict}
      className={`shrink-0 inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[10.5px] font-medium ${cls}`}>
      <Icon size={11} aria-hidden /> {word}
    </span>
  )
}

function IndicativeChip() {
  return (
    <span data-testid="pq-indicative"
      className="shrink-0 rounded-md border border-warn/25 bg-warn/10 px-1.5 py-0.5 text-[10.5px] font-medium text-warn">
      {PQ_INDICATIVE_CHIP}
    </span>
  )
}

function Summary({ d }: { d: PowerQualityCheck }) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Chip verdict={d.verdict} word={PQ_VERDICT_WORDS[d.verdict]} testId="pq-verdict" />
        {d.indicative && <IndicativeChip />}
        <span className="text-text">{PQ_HEADLINE[d.verdict]}</span>
      </div>
      {d.worst && <p data-testid="pq-worst" className="text-text">Worst limit: {worstLine(d.worst)}</p>}
      <p data-testid="pq-key" className="text-[10.5px] text-muted">{PQ_CHIP_KEY}. {PQ_MARGIN_KEY}</p>
      {d.indicative && <p data-testid="pq-indicative-key" className="text-[10.5px] text-muted">{pqIndicativeKey(d.demo_units)}</p>}
    </div>
  )
}

function Windows({ d }: { d: PowerQualityCheck }) {
  if (d.windows_state === 'current') return null
  return d.windows_state === 'stale'
    ? <div data-testid="pq-windows"><ResultState state="stale" reason={PQ_WINDOWS_STALE} /></div>
    : <div data-testid="pq-windows"><ResultState state="not_run" reason={PQ_WINDOWS_NONE} /></div>
}

/** A missing input's link to its one home (UX (53) 46c): the fault level and voltage on the Connection limits
 *  line, the PoC X/R in Project info, a unit's spectrum in its Load's Assets field. Guided opens the field in
 *  place; Expert opens it in the panel with the Back pill. */
function openGapHome(g: PqDataGap, expert: boolean) {
  const home = pqGapHome(g)
  if (home === 'fault_level') openFaultLevelEditor()
  else if (home === 'poc_xr') openPocXr()
  else if (home === 'fix' && g.fix) {
    if (expert) openDrawerInExpert(g.fix)
    else openFlowTargetInPlace(g.fix)
  }
}

/** The check record (46c): its state chip with the key, and "Record check". The record is a check record,
 *  never a stage, so recording moves no stage of the study chain. Disabled only while recording or for a
 *  viewer, each with its true state as text beside it (review-ux ao). */
function RecordBar({ d, project }: { d: PowerQualityCheck, project: string }) {
  const qc = useQueryClient()
  const readOnly = useUIStore(s => s.readOnly)
  const m = useMutation({
    mutationFn: (p: string) => powerQualityApi.record(p),
    onSuccess: (out, p) => {
      qc.setQueryData(powerQualityKey(p), out)
      void qc.invalidateQueries({ queryKey: studyAssumptionsKey(p) })
    },
    onError: (_e, p) => { void qc.invalidateQueries({ queryKey: powerQualityKey(p) }) },
  })
  const { reset } = m
  useEffect(() => { reset() }, [project, reset])
  const state = d.record_state
  // Out of date is a state the person can change: muted, never red (review-ux).
  const tone = state === 'current' ? 'pass' : 'open'
  return (
    <div data-testid="pq-record" data-state={state} className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <Chip verdict={tone} word={PQ_RECORD_WORDS[state]} testId="pq-record-state" />
        <button type="button" data-testid="pq-record-action" disabled={readOnly || m.isPending}
          onClick={() => m.mutate(project)}
          className="rounded-md border border-border bg-bg-2 px-2 py-0.5 text-[11px] font-medium text-text hover:bg-bg-3 disabled:opacity-50">
          {PQ_RECORD_ACTION}
        </button>
        <span data-testid="pq-record-status" className="text-muted">
          {m.isPending ? PQ_RECORDING : readOnly ? PQ_RECORD_READ_ONLY : state !== 'current' ? PQ_RECORD_NEXT[state] : ''}
        </span>
      </div>
      <p data-testid="pq-record-key" className="text-[10.5px] text-muted">{pqRecordKey(state)}</p>
    </div>
  )
}

function Gaps({ gaps, expert }: { gaps: PqDataGap[], expert: boolean }) {
  const [all, setAll] = useState(false)
  if (!gaps.length) return null
  const shown = all ? gaps : gaps.slice(0, PQ_GAPS_FOLD)
  const hidden = gaps.length - shown.length
  return (
    <div data-testid="pq-gaps" className="flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <StatePill state="unavailable" label="Not yet available" />
        <span className="text-muted">{pqGapsSummary(gaps.length)}</span>
      </div>
      <ul className="flex flex-col gap-0.5 pl-3">
        {shown.map(g => (
          <li key={g.key} data-testid="pq-gap" className="text-muted">
            {pqGapHome(g)
              ? (
                <button type="button" data-testid="pq-gap-link" onClick={() => openGapHome(g, expert)}
                  className="text-left text-link underline">
                  Missing: {gapLabel(g)} ›
                </button>
              )
              : <>Missing: <span className="text-text">{gapLabel(g)}</span>.</>}
            {expert && gapReason(g) ? ` ${gapReason(g)}` : ''}
          </li>
        ))}
      </ul>
      {hidden > 0 && (
        <button type="button" data-testid="pq-gaps-more" onClick={() => setAll(true)}
          className="self-start text-[11px] text-link underline">{pqMore(hidden)}</button>
      )}
      {all && gaps.length > PQ_GAPS_FOLD && (
        <button type="button" onClick={() => setAll(false)}
          className="self-start text-[11px] text-link underline">{PQ_SHOW_FEWER}</button>
      )}
    </div>
  )
}

const TH = 'px-1.5 py-1 text-left font-medium text-muted'
const THN = 'px-1.5 py-1 text-right font-medium text-muted'
const TD = 'px-1.5 py-1 text-left align-top'
const TDN = 'px-1.5 py-1 text-right align-top font-mono tabular-nums'

/** A header's unit, computed from the rows shown: "(%)" when they share one, else none (units sit in the cells). */
const headUnit = (units: string[]) => (new Set(units).size === 1 ? ` (${unitWords(units[0])})` : '')

function LimitTable({ rows }: { rows: PqLimitRow[] }) {
  const one = new Set(rows.map(r => r.unit)).size === 1
  const cell = (v: number | null, unit: string) => (one ? pqFigure(v) : withUnit(v, unit))
  return (
    <table data-testid="pq-limits" className="w-full border-collapse text-[11px]">
      <caption className="pb-1 text-left font-medium text-text">Limits at the connection point</caption>
      <thead><tr className="border-b border-border">
        <th className={TH}>Limit</th>
        <th className={THN}>Value{headUnit(rows.map(r => r.unit))}</th>
        <th className={THN}>Limit{headUnit(rows.map(r => r.unit))}</th>
        <th className={THN}>Margin (%)</th><th className={TH}>Status</th><th className={TH}>Source</th>
      </tr></thead>
      <tbody>
        {rows.map(r => (
          <tr key={r.id} data-testid={`pq-row-${r.id}`} className="border-b border-border/60">
            <td className={TD}>{r.label}</td>
            <td className={TDN}>{cell(r.value, r.unit)}</td>
            <td className={TDN}>{cell(r.limit, r.unit)}</td>
            <td className={TDN}>{marginPct(r).replace(' %', '')}</td>
            <td className={TD}><Chip verdict={r.verdict} word={PQ_ROW_WORDS[r.verdict]} /></td>
            <td className={`${TD} text-muted`}>{[r.source, r.note].filter(Boolean).join(' · ')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function EmissionTable({ d }: { d: PowerQualityCheck }) {
  return (
    <table data-testid="pq-emissions" className="w-full border-collapse text-[11px]">
      <caption className="pb-1 text-left font-medium text-text">Emission set of the data-centre load</caption>
      <thead><tr className="border-b border-border">
        <th className={TH}>Stage</th><th className={THN}>Rated (MVA)</th><th className={TH}>Spectrum</th>
        <th className={THN}>Current THD (%)</th><th className={TH}>Source</th>
      </tr></thead>
      <tbody>
        {d.emissions.map(e => (
          <tr key={e.unit} className="border-b border-border/60">
            <td className={TD}>{e.label}</td>
            <td className={TDN}>{pqFigure(e.rated_mva)}</td>
            <td className={TD}>
              {spectrumWords(e)}
              {String(e.spectrum_source ?? '').startsWith('demo') && <> <IndicativeChip /></>}
            </td>
            <td className={TDN}>{pqFigure(e.thd_pct)}</td>
            <td className={`${TD} text-muted`}>{[e.source, e.spectrum_source].filter(Boolean).join(' · ')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function FlickerTable({ d }: { d: PowerQualityCheck }) {
  const units = d.flicker?.units ?? []
  if (!units.length) return null
  return (
    <table data-testid="pq-flicker" className="w-full border-collapse text-[11px]">
      <caption className="pb-1 text-left font-medium text-text">Flicker per 10-minute interval</caption>
      <thead><tr className="border-b border-border">
        <th className={TH}>Window</th><th className={THN}>Interval</th><th className={THN}>Largest step (MW)</th>
        <th className={THN}>Changes per min</th><th className={THN}>Voltage change (%)</th><th className={THN}>Pst</th>
      </tr></thead>
      <tbody>
        {units.map(u => (
          <tr key={u.unit} className="border-b border-border/60">
            <td className={TD}>{u.window}</td><td className={TDN}>{u.interval}</td>
            <td className={TDN}>{pqFigure(u.step_mw)}</td><td className={TDN}>{pqFigure(u.changes_per_min)}</td>
            <td className={TDN}>{pqFigure(u.d_pct)}</td><td className={TDN}>{pqFigure(u.pst)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const hidden = (q: ReturnType<typeof usePowerQuality>) => q.isError && errorKind(q.error) === 'pq_not_dc'

/** The card. Guided: verdict, worst limit, missing inputs. Expert: the same, then the tables. A project without
 *  a data-centre load has no emission set, so the card is not shown. */
export function PowerQualityBlock({ expert = false }: { expert?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const q = usePowerQuality(project)
  if (!project || hidden(q)) return null
  let body
  if (q.isError && errorKind(q.error) === 'project_not_open') {
    body = (
      <div data-state="not_open" className="flex flex-col gap-1.5 rounded-[8px] border border-border bg-bg-2 px-3 py-2.5">
        <StatePill state="unavailable" label="Not yet available" />
        <p className="text-[12px] leading-snug text-muted">{PQ_NOT_OPEN}</p>
      </div>
    )
  } else if (q.isError && errorKind(q.error) === 'pq_dc_not_known') {
    body = (
      <div data-state="not_known" className="flex flex-col gap-1.5 rounded-[8px] border border-border bg-bg-2 px-3 py-2.5">
        <StatePill state="unavailable" label="Not checked" />
        <p className="text-[12px] leading-snug text-muted">{refusalMessage(q.error)}</p>
      </div>
    )
  } else if (q.isError && !isNetworkBusy(q.error)) body = <ResultState state={failedReadState(q.error)} reason={PQ_UNAVAILABLE} />
  else if (!q.data) body = <p className="text-xs text-muted">{PQ_READING}</p>
  else {
    body = (
      <>
        <Summary d={q.data} />
        <RecordBar d={q.data} project={project} />
        <Windows d={q.data} />
        {expert && <LimitTable rows={q.data.rows} />}
        {expert && <EmissionTable d={q.data} />}
        {expert && <FlickerTable d={q.data} />}
        <Gaps gaps={q.data.data_gaps} expert={expert} />
      </>
    )
  }
  return (
    <div data-testid="power-quality"
      className={`flex flex-col gap-2 text-xs${expert ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {!expert && <p className="font-medium text-text">{PQ_TITLE}</p>}
      <BusyRead card={PQ_TITLE} q={q}>{body}</BusyRead>
    </div>
  )
}

/** Expert's home: its own section after Load smoothing (Campus electrical › Inputs). */
export function PowerQualitySection() {
  const project = useUIStore(s => s.currentProject)
  const q = usePowerQuality(project)
  if (!project || hidden(q)) return null
  return (
    <PageSection title={PQ_TITLE} hint={PQ_HINT}>
      <PowerQualityBlock expert />
    </PageSection>
  )
}
