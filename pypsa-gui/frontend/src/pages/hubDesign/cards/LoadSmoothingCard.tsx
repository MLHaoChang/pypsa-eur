/** Step 2, "How the load moves" (study-chain 09): the stored smoothing run read-only. Guided shows one zoom
 *  chart of the raw and the smoothed load with the BESS power under it, and the BESS requirement rows; Expert
 *  adds every 06 and 07 setting, every window and the downloads. Both read the one run through
 *  `GET .../dc-load/smoothing`. Generate (06b) runs the profile from the stored settings: a primary button while
 *  none is run or the run is out of date, a quiet one beside Expert's downloads. Expert also shows the spec's
 *  workload mix read only, and the load profile settings form (06b PR2b, `LoadSettingsForm`). */
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { campusApi, type DcLoadSmoothing, type SmoothingWindow } from '../../../api/campusElectrical'
import { AssumedChip } from '../../../components/AssumedChip'
import { CHART_HEIGHT, ChartFrame, ChartSourceProvider, directLabel, seriesDash } from '../../../components/charts/chartTheme'
import { LoadSettingsForm } from './LoadSettingsForm'
import { powerQualityKey, studyStagesKey } from '../../../api/studyChain'
import { PageSection } from '../../../components/PageKit'
import ResultState from '../../../components/ResultState'
import { errorKind } from '../../../api/profiles'
import { blockerMessage } from '../../../utils/blockerMessage'
import { displayName } from '../../../utils/displayName'
import { openSectionInExpert, showGridReadinessFrom, withReturnFrom } from '../../../layout/flowNavigation'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { CHART_AXIS, CHART_GRID, CHART_TOOLTIP, downloadBlob, yAxisLabel } from '../../results/shared'
import {
  DOWNLOAD_SCHEDULE, DOWNLOAD_SERIES, GENERATE_AGAIN_LABEL, GENERATE_LABEL, GENERATING_LABEL, GENERATING_STATUS, GUIDED_ROWS,
  IDLE_NOTE, LOAD_TITLE, REMEDY_EXPERT, REMEDY_GUIDED, RUN_SETTINGS_TITLE, SETTINGS_LINK, SETTINGS_REMEDY_KINDS, NEXT_LABEL, NOT_RUN_REASON, RAMP_LINK, RAMP_UNREADABLE_KIND, RAMP_UNKNOWN_REASON, RUN_AGAIN_LABEL, RUN_REFUSAL_OTHER,
  RUN_REFUSALS, RUN_WAIT_KINDS, SIGN_NOTE, STALE_REASON, UNAVAILABLE_REASON, WORKLOAD_TITLE, basisText, isAssumedSource,
  rowFigure, settingRows, socBandText, torsionalBandText, torsionalLine, TORSIONAL_ASSUMED_WORDS, TORSIONAL_HINT,
  TORSIONAL_STATE_WORDS, TORSIONAL_TITLE, windowLabel, workloadRows, type CurrentSmoothing,
} from '../loadSmoothingWords'
import { failedReadState } from '../../../components/ResultState'
import { BusyRead, busyRetry, isNetworkBusy } from '../../../components/BusyRead'

export const LOAD_SMOOTHING_PANEL_SECTION = 'dc-load-smoothing'

export function useLoadSmoothing(project: string | null | undefined) {
  return useQuery<DcLoadSmoothing>({
    queryKey: nk(project ?? '', 'results', 'dc_load_smoothing'),
    queryFn: () => campusApi.getDcLoadSmoothing(project as string),
    enabled: !!project, ...busyRetry(),
  })
}

/** Generate (06b): POST .../dc-load/hires-run. The answer's view replaces the state; a null view (not readable
 *  just now) reads the state again. A refusal is one fixed sentence; a refusal that holds a while (a run or a
 *  study under way) keeps the button disabled, then clears and reads the state again (rules 45, 106). */
const WAIT_MS = 5000

