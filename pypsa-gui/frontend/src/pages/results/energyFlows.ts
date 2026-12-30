// The energy-flow result shaped for the Results → Energy flow tab (A1): the
// three-column Sankey, the per-link breakdown for the tooltip and the CSV.
// Pure functions, so every mapping is tested without a DOM.
import { carrierColour } from '../../components/charts/chartTheme'
import type { EnergyFlowRow } from '../../api/energyFlows'

export type FlowColumn = 'source' | 'via' | 'destination'

export interface FlowNode { name: string; column: FlowColumn; color: string }
export interface FlowLink {
  source: number; target: number; value: number
  /** The (source, via, destination) rows this link carries, largest first. */
  rows: EnergyFlowRow[]
  /** The colour of this link's source. */
  color: string
}
export interface FlowSankey { nodes: FlowNode[]; links: FlowLink[] }

// One colour per carrier, the same token the other results charts use, so the
// Sankey follows light and dark. Recharts writes these into SVG `fill`/`stroke`,
// where `var(--…)` resolves; the PNG/SVG export resolves them to literals
// (shared.tsx). Every node is named, so colour is never the only cue.
const VIA_COLOR = 'var(--color-chart-3)'
/** Red is for what is lost or not served. */
const LOSS_COLOR = 'var(--color-chart-key)'
/** As the Load shape charts draw export. */
const EXPORT_COLOR = 'var(--color-carrier-ror)'
/** A process unit's node, either side: its own colour so it never reads as a load. */
export const PROCESS_COLOR = 'var(--color-chart-1)'
/** Energy that was already in a store when the period began. */
const STOCK_SOURCES = ['Stored before the period', 'Unattributed stored energy']

export function sourceColor(name: string, index: number): string {
  if (isProcessNode(name)) return PROCESS_COLOR
  if (STOCK_SOURCES.includes(name)) return carrierColour('storage')
  return carrierColour(name, index)
}

/** A destination is a load (whatever its name), "Export" or "Losses". */
export function destinationColor(name: string): string {
  if (isProcessNode(name)) return PROCESS_COLOR
  return name === 'Losses' ? LOSS_COLOR : name === 'Export' ? EXPORT_COLOR : carrierColour('load')
}

/** The colour of one series of the Supply or Demand chart under the diagram. */
export function seriesColour(side: 'supply' | 'demand', key: string, index: number): string {
  if (side === 'demand') return destinationColor(key)
  return key.endsWith(' discharge') ? carrierColour('storage') : sourceColor(key, index)
}

/** MWh with a unit prefix that keeps three significant figures. */
export function fmtMwh(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return 'not established'
  const a = Math.abs(v)
  if (a >= 1e6) return `${(v / 1e6).toLocaleString(undefined, { maximumFractionDigits: 2 })} TWh`
  if (a >= 1e3) return `${(v / 1e3).toLocaleString(undefined, { maximumFractionDigits: 2 })} GWh`
  return `${v.toLocaleString(undefined, { maximumFractionDigits: 1 })} MWh`
}

/** Source → Via → Destination as a Sankey: every row passes through its via
 *  node ("Direct" or a storage), so "Solar via Battery" and "Grid via Battery"
 *  are two links into the Battery node. Nodes are ordered by throughput. */
export function sankeyData(rows: EnergyFlowRow[], supply: string[] = []): FlowSankey {
  const live = rows.filter(r => r.mwh > 0)
  const total = (col: FlowColumn) => {
    const m = new Map<string, number>()
    for (const r of live) m.set(r[col], (m.get(r[col]) ?? 0) + r.mwh)
    return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([k]) => k)
  }
  const nodes: FlowNode[] = []
  const at = new Map<string, number>()
  const add = (column: FlowColumn, name: string, color: string) => {
    at.set(`${column}:${name}`, nodes.length)
    nodes.push({ name, column, color })
  }
  // A carrier with no colour of its own takes one by its place, so the diagram counts
  // in the Supply chart's list (which also holds a source that gave no energy).
  total('source').forEach((s, i) => {
    const place = supply.indexOf(s)
    add('source', s, sourceColor(s, place >= 0 ? place : supply.length + i))
  })
  total('via').forEach(v => add('via', v, VIA_COLOR))
  total('destination').forEach(d => add('destination', d, destinationColor(d)))

  const links = new Map<string, FlowLink>()
  const bump = (from: string, to: string, r: EnergyFlowRow) => {
    // One link per source, so each source keeps its colour through to the load.
    const key = `${from}\u0000${to}\u0000${r.source}`
    const link = links.get(key) ?? { source: at.get(from)!, target: at.get(to)!, value: 0, rows: [], color: '' }
    link.value += r.mwh
    link.rows.push(r)
    links.set(key, link)
  }
  for (const r of live) {
    bump(`source:${r.source}`, `via:${r.via}`, r)
    bump(`via:${r.via}`, `destination:${r.destination}`, r)
  }
  const out = [...links.values()]
  const colorOf = new Map(nodes.filter(n => n.column === 'source').map(n => [n.name, n.color]))
  out.forEach(l => {
    l.rows.sort((a, b) => b.mwh - a.mwh)
    l.color = colorOf.get(l.rows[0].source) ?? VIA_COLOR
  })
  return { nodes, links: out }
}

/** A process unit's node ("Process <name>"): what flows into it ends there, and
 *  what it delivers starts again from it, in the product's own unit. */
export const isProcessNode = (name: string) => name.startsWith('Process ')

/** MWh that entered the site's picture: rows that restart at a process node
 *  repeat energy already counted where it flowed in, so they are left out. */
export function flowTotal(rows: EnergyFlowRow[]): number {
  return rows.reduce((s, r) => (isProcessNode(r.source) ? s : s + r.mwh), 0)
}

export const CSV_HEADER = ['Source', 'Via', 'Destination', 'MWh']

/** The chart's rows, in the order and with the values the server's CSV has. */
export function csvRows(rows: EnergyFlowRow[]): Array<Array<string | number>> {
  return rows.map(r => [r.source, r.via, r.destination, Number(r.mwh.toFixed(6))])
}

export const periodLabel = (p: number | null | undefined) => (p == null ? 'Modelled year' : String(p))

/** A share, or null when there is no total to share (never a made-up 0 %). */
export function share(part: number, whole: number): number | null {
  return whole > 0 ? part / whole : null
}
