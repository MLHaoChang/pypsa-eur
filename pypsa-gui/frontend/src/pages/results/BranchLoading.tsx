import { useEffect, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, Legend, CartesianGrid } from 'recharts'
import { resultsEvidenceApi } from '../../api/resultsEvidence'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { downloadCSV, KPI, fmtPower, shortStamp, CHART_HEIGHT, seriesDash, carrierColour,
  ChartFrame, CHART_GRID, CHART_AXIS, timeAxis, thinRows, ThinNote, CHART_TOOLTIP, CHART_LEGEND, yAxisLabel } from './shared'
import ResultState, { type NonValueState } from '../../components/ResultState'

const number = (value: number | null | undefined, unit = '') =>
  value == null ? 'Unavailable' : `${value.toFixed(2)}${unit}`

/** Tables, chart points, exports and chat use one server calculation. */
export default function BranchLoading({ from, to, enabled, acPfFailed = false }: { from: number; to: number; enabled: boolean; acPfFailed?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const source = useUIStore(s => s.resultSource)
  const query = useQuery({
    queryKey: nk(project, 'results', 'loadflow-view', source, from, to),
    queryFn: () => resultsEvidenceApi.loadflow(source, from, to),
    enabled: enabled && !!project,
    staleTime: 0, refetchOnMount: 'always',
  })
  const data = query.data
  // Live-voice 07: the assistant's branch is marked and scrolled into view.
  const highlight = useUIStore(s => s.resultsHighlight)
  const setHighlight = useUIStore(s => s.setResultsHighlight)
  const highlightRef = useRef<HTMLTableRowElement | null>(null)
  useEffect(() => { highlightRef.current?.scrollIntoView?.({ block: 'center' }) }, [highlight, data])
  if (!enabled || query.isPending || query.isFetching) return <p role="status">Loading matching load-flow evidence…</p>
  if (query.isError) return <p role="status">Load-flow evidence unavailable. Try again after checking the project and solve.</p>
  if (data?.status !== 'ok') {
    // The page already says above why the flow failed.
    if (acPfFailed && data?.unavailable_kind === 'ac_pf_not_available') return null
    const states: Record<string, NonValueState> = { no_ac_branches: 'not_applicable',
      not_solved: 'not_run', solve_in_progress: 'running', solve_inputs_changed: 'stale', stale_results: 'stale' }
    return <div role="status"><ResultState state={states[data?.unavailable_kind ?? ''] ?? 'unavailable'} reason={data?.message ?? 'Load-flow evidence unavailable.'} /></div>
  }
  if (!data.binding || data.binding.project_name !== project) return <p role="status">Matching project evidence unavailable.</p>
  if (data.binding.scope !== 'current' || data.binding.source !== source
    || data.binding.window_from !== from || data.binding.window_to !== to
    || !/^[a-f0-9]{64}$/.test(data.binding.input_sha256 ?? '')
    || !/^[a-f0-9]{64}$/.test(data.binding.data_sha256)) return <p role="status">Matching source and window evidence unavailable.</p>
  const rows = data.rows ?? []
  const flow = rows.filter(r => r.peak_flow != null).map(r => r.peak_flow!)
  const chartRows = (data.series_index ?? []).map((stamp, i) => Object.fromEntries([
    ['snapshot', stamp], ...(data.series ?? []).map(s => [s.asset_key ?? `${s.class}: ${s.name}`, s.util_pct[i]]),
  ]))
  return <section data-testid="branch-loading" data-result-tab="loadflow"
    data-result-binding={data.binding ? JSON.stringify(data.binding) : undefined}>
    <p className="text-xs text-muted mb-2">{source === 'lopf' ? 'Active-power proxy (MW)' : 'Apparent power where reactive evidence exists (MVA); other branches use the active-power proxy'}.
      {' '}Larger terminal magnitude; configured rating, or optimized rating for extendable branches; snapshot-weighted means and hours; time-varying limits on the usable share of rating.</p>
    <p className="text-xs text-muted mb-2">Window {data.window?.from}–{data.window?.to} · {data.window?.snapshots} snapshots · {number(data.window?.weighted_hours, ' weighted h')}. {data.claims?.reason}</p>
    <div className="grid grid-cols-2 gap-2 mb-3">
      <KPI label={data.rows_truncated ? 'Peak flow (shown branches)' : 'Peak flow'} value={source === 'lopf' ? fmtPower(flow.length ? Math.max(...flow) : null) : 'See each branch basis below'} hint="Larger terminal magnitude over the shown ranked lines and transformers in this window. MW proxies and MVA apparent powers are not combined." />
      <KPI label="Ranked branches" value={String(rows.length)} hint="Missing ratings or result evidence are listed separately, never counted as zero loading." />
    </div>
    <button type="button" className="text-xs underline mb-2" onClick={() => downloadCSV('loadflow_loading.csv',
      ['project_id', 'source', 'window_from', 'window_to', 'evidence_sha256', 'asset_key', 'class', 'name', 'basis', 'rating_MVA', 'rating_basis', 'configured_MVA', 'optimized_MVA', 'peak_flow', 'weighted_mean_flow', 'peak_limit_pct', 'peak_rating_pct', 'weighted_mean_limit_pct', 'hours_at_limit', 'hours_over_limit'],
      rows.map(r => [data.binding!.project_id, source, from, to, data.binding!.data_sha256,
        r.asset_key ?? '', r.class, r.name, r.basis, r.rating.value ?? '', r.rating.basis,
        r.capacity?.configured ?? '', r.capacity?.optimized ?? '',
        r.peak_flow ?? '', r.mean_flow ?? '', r.util_pct ?? '', r.rating_pct ?? '',
        r.mean_util_pct ?? '', r.h_at_limit ?? '', r.h_over_limit ?? '']))}>Export shown loading CSV</button>
    {data.rows_truncated && <p role="status">Showing the first 500 ranked branches.</p>}
    <div className="overflow-auto max-h-80 border border-border rounded">
      <table className="w-full text-xs"><thead><tr>{['Branch', 'Basis', 'Rating MVA', 'Configured MVA', 'Optimised MVA', 'Peak flow', 'Weighted mean flow', 'Peak limit %', 'Peak rating %', 'Weighted mean limit %', 'At limit h', 'Over limit h', 'Coverage'].map(t => <th key={t} className="p-2 text-left">{t}</th>)}</tr></thead>
        <tbody>{rows.map(r => {
          const highlighted = highlight?.component === r.class && highlight.name === r.name
          return (
          <tr key={r.asset_key ?? `${r.class}:${r.name}`} data-branch-row data-branch-class={r.class} data-branch-name={r.name}
            aria-current={highlighted ? 'true' : undefined} ref={highlighted ? highlightRef : undefined}
            className={highlighted ? 'bg-accent/10 ring-1 ring-inset ring-accent' : undefined}
            onClick={highlight ? () => setHighlight(null) : undefined}>
            <td className="p-2">{r.class}: {r.name}{r.name_truncated ? ' (name truncated)' : ''}</td>
            <td>{r.basis === 'active_power_proxy' ? 'Active power (MW)' : 'Apparent power (MVA)'}</td>
            <td>{number(r.rating.value)} ({r.rating.basis})</td>
            <td>{number(r.capacity?.configured)}</td>
            <td>{r.capacity?.extendable ? <span className={r.capacity.optimized != null && r.capacity.configured != null && r.capacity.optimized > r.capacity.configured + 1e-6 ? 'text-accent font-semibold' : undefined}>
              {number(r.capacity.optimized)}{r.capacity.optimized != null && r.capacity.configured != null && r.capacity.optimized > r.capacity.configured + 1e-6 ? ' · expanded' : ''}
            </span> : 'Not optimized'}</td>
            <td>{number(r.peak_flow)}</td><td>{number(r.mean_flow)}</td>
            <td>{number(r.util_pct)}</td><td>{number(r.rating_pct)}</td><td>{number(r.mean_util_pct)}</td>
            <td>{number(r.h_at_limit)}</td><td>{number(r.h_over_limit)}</td>
            <td>{r.snapshots_with_data ?? data.window?.snapshots} snapshots{r.terminals ? ' · bus 0 only' : ''}</td>
          </tr>
          )
        })}</tbody>
      </table>
    </div>
    {(data.skipped ?? []).map(r => <p key={`${r.class}:${r.name}`} className="text-xs text-muted mt-1">{r.class}: {r.name} — unavailable: {r.reason}</p>)}
    {data.skipped_truncated && <p>Additional unavailable branches omitted from this bounded view.</p>}
    {(data.missing_evidence ?? []).map(reason => <p key={reason} className="text-xs text-muted mt-1">{reason}</p>)}
    {!!chartRows.length && <ChartFrame className="mt-4" testId="branch-loading-chart" title="Loading against effective limit · ranked branches">
      {data.series_truncated && <p className="text-[11px] text-muted mb-2">Chart bounded to ten branches and the first 800 selected snapshots. Table statistics cover the entire selected window.</p>}
      <ResponsiveContainer width="100%" height={CHART_HEIGHT.md}><LineChart data={chartRows} margin={{ top: 18, right: 40, left: 0, bottom: 0 }}>
        <CartesianGrid {...CHART_GRID} /><XAxis dataKey="snapshot" {...CHART_AXIS} tickFormatter={shortStamp} minTickGap={40} {...timeAxis(chartRows.length)} />
        <YAxis {...CHART_AXIS} domain={[0, 'auto']} label={yAxisLabel('%')} />
        {/* A wide swatch, so the key shows each line's dash as well as its colour. */}
        <Tooltip {...CHART_TOOLTIP} /><Legend {...CHART_LEGEND} iconType="plainline" iconSize={24} />
        {(data.series ?? []).map((s, i) => <Line key={s.asset_key ?? `${s.class}:${s.name}`}
          dataKey={s.asset_key ?? `${s.class}: ${s.name}`}
          name={`${s.class}: ${s.name}${s.name_truncated ? `… [${s.asset_key?.slice(0, 8)}]` : ''}`}
          stroke={carrierColour(null, i)} legendType="plainline" strokeDasharray={seriesDash(i + Math.floor(i / 4))} dot={false} connectNulls={false} />)}
      </LineChart></ResponsiveContainer></ChartFrame>}
  </section>
}
