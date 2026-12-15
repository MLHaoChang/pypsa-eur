/** Step 2, "How the load moves" (study-chain 09): the stored smoothing run read-only. Guided shows one zoom
 *  chart of the raw and the smoothed load with the BESS power under it, and the BESS requirement rows; Expert
 *  adds every 06 and 07 setting, every window and the downloads. Both read the one run through
 *  `GET .../dc-load/smoothing`. The Generate button and the Expert edits come with the settings form (06b). */
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { campusApi, type DcLoadSmoothing, type SmoothingWindow } from '../../../api/campusElectrical'
import { AssumedChip } from '../../../components/AssumedChip'
import { CHART_HEIGHT, ChartFrame, ChartSourceProvider, directLabel, seriesDash } from '../../../components/charts/chartTheme'
import { PageSection } from '../../../components/PageKit'
import ResultState from '../../../components/ResultState'
import { openSectionInExpert } from '../../../layout/flowNavigation'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { CHART_AXIS, CHART_GRID, CHART_TOOLTIP, downloadBlob, yAxisLabel } from '../../results/shared'
import {
  DOWNLOAD_SCHEDULE, DOWNLOAD_SERIES, GUIDED_ROWS, IDLE_NOTE, LOAD_TITLE, NEXT_LABEL, NOT_RUN_REASON, RAMP_UNKNOWN_REASON,
  SIGN_NOTE, STALE_REASON, UNAVAILABLE_REASON, basisText, isAssumedSource, rowFigure, settingRows, socBandText, windowLabel,
  type CurrentSmoothing,
} from '../loadSmoothingWords'

export const LOAD_SMOOTHING_PANEL_SECTION = 'dc-load-smoothing'

export function useLoadSmoothing(project: string | null | undefined) {
  return useQuery<DcLoadSmoothing>({
    queryKey: nk(project ?? '', 'results', 'dc_load_smoothing'),
    queryFn: () => campusApi.getDcLoadSmoothing(project as string),
    enabled: !!project, retry: false,
  })
}

function useWindow(project: string, index: number, on: boolean, digest: string) {
  return useQuery<SmoothingWindow>({
    queryKey: nk(project, 'results', 'dc_load_smoothing', 'window', index, digest),
    queryFn: () => campusApi.getDcLoadSmoothingWindow(project, index),
    enabled: on, retry: false,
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
  if (q.isError) return <ResultState state="unavailable" reason={UNAVAILABLE_REASON} />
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

function Current({ project, run, expert }: { project: string; run: CurrentSmoothing; expert: boolean }) {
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
      {expert && (
        <table data-testid="load-smoothing-settings" className="w-full text-xs">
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
  if (!project) return null
  const d = q.data
  let body
  if (q.isError) body = <ResultState state="unavailable" reason={UNAVAILABLE_REASON} />
  else if (!d) body = <p className="text-xs text-muted">Reading the load profile…</p>
  else if (d.state === 'none') body = <ResultState state="not_run" reason={NOT_RUN_REASON} />
  else if (d.state === 'stale') {
    body = <ResultState state="stale" reason={d.reason === 'ramp_unknown' ? RAMP_UNKNOWN_REASON : STALE_REASON} />
  } else body = <Current project={project} run={d} expert={expert} />
  return (
    <div data-testid="load-smoothing" data-panel-section={LOAD_SMOOTHING_PANEL_SECTION}
      className={`flex flex-col gap-2 text-xs${expert ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {!expert && <p className="font-medium text-text">{LOAD_TITLE}</p>}
      {body}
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
