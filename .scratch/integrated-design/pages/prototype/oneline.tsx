// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// PROTOTYPE of the one campus diagram: the switches editor shows the normal state with it, the result page
// an outage state. It draws what it is given: which bus has no supply and which branch is overloaded comes
// from the engine, never from here. A state is told by line style and a word, never by colour alone.
import { useId, type ReactNode } from 'react'
import { GLYPHS, type GlyphId } from '@app/canvas/glyphs'

export type Status = 'in_service' | 'out' | 'no_supply' | 'overloaded' | 'not_served' | 'interrupted'
export interface OneLineCampus {
  buses: { id: string; name: string; kv: number }[]
  /** Anything that feeds a bus, the grid connection included. */
  sources: { id: string; name: string; bus: string; glyph: GlyphId | 'grid'; rating?: string }[]
  loads: { id: string; name: string; bus: string; glyph?: GlyphId; rating?: string; ups?: boolean }[]
  /** From the bus nearer the grid (or the main source) to the one it feeds. */
  branches: { id: string; name: string; kind: 'transformer' | 'cable'; from: string; to: string; rating?: string }[]
  switches: { id: string; name: string; a: string; b: string; normal: 'open' | 'closed'; control: 'remote' | 'manual' }[]
}
export interface OneLineState {
  /** Elements that are not simply in service. `word` is shown beside the element. */
  elements: Record<string, { status: Status; word?: string }>
  /** Switches that stand differently from their normal position. */
  positions?: Record<string, 'open' | 'closed'>
}
export const NORMAL: OneLineState = { elements: {} }
const WORD: Record<Status, string> = { in_service: '', out: 'out', no_supply: 'no supply', overloaded: 'overloaded', not_served: 'not served', interrupted: 'interrupted' }

const SLOT = 104, ROW = 196, TOP = 104, GAP = 74
type Placed = { x: number; y: number; w: number; feed: number; items: { kind: 'source' | 'load'; id: string; x: number }[]; kids: { branch: string; bus: string }[] }

/** Boards become rows by how many branches lie between them and the top one. Boards joined by a switch sit side by side. */
function layout(c: OneLineCampus) {
  const at: Record<string, Placed> = {}
  const tied = (a: string, b: string) => c.switches.some(s => (s.a === a && s.b === b) || (s.a === b && s.b === a))
  const place = (id: string, x0: number, y: number): number => {
    const sources = c.sources.filter(s => s.bus === id), loads = c.loads.filter(l => l.bus === id), kids = c.branches.filter(b => b.from === id)
    const fed = c.branches.some(b => b.to === id)
    let x = x0
    const items: Placed['items'] = []
    loads.forEach((l, i) => { if (i < Math.ceil(loads.length / 2) || !kids.length) { items.push({ kind: 'load', id: l.id, x: x + SLOT / 2 }); x += SLOT } })
    kids.forEach((k, i) => { x += place(k.to, x, y + ROW); if (kids[i + 1]) x += tied(k.to, kids[i + 1].to) ? GAP : 16 })
    if (kids.length) loads.slice(Math.ceil(loads.length / 2)).forEach(l => { items.push({ kind: 'load', id: l.id, x: x + SLOT / 2 }); x += SLOT })
    const tops = sources.length + (fed ? 1 : 0), w = Math.max(x - x0, tops * SLOT, SLOT)
    const spare = w - (x - x0)
    if (spare > 0) { items.forEach(i => { i.x += spare / 2 }); const move = (b: string) => { at[b].x += spare / 2; at[b].feed += spare / 2; at[b].items.forEach(i => { i.x += spare / 2 }); at[b].kids.forEach(k => move(k.bus)) }; kids.forEach(k => move(k.to)) }
    const mid = Math.floor(tops / 2), step = w / Math.max(tops, 1)
    const xs = Array.from({ length: tops }, (_, i) => x0 + step * (i + 0.5))
    const feed = fed ? xs[mid] : x0 + w / 2
    sources.forEach((s, i) => items.push({ kind: 'source', id: s.id, x: xs[fed && i >= mid ? i + 1 : i] }))
    at[id] = { x: x0, y, w, feed, items, kids: kids.map(k => ({ branch: k.id, bus: k.to })) }
    return w
  }
  let x = 8, last = ''
  for (const b of c.buses.filter(q => !c.branches.some(k => k.to === q.id))) { if (last) x += tied(last, b.id) ? GAP : 16; x += place(b.id, x, TOP); last = b.id }
  const y = Math.max(...Object.values(at).map(p => p.y))
  return { at, width: x + 8, height: y + 118 }
}