export function useGenerate(project: string) {
  const qc = useQueryClient()
  const key = nk(project, 'results', 'dc_load_smoothing')
  const [waiting, setWaiting] = useState(false)
  // The run's own project names the cache it lands in: a switch while it runs never writes it into another's.
  const m = useMutation({
    mutationFn: (p: string) => campusApi.runDcHires(p),
    onSuccess: (out, p) => {
      const own = nk(p, 'results', 'dc_load_smoothing')
      if (out.view) qc.setQueryData(own, out.view)
      else qc.invalidateQueries({ queryKey: own })
      // New 06 windows: the power-quality check's flicker reads them (DC 46b).
      qc.invalidateQueries({ queryKey: powerQualityKey(p) })
    },
    // The run marks the study chain's load step, also when it could not be made.
    onSettled: (_out, _err, p) => {
      qc.invalidateQueries({ queryKey: studyStagesKey(p) })
      qc.invalidateQueries({ queryKey: nk(p, 'flow') })
    },
    onError: err => { if (RUN_WAIT_KINDS.has(errorKind(err) ?? '')) setWaiting(true) },
  })
  const { reset } = m
  useEffect(() => { reset(); setWaiting(false) }, [project, reset])
  useEffect(() => {
    if (!waiting) return
    const t = setTimeout(() => { setWaiting(false); reset(); qc.invalidateQueries({ queryKey: key }) }, WAIT_MS)
    return () => clearTimeout(t)
  }, [waiting]) // eslint-disable-line react-hooks/exhaustive-deps
  const kind = m.isError ? errorKind(m.error) : null
  // DC 40c R3: an unreadable ramp limit says why in the server's own plain words (built for this, not engine text).
  const ramp = kind === RAMP_UNREADABLE_KIND ? blockerMessage(m.error) : null
  const refusal = m.isError ? ramp || (kind && RUN_REFUSALS[kind]) || RUN_REFUSAL_OTHER : null
  return { run: () => m.mutate(project), busy: m.isPending, blocked: m.isPending || waiting, refusal, remedy: !!kind && SETTINGS_REMEDY_KINDS.has(kind), rampLink: !!ramp }
}

type Gen = ReturnType<typeof useGenerate>

/** The button and its always-mounted status line (rule au): "Generating…" while it runs, else the refusal. */
function GenerateControl({ gen, label, quiet = false, expert = false }: { gen: Gen; label: string; quiet?: boolean; expert?: boolean }) {
  const cls = quiet
    ? 'rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent disabled:opacity-50'
    : 'self-start rounded bg-accent px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-50'
  return (
    <div className="flex flex-col gap-1">
      <button type="button" data-testid="load-smoothing-generate" onClick={gen.run} disabled={gen.blocked}
        aria-busy={gen.busy} className={cls}>
        {gen.busy ? GENERATING_LABEL : label}
      </button>
      <span role="status" data-testid="load-smoothing-generate-status"
        className={`text-[11px] ${!gen.busy && gen.refusal ? 'text-danger' : 'text-muted'}`}>
        {gen.busy ? GENERATING_STATUS : gen.refusal ? gen.refusal + (gen.remedy ? (expert ? REMEDY_EXPERT : REMEDY_GUIDED) : '') : ''}
        {!gen.busy && gen.rampLink && (
          <>{' '}<button type="button" data-testid="load-smoothing-ramp-link" onClick={openConnection}
            className="text-link underline">{RAMP_LINK}</button></>
        )}
        {!gen.busy && gen.remedy && !expert && (
          <>{' '}<button type="button" data-testid="load-smoothing-settings-link" onClick={openSettings}
            className="text-link underline">{SETTINGS_LINK}</button></>
        )}
      </span>
    </div>
  )
}

/** The connection ramp's fix link: the Grid readiness scorecard, where the ramp row is, by
 *  request-then-scroll (Guided: the Site card in Connection; Expert: Issues); Back names this card. */
function openConnection() {
  showGridReadinessFrom(LOAD_TITLE)
}

/** The settings remedy's link (Guided): Expert's load card, where the form is; Back names this card. */
function openSettings() {
  withReturnFrom(() => openSectionInExpert('loads'), LOAD_TITLE)
}

