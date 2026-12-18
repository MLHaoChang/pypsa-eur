import type { CheckedChart as Chart } from '../utils/answerAssurance'
import { useUIStore } from '../store/uiStore'
import { openPanel } from '../pages/results/openPanel'
import { readableWindow } from '../utils/readableTime'
import { approvedChatHref } from '../utils/chatLinks'
import { unitLabel } from '../utils/assetForm'
import { CardMeta } from './CardMeta'

// The Results tab that draws the same data natively, per checked profile.
const NATIVE: Record<string, { tab: string; label: string }> = {
  'generator-dispatch/1': { tab: 'dispatch', label: 'Dispatch' },
  'storage-unit-dispatch/1': { tab: 'storage', label: 'Storage cycling' },
  'bus-price/1': { tab: 'prices', label: 'Prices' },
  'branch-loading/1': { tab: 'loadflow', label: 'Load Flow' },
  'branch-loading/2': { tab: 'loadflow', label: 'Load Flow' },
}

// The Results panel on that tab, in the mode the user is in, through the shared
// opener: Guided opens in place and stays Guided, and both modes get a Back route.
// It opens on the chart's window, so the tab shows the data that was checked.
function openNative(tab: string, window: Chart['window']) {
  const ui = useUIStore.getState()
  ui.requestResultsTab(tab)
  openPanel('results', 'results')
  if (window?.start && window.end) ui.requestResultsWindow({ start: window.start, end: window.end })
}

/** A series slot in plain words; a slot not listed reads as its id with spaces. */
const SLOT_WORDS: Record<string, string> = {
  p: 'power', p0: 'power', p1: 'power at the far end', e: 'stored energy', soc: 'state of charge',
  p_set: 'load', p_max_pu: 'availability', p_min_pu: 'must-run floor', marginal_cost: 'marginal cost',
}

/** The checked chart's download and its footer (S10). Every line comes from the
 * receipt's series slots, never from the model's text. */
/** `entity`: the one asset the chart is about (the receipt's request scope), named in the not-drawn lines. */
export function CheckedChart({ chart, profile, entity, compact = false }: {
  chart: Chart; profile?: string; entity?: string; compact?: boolean
}) {
  const href = approvedChatHref(chart.download_url, ['upload'])
  const drawn = chart.series.filter(s => s.disposition === 'drawn')
  const notDrawn = chart.series.filter(s => s.disposition !== 'drawn')
  const native = profile ? NATIVE[profile] : undefined
  if (compact) {
    return chart.status === 'drawn' && href
      ? <a data-testid="checked-chart-download" className="underline" href={href}
        download={chart.filename ?? undefined}>Download chart</a>
      : null
  }
  return <div className="mt-2 text-[11px] border border-border rounded p-2" data-testid="checked-chart">
    {chart.status === 'drawn' && href
      ? <a data-testid="checked-chart-download" className="underline font-medium" href={href}
        download={chart.filename ?? undefined}>Download chart{chart.filename ? ` (${chart.filename})` : ''}</a>
      : <p className="font-medium">Chart not drawn{chart.title ? ` — ${chart.title}` : ''}</p>}
    {chart.status === 'drawn' && <div className="mt-1" data-testid="checked-chart-footer"><CardMeta entries={[
      ['assurance', 'Chart drawn from checked evidence'],
      ['series', `${drawn.length} series`],
      ['time', chart.window ? readableWindow(chart.window.start, chart.window.end) : null],
      ['units', [...new Set(drawn.map(s => s.unit).filter((u): u is string => typeof u === 'string' && u !== ''))].map(unitLabel).join(', ')],
    ]} /></div>}
    {notDrawn.length > 0 && <ul className="mt-1" aria-label="Not drawn">{notDrawn.map(s =>
      <li key={s.series}>Not drawn: {entity ? `${entity} ` : ''}{SLOT_WORDS[s.series] ?? s.series.replace(/_/g, ' ')} — {s.title}</li>)}</ul>}
    {native && <button type="button" className="mt-1 underline" data-testid="checked-chart-native"
      onClick={() => openNative(native.tab, chart.window)}>
      Open in Results › {native.label}</button>}
  </div>
}