const LINE: Record<Status, { stroke: string; dash?: string; width: number }> = {
  in_service: { stroke: 'var(--color-text)', width: 1.5 },
  interrupted: { stroke: 'var(--color-text)', width: 1.5 },
  overloaded: { stroke: 'var(--color-danger)', width: 4 },
  out: { stroke: 'var(--color-muted)', dash: '5 4', width: 1.5 },
  no_supply: { stroke: 'var(--color-muted)', dash: '1.5 4', width: 2 },
  not_served: { stroke: 'var(--color-muted)', dash: '1.5 4', width: 2 },
}
const TONE: Record<Status, string> = { in_service: 'var(--color-muted)', interrupted: 'var(--color-warn)', overloaded: 'var(--color-danger)', out: 'var(--color-danger)', no_supply: 'var(--color-text)', not_served: 'var(--color-danger)' }

/** What differs from the normal state, as sentences: the diagram's text for a screen reader and for everyone else. */
export function changes(c: OneLineCampus, s: OneLineState): string[] {
  const name = (id: string) => [...c.buses, ...c.sources, ...c.loads, ...c.branches, ...c.switches].find(e => e.id === id)?.name ?? id
  return [
    ...Object.entries(s.elements).filter(([, e]) => e.status !== 'in_service' || e.word).map(([id, e]) => `${name(id)}: ${e.word ?? WORD[e.status]}`),
    ...c.switches.filter(w => s.positions?.[w.id] && s.positions[w.id] !== w.normal).map(w => `${w.name}: ${s.positions?.[w.id]}, normally ${w.normal}`),
  ]
}