/** The spec's workload, read only (Expert): GET .../dc-load/hires-settings `workload`; hidden while none. */
function WorkloadMix({ project }: { project: string }) {
  const q = useQuery({
    queryKey: nk(project, 'results', 'dc_hires_settings'),
    queryFn: () => campusApi.getDcHiresSettings(project),
    retry: false,
  })
  const rows = workloadRows(q.data?.workload ?? null)
  if (!rows.length) return null
  return (
    <div data-testid="load-smoothing-workload" className="flex flex-col gap-0.5 border-b border-border pb-2">
      <p className="font-medium text-text">{WORKLOAD_TITLE}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11px]">
        {rows.map(r => (
          <div key={r.label} className="contents">
            <dt className="text-muted">{r.label}</dt>
            <dd className="text-text">{r.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

function useWindow(project: string, index: number, on: boolean, digest: string) {
  return useQuery<SmoothingWindow>({
    queryKey: nk(project, 'results', 'dc_load_smoothing', 'window', index, digest),
    queryFn: () => campusApi.getDcLoadSmoothingWindow(project, index),
    enabled: on, ...busyRetry(),
  })
}

function Panel({ data, keys, unit, testId }: {
  data: Record<string, number>[]
  keys: { key: string; name: string; colour: string; i: number }[]
  unit: string; testId: string
}) {
  const peak = (k: string) => data.reduce((best, r, i) => (Math.abs(r[k]) > Math.abs(data[best][k]) ? i : best), 0)
  return (
    <ChartFrame testId={testId} title={keys.map((k, i) => (i ? k.name.toLowerCase() : k.name)).join(' and ')} hint={`${unit}, over the window`}>
      <ResponsiveContainer width="100%" height={CHART_HEIGHT.sm}>
        <LineChart data={data} syncId="load-smoothing" margin={{ top: 18, right: 16, left: 0, bottom: 0 }}>
          <CartesianGrid {...CHART_GRID} />
          <XAxis dataKey="t" type="number" domain={['dataMin', 'dataMax']} {...CHART_AXIS} height={30}
            tickFormatter={(v: number) => `${Math.round(v * 10) / 10}`}
            label={{ value: 'Time in the window (s)', position: 'insideBottom', offset: 0, fontSize: 10.5, fill: 'var(--color-axis)' }} />
          <YAxis {...CHART_AXIS} domain={['auto', 'auto']} label={yAxisLabel(unit)} />
          <Tooltip {...CHART_TOOLTIP} />
          {keys.map(k => (
            <Line key={k.key} type="linear" dataKey={k.key} name={k.name} stroke={k.colour} dot={false}
              strokeDasharray={seriesDash(k.i)} isAnimationActive={false}
              label={directLabel(k.name, keys.length > 1 ? Math.floor(data.length * (0.15 + 0.5 * k.i)) : peak(k.key), 'line') as never} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </ChartFrame>
  )
}

function WindowCharts({ project, run, index }: { project: string; run: CurrentSmoothing; index: number }) {
  const q = useWindow(project, index, true, run.digest)
  if (q.isError) return <ResultState state={failedReadState(q.error)} reason={UNAVAILABLE_REASON} />
  if (!q.data) return <p className="text-xs text-muted">Reading the window…</p>
  const s = q.data.series
  const data = s.time_s.map((t, i) => ({ t, load: s.load_mw[i], poc: s.poc_mw[i], bess: s.bess_mw[i] }))
  return (
    <ChartSourceProvider value={{ line: null, stale: false }}>
      <div data-testid="load-smoothing-charts" className="flex flex-col gap-2">
        <Panel data={data} unit="MW" testId="load-smoothing-load"
          keys={[{ key: 'load', name: 'Raw load', colour: 'var(--color-series-2)', i: 1 },
            { key: 'poc', name: 'Smoothed load', colour: 'var(--color-series-1)', i: 0 }]} />
        <Panel data={data} unit="MW" testId="load-smoothing-bess"
          keys={[{ key: 'bess', name: 'BESS power', colour: 'var(--color-series-3)', i: 0 }]} />
        <p data-testid="load-smoothing-sign" className="text-[11px] text-muted">{SIGN_NOTE}</p>
      </div>
    </ChartSourceProvider>
  )
}

function Requirements({ run, expert }: { run: CurrentSmoothing; expert: boolean }) {
  const rows = expert ? run.requirements : run.requirements.filter(r => (GUIDED_ROWS as readonly string[]).includes(r.id))
  return (
    <table data-testid="load-smoothing-requirements" className="w-full text-xs">
      <thead>
        <tr className="text-left text-muted"><th className="py-1 font-normal">What the battery has to do</th>
          <th className="py-1 text-right font-normal">Figure</th><th className="py-1 pl-3 font-normal">Basis</th></tr>
      </thead>
      <tbody>
        <tr data-testid="load-smoothing-row-soc_band" className="border-t border-border">
          <td className="py-1">State-of-charge band</td>
          <td className="py-1 text-right font-mono tabular-nums">{socBandText(run.soc_band)}</td>
          <td className="py-1 pl-3 text-muted">
            {isAssumedSource(run.soc_source) ? <AssumedChip bare /> : null} the usable share of the battery's nameplate</td>
        </tr>
        {rows.map(r => {
          const f = rowFigure(r)
          return (
            <tr key={r.id} data-testid={`load-smoothing-row-${r.id}`} className="border-t border-border">
              <td className="py-1">{r.quantity}</td>
              <td className="py-1 text-right font-mono tabular-nums">{f.value} {f.unit}</td>
              <td className="py-1 pl-3 text-muted">
                {isAssumedSource(r.source) ? <AssumedChip bare /> : null} {basisText(r)}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

/** Guided's one line and Expert's band table, both from the run's `torsional` rows (none: nothing). */
export function Torsional({ run, expert }: { run: CurrentSmoothing; expert: boolean }) {
  const rows = run.torsional
  const line = torsionalLine(rows)
  if (!rows || !line) return null
  if (!expert) return <p data-testid="load-smoothing-torsional-line" className="text-[11px] text-muted">{line}</p>
  return (
    <table data-testid="load-smoothing-torsional" aria-label={TORSIONAL_TITLE} className="w-full text-xs">
      <caption className="pb-1 text-left"><span className="font-medium text-text">{TORSIONAL_TITLE}</span>
        <span className="block text-[11px] text-muted">{TORSIONAL_HINT}</span></caption>
      <thead>
        <tr className="text-left text-muted">
          <th className="py-1 font-normal">Machine</th><th className="py-1 pl-3 font-normal">Band (Hz)</th>
          <th className="py-1 text-right font-normal">Limit (MW)</th><th className="py-1 text-right font-normal">Before (MW)</th>
          <th className="py-1 text-right font-normal">After (MW)</th><th className="py-1 pl-3 font-normal">State</th>
          <th className="py-1 pl-3 font-normal">Reason</th><th className="py-1 pl-3 font-normal">Assumed</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} data-testid={`load-smoothing-torsional-row-${i}`} className="border-t border-border align-top">
            <td className="whitespace-nowrap py-1">{r.machine ? displayName(r.machine) : '—'}</td>
            <td className="whitespace-nowrap py-1 pl-3 font-mono tabular-nums">{torsionalBandText(r)}</td>
            <td className="py-1 text-right font-mono tabular-nums">{r.limit_mw == null ? '—' : r.limit_mw.toPrecision(3)}</td>
            <td className="py-1 text-right font-mono tabular-nums">{r.before_mw == null ? '—' : r.before_mw.toPrecision(3)}</td>
            <td className="py-1 text-right font-mono tabular-nums">{r.after_mw == null ? '—' : r.after_mw.toPrecision(3)}</td>
            <td className="py-1 pl-3">{TORSIONAL_STATE_WORDS[r.state] ?? r.state}</td>
            <td className="py-1 pl-3 text-muted">{r.reason}</td>
            <td className="py-1 pl-3 text-muted">
              {(r.assumed ?? []).length > 0 && <AssumedChip bare />}{' '}
              {(r.assumed ?? []).map(a => TORSIONAL_ASSUMED_WORDS[a] ?? a).join(', ')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Current({ project, run, expert, gen }: { project: string; run: CurrentSmoothing; expert: boolean; gen: Gen }) {
  const [picked, setPicked] = useState(0)
  const index = Math.min(picked, run.windows.length - 1)
  const shown = expert ? run.windows : run.windows.slice(0, 3)
  const goNext = () => (expert ? openSectionInExpert('profiles') : useUIStore.getState().setActiveSection('profiles'))
  const save = (kind: 'schedule') => campusApi.dcLoadSmoothingCsv(project).then(b => downloadBlob(`bess-${kind}.csv`, b))
  return (
    <div className="flex flex-col gap-3">
      <div data-testid="load-smoothing-windows" role="group" aria-label="Window" className="flex flex-wrap gap-1.5">
        {shown.map(w => (
          <button key={w.index} type="button" aria-pressed={w.index === index} onClick={() => setPicked(w.index)}
            className={`rounded border px-2 py-0.5 text-[11px] ${w.index === index
              ? 'border-accent text-accent' : 'border-border text-muted hover:border-accent hover:text-accent'}`}>
            {windowLabel(w)}
          </button>
        ))}
      </div>
      <WindowCharts project={project} run={run} index={index} />
      <Requirements run={run} expert={expert} />
      <Torsional run={run} expert={expert} />
      {expert && (
        <table data-testid="load-smoothing-settings" aria-label={RUN_SETTINGS_TITLE} className="w-full text-xs">
          <caption className="pb-1 text-left font-medium text-text">{RUN_SETTINGS_TITLE}</caption>
          <thead><tr className="text-left text-muted"><th className="py-1 font-normal">Setting</th>
            <th className="py-1 text-right font-normal">Value</th></tr></thead>
          <tbody>
            {settingRows(run).map(r => (
              <tr key={r.key} className="border-t border-border">
                <td className="py-1">{r.label}</td>
                <td className="py-1 text-right font-mono tabular-nums">{r.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p data-testid="load-smoothing-idle" className="text-[11px] text-muted">{IDLE_NOTE}</p>
      <div className="flex flex-wrap items-center gap-3">
        {expert && (
          <button type="button" data-testid="load-smoothing-download-schedule" onClick={() => save('schedule')}
            className="rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent">
            {DOWNLOAD_SCHEDULE}
          </button>
        )}
        {expert && <WindowDownload project={project} index={index} />}
        {expert && <GenerateControl gen={gen} label={GENERATE_AGAIN_LABEL} quiet expert />}
        <button type="button" data-testid="load-smoothing-next" onClick={goNext}
          className="ml-auto text-[11px] text-link underline">{NEXT_LABEL}</button>
      </div>
    </div>
  )
}

/** The window's full-resolution series is the stored 06/07 file; the card offers the thinned series it draws. */
function WindowDownload({ project, index }: { project: string; index: number }) {
  const save = () => campusApi.getDcLoadSmoothingWindow(project, index).then(w => {
    const s = w.series
    const lines = ['time_s,load_mw,poc_mw,bess_mw', ...s.time_s.map((t, i) => `${t},${s.load_mw[i]},${s.poc_mw[i]},${s.bess_mw[i]}`)]
    downloadBlob('load-series.csv', new Blob([`${lines.join('\n')}\n`], { type: 'text/csv' }))
  })
  return (
    <button type="button" data-testid="load-smoothing-download-series" onClick={save}
      className="rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent">
      {DOWNLOAD_SERIES}
    </button>
  )
}

export function LoadSmoothingBlock({ expert = false }: { expert?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const q = useLoadSmoothing(project)
  const gen = useGenerate(project ?? '')
  if (!project) return null
  const d = q.data
  let body
  if (q.isError && !isNetworkBusy(q.error)) body = <ResultState state={failedReadState(q.error)} reason={UNAVAILABLE_REASON} />
  else if (!d) body = <p className="text-xs text-muted">Reading the load profile…</p>
  else if (d.state === 'none') {
    body = (
      <ResultState state="not_run" reason={NOT_RUN_REASON}>
        <GenerateControl gen={gen} label={GENERATE_LABEL} expert={expert} />
      </ResultState>
    )
  } else if (d.state === 'stale' && d.reason === 'ramp_unknown') {
    body = (
      <ResultState state="stale" reason={d.ramp_problem ?? RAMP_UNKNOWN_REASON}>
        <button type="button" data-testid="load-smoothing-ramp-link" onClick={openConnection}
          className="self-start text-[11px] text-link underline">{RAMP_LINK}</button>
      </ResultState>
    )
  } else if (d.state === 'stale') {
    body = (
      <ResultState state="stale" reason={STALE_REASON}>
        <GenerateControl gen={gen} label={RUN_AGAIN_LABEL} expert={expert} />
      </ResultState>
    )
  } else body = <Current project={project} run={d} expert={expert} gen={gen} />
  return (
    <div data-testid="load-smoothing" data-panel-section={LOAD_SMOOTHING_PANEL_SECTION}
      className={`flex flex-col gap-2 text-xs${expert ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {!expert && <p className="font-medium text-text">{LOAD_TITLE}</p>}
      {expert && <WorkloadMix project={project} />}
      {expert && <LoadSettingsForm key={project} project={project} />}
      <BusyRead card={LOAD_TITLE} q={q}>{body}</BusyRead>
    </div>
  )
}

/** Expert's home for the run: its own section next to the cooling plant (Campus electrical › Inputs). */
export function LoadSmoothingSection() {
  const project = useUIStore(s => s.currentProject)
  if (!project) return null
  return (
    <PageSection title={LOAD_TITLE} hint="The synthetic load, the smoothed load and the battery that does it">
      <LoadSmoothingBlock expert />
    </PageSection>
  )
}