export function CampusOneLine({ campus: c, state: s, title }: { campus: OneLineCampus; state: OneLineState; title: string }) {
  const { at, width, height } = layout(c)
  const id = useId()
  const st = (e: string): Status => s.elements[e]?.status ?? 'in_service'
  const word = (e: string) => s.elements[e]?.word ?? WORD[st(e)]
  const line = (e: string) => { const l = LINE[st(e)]; return { style: { stroke: l.stroke }, strokeWidth: l.width, strokeDasharray: l.dash, fill: 'none' as const } }
  const T = ({ x, y, children, bold, tone, end, size = 10.5 }: { x: number; y: number; children: ReactNode; bold?: boolean; tone?: string; end?: 'start' | 'end'; size?: number }) => (
    <text x={x} y={y} textAnchor={end ?? 'middle'} style={{ fontSize: size, fontWeight: bold ? 600 : 400, fill: tone ?? 'var(--color-text)', stroke: 'var(--color-bg-2)', strokeWidth: 3, paintOrder: 'stroke' }}>{children}</text>)
  const Cross = ({ x, y }: { x: number; y: number }) => <path d={`M${x - 6} ${y - 6} l12 12 M${x + 6} ${y - 6} l-12 12`} style={{ stroke: 'var(--color-danger)' }} strokeWidth={2.2} />
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${title}, diagram`}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby={id} className="mx-auto max-w-none" style={{ fontFamily: 'var(--font-sans)' }}>
        <title id={id}>{[title, ...changes(c, s)].join('. ')}</title>
        {c.branches.map(b => {
          const from = at[b.from], to = at[b.to], x = to.feed, y1 = from.y, y2 = to.y, m = (y1 + y2) / 2 - 8
          return (
            <g key={b.id}>
              {b.kind === 'transformer' ? <>
                <path d={`M${x} ${y1} V${m - 17} M${x} ${m + 17} V${y2}`} {...line(b.id)} />
                <circle cx={x} cy={m - 6} r={11} {...line(b.id)} /><circle cx={x} cy={m + 6} r={11} {...line(b.id)} />
              </> : <path d={`M${x} ${y1} V${y2}`} {...line(b.id)} />}
              {st(b.id) === 'out' && <Cross x={x} y={m} />}
              <T x={x + 17} y={m - 3} end="start" bold>{b.name}</T>
              <T x={x + 17} y={m + 10} end="start" tone={word(b.id) ? TONE[st(b.id)] : 'var(--color-muted)'} bold={!!word(b.id)}>{word(b.id) || b.rating}</T>
            </g>)
        })}
        {c.buses.map(b => { const p = at[b.id]; return (
          <g key={b.id}>
            <path d={`M${p.x + 8} ${p.y} H${p.x + p.w - 8}`} {...line(b.id)} strokeWidth={5} />
            <T x={p.x + 8} y={p.y + 16} end="start" bold>{b.name}</T>
            <T x={p.x + 8} y={p.y + 28} end="start" tone={word(b.id) ? TONE[st(b.id)] : 'var(--color-muted)'} bold={!!word(b.id)}>{word(b.id) || `${b.kv} kV`}</T>
          </g>) })}
        {c.buses.flatMap(b => at[b.id].items.map(i => {
          const y = at[b.id].y
          if (i.kind === 'source') {
            const e = c.sources.find(q => q.id === i.id) as OneLineCampus['sources'][number]
            return (
              <g key={i.id}>
                <path d={`M${i.x} ${y} V${y - 26}`} {...line(i.id)} />
                <circle cx={i.x} cy={y - 40} r={14} {...line(i.id)} style={{ stroke: LINE[st(i.id)].stroke, fill: 'var(--color-bg)' }} strokeWidth={1.5} />
                {e.glyph === 'grid' ? <path d={`M${i.x - 8} ${y - 34} l12 -12 M${i.x - 5} ${y - 31} l12 -12 M${i.x - 10} ${y - 38} l9 -9`} style={{ stroke: 'var(--color-text)' }} strokeWidth={1.2} />
                  : <g transform={`translate(${i.x - 7.5} ${y - 47.5})`} style={{ color: 'var(--color-text)' }}>{GLYPHS[e.glyph]}</g>}
                {st(i.id) === 'out' && <Cross x={i.x} y={y - 40} />}
                <T x={i.x} y={y - 73} bold>{e.name}</T>
                <T x={i.x} y={y - 60} tone={word(i.id) ? TONE[st(i.id)] : 'var(--color-muted)'} bold={!!word(i.id)}>{word(i.id) || e.rating}</T>
              </g>)
          }
          const e = c.loads.find(q => q.id === i.id) as OneLineCampus['loads'][number]
          return (
            <g key={i.id}>
              <path d={`M${i.x} ${y} V${y + 58}`} {...line(i.id)} />
              {e.ups && <><rect x={i.x - 14} y={y + 34} width={28} height={14} rx={2} style={{ fill: 'var(--color-bg)', stroke: 'var(--color-text)' }} /><T x={i.x} y={y + 44.5} size={9}>UPS</T></>}
              <path d={`M${i.x - 6} ${y + 57} h12 l-6 10 z`} style={{ fill: LINE[st(i.id)].stroke }} />
              <T x={i.x} y={y + 82} bold>{e.name}</T>
              <T x={i.x} y={y + 95} tone={word(i.id) ? TONE[st(i.id)] : 'var(--color-muted)'} bold={!!word(i.id)}>{word(i.id) || e.rating}</T>
            </g>)
        }))}
        {c.switches.map(w => {
          const [l, r] = [at[w.a], at[w.b]].sort((p, q) => p.x - q.x), x1 = l.x + l.w - 8, x2 = r.x + 8, m = (x1 + x2) / 2, y = l.y
          const now = s.positions?.[w.id] ?? w.normal, moved = now !== w.normal
          return (
            <g key={w.id}>
              <path d={`M${x1} ${y} H${m - 13} M${m + 13} ${y} H${x2}`} style={{ stroke: 'var(--color-text)' }} strokeWidth={1.5} />
              <circle cx={m - 13} cy={y} r={3} style={{ fill: 'var(--color-text)' }} /><circle cx={m + 13} cy={y} r={3} style={{ fill: now === 'closed' ? 'var(--color-text)' : 'var(--color-bg)', stroke: 'var(--color-text)' }} />
              <path d={now === 'closed' ? `M${m - 13} ${y} H${m + 13}` : `M${m - 13} ${y} L${m + 9} ${y - 13}`} style={{ stroke: 'var(--color-text)' }} strokeWidth={2.5} />
              {moved && <circle cx={m} cy={y} r={23} fill="none" style={{ stroke: 'var(--color-text)' }} strokeWidth={1.2} />}
              <T x={m} y={y + 38} bold>{w.name}</T><T x={m} y={y + 51} bold={moved} tone={moved ? 'var(--color-text)' : 'var(--color-muted)'}>{moved ? `now ${now}` : `normally ${now}`}</T>
            </g>)
        })}
      </svg>
    </div>
  )
}

const Key = ({ status, children }: { status: Status; children: ReactNode }) => (
  <span className="inline-flex items-center gap-1.5"><svg width="24" height="8" aria-hidden><path d="M1 4 H23" style={{ stroke: LINE[status].stroke }} strokeWidth={LINE[status].width} strokeDasharray={LINE[status].dash} /></svg>{children}</span>)
/** Names only what this picture shows. */
export function OneLineKey({ campus, state }: { campus: OneLineCampus; state: OneLineState }) {
  const has = (...q: Status[]) => Object.values(state.elements).some(e => q.includes(e.status))
  return (
    <p className="flex flex-wrap gap-x-4 gap-y-1 text-[10.5px] text-muted">
      <Key status="in_service">in service</Key>
      {has('out') && <Key status="out">out, with a cross</Key>}
      {has('no_supply', 'not_served') && <Key status="no_supply">no supply</Key>}
      {has('overloaded') && <Key status="overloaded">above its rating</Key>}
      {campus.switches.some(w => state.positions?.[w.id] && state.positions[w.id] !== w.normal) && <span>ring: switched over in this outage</span>}
    </p>)
}
