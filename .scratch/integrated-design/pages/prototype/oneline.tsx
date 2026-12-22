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
  /** `to`: a transfer switch that feeds this board from `a` or from `b`, never from both. Its position is the id of
   *  the board it stands on, or `open`. */
  switches: { id: string; name: string; a: string; b: string; to?: string; normal: string; control: 'remote' | 'manual' }[]
}
export interface OneLineState {
  /** Elements that are not simply in service. `word` is shown beside the element. */
  elements: Record<string, { status: Status; word?: string }>
  /** Switches that stand differently from their normal position. */
  positions?: Record<string, string>
  /** This position does not hold its limits, so it does not count as help. */
  noRelief?: boolean
}
/** "closed", "open", or "on Main board A" for a transfer switch. */
const stands = (c: OneLineCampus, w: OneLineCampus['switches'][number], p: string) => (w.to && p !== 'open' ? `on ${c.buses.find(b => b.id === p)?.name}` : p)
export const NORMAL: OneLineState = { elements: {} }
const WORD: Record<Status, string> = { in_service: '', out: 'out', no_supply: 'no supply', overloaded: 'overloaded', not_served: 'not served', interrupted: 'interrupted' }

const SLOT = 104, ROW = 196, TOP = 104, GAP = 100
type Placed = { x: number; y: number; w: number; feed: number; items: { kind: 'source' | 'load'; id: string; x: number }[]; kids: { branch: string; bus: string }[] }

/** Boards become rows by how many branches lie between them and the top one. Boards joined by a switch sit side by
 *  side; the board behind a transfer switch sits below its two sources. A board's name has its own space at the left
 *  end, so that no line runs through it. */
function layout(c: OneLineCampus) {
  const at: Record<string, Placed> = {}
  const plainSwitches = c.switches.filter(s => !s.to)
  const tied = (a: string, b: string) => plainSwitches.some(s => (s.a === a && s.b === b) || (s.a === b && s.b === a))
  const fedByBranch = (id: string) => c.branches.some(b => b.to === id)
  const behindTransfer = (id: string) => c.switches.some(s => s.to === id)
  const nameWidth = (id: string) => Math.max((c.buses.find(b => b.id === id)?.name.length ?? 0) * 6.2, 70) + 22
  const shift = (id: string, dx: number) => { const p = at[id]; p.x += dx; p.feed += dx; p.items.forEach(i => { i.x += dx }); p.kids.forEach(k => shift(k.bus, dx)) }
  const place = (id: string, x0: number, y: number): number => {
    const sources = c.sources.filter(s => s.bus === id), loads = c.loads.filter(l => l.bus === id), kids = c.branches.filter(b => b.from === id)
    const fed = fedByBranch(id) || behindTransfer(id), start = x0 + nameWidth(id), half = kids.length ? Math.ceil(loads.length / 2) : loads.length
    const me: Placed = { x: x0, y, w: 0, feed: 0, items: [], kids: [] }
    at[id] = me
    let x = start
    loads.slice(0, half).forEach(l => { me.items.push({ kind: 'load', id: l.id, x: x + SLOT / 2 }); x += SLOT })
    kids.forEach((k, i) => {
      x = group(k.to, x, y + ROW); me.kids.push({ branch: k.id, bus: k.to })
      if (kids[i + 1]) x += tied(k.to, kids[i + 1].to) || c.switches.some(s => s.to && [s.a, s.b].includes(k.to)) ? GAP : 16
    })
    loads.slice(half).forEach(l => { me.items.push({ kind: 'load', id: l.id, x: x + SLOT / 2 }); x += SLOT })
    const tops = sources.length + (fed ? 1 : 0), w = Math.max(x - start, tops * SLOT, SLOT), spare = w - (x - start)
    if (spare > 0) { me.items.forEach(i => { i.x += spare / 2 }); me.kids.forEach(k => shift(k.bus, spare / 2)) }
    const mid = Math.floor(tops / 2), step = w / Math.max(tops, 1)
    const xs = Array.from({ length: tops }, (_, i) => start + step * (i + 0.5))
    me.feed = fed ? xs[mid] : start + w / 2
    sources.forEach((s, i) => me.items.push({ kind: 'source', id: s.id, x: xs[fed && i >= mid ? i + 1 : i] }))
    me.w = start - x0 + w
    return x0 + me.w
  }
  /** A board and, to its right, the boards that only a switch joins to it. */
  const group = (id: string, x0: number, y: number): number => {
    let x = place(id, x0, y)
    for (const b of c.buses) if (!at[b.id] && !fedByBranch(b.id) && !behindTransfer(b.id) && tied(id, b.id)) x = group(b.id, x + GAP, y)
    return x
  }
  let x = 8
  for (const b of c.buses) if (!at[b.id] && !fedByBranch(b.id) && !behindTransfer(b.id) && (c.branches.some(k => k.from === b.id) || c.sources.some(s => s.bus === b.id))) x = group(b.id, x, TOP) + 16
  for (const s of c.switches) if (s.to) {
    const [l, q] = [at[s.a], at[s.b]].sort((a, b) => a.x - b.x)
    place(s.to, 0, Math.max(l.y, q.y) + ROW)
    shift(s.to, (l.x + l.w + q.x) / 2 - at[s.to].feed)
  }
  const all = Object.values(at), left = Math.min(...all.map(p => p.x))
  if (left < 8) for (const p of all) { const dx = 8 - left; p.x += dx; p.feed += dx; p.items.forEach(i => { i.x += dx }) }
  const y = Math.max(...all.map(p => p.y))
  const around = plainSwitches.some(s => at[s.a].y === y && at[s.b].y === y && between(at, s.a, s.b))
  return { at, width: Math.max(...all.map(p => p.x + p.w), ...c.branches.map(b => at[b.to].feed + 17 + Math.max(b.name.length, 12) * 6.6)) + 8, height: y + (around ? 190 : 118) }
}
/** Another board stands between these two in the same row, so their switch goes around it. */
const between = (at: Record<string, Placed>, a: string, b: string) => {
  const [l, q] = [at[a], at[b]].sort((m, n) => m.x - n.x)
  return Object.values(at).some(p => p.y === l.y && p.x > l.x && p.x < q.x)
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
    ...c.switches.filter(w => s.positions?.[w.id] && s.positions[w.id] !== w.normal).map(w => `${w.name}: ${stands(c, w, s.positions?.[w.id] as string)}, normally ${stands(c, w, w.normal)}`),
    ...(s.noRelief ? ['This position does not hold its limits: it gives no relief'] : []),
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
            <T x={p.x + 17} y={p.y + 17} end="start" bold>{b.name}</T>
            <T x={p.x + 17} y={p.y + 29} end="start" tone={word(b.id) ? TONE[st(b.id)] : 'var(--color-muted)'} bold={!!word(b.id)}>{word(b.id) || `${b.kv} kV`}</T>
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
          const now = s.positions?.[w.id] ?? w.normal, moved = now !== w.normal, ink = { stroke: 'var(--color-text)' }, bg = 'var(--color-bg)'
          const [l, r] = [at[w.a], at[w.b]].sort((p, q) => p.x - q.x)
          const Label = ({ x, y, end }: { x: number; y: number; end?: 'start' }) => <>
            <T x={x} y={y} end={end} bold>{w.name}</T>
            <T x={x} y={y + 13} end={end} bold={moved} tone={moved ? 'var(--color-text)' : 'var(--color-muted)'}>{moved ? 'now' : 'normally'} {stands(c, w, now)}</T>
            {moved && s.noRelief && <T x={x} y={y + 26} end={end} bold tone="var(--color-danger)">gives no relief</T>}
          </>
          if (w.to) {
            // Two contacts, one pole: the pole feeds the board below, the blade stands on one source or on none.
            const t = at[w.to], m = t.feed, y = t.y - 66, x1 = l.x + l.w - 8, x2 = r.x + 8, blade = now === 'open' ? m : (at[now] === l ? m - 16 : m + 16)
            return (
              <g key={w.id}>
                <path d={`M${x1} ${l.y} V${y} H${m - 16} M${x2} ${r.y} V${y} H${m + 16} M${m} ${y + 24} V${t.y}`} fill="none" style={ink} strokeWidth={1.5} />
                <path d={`M${m} ${y + 24} L${blade} ${now === 'open' ? y + 6 : y}`} style={ink} strokeWidth={2.5} />
                {[m - 16, m + 16].map(x => <circle key={x} cx={x} cy={y} r={3} style={{ ...ink, fill: x === blade ? 'var(--color-text)' : bg }} />)}
                <circle cx={m} cy={y + 24} r={3} style={{ fill: 'var(--color-text)' }} />
                {moved && <circle cx={m} cy={y + 11} r={26} fill="none" style={ink} strokeWidth={1.2} strokeDasharray={s.noRelief ? '3 3' : undefined} />}
                <Label x={m + 34} y={y + 22} end="start" />
              </g>)
          }
          // Side by side: on the bar. Around another board: below it. On two rows: down, then across.
          const round = l.y === r.y && between(at, w.a, w.b), x1 = l.x + l.w - 8
          const up = l.y <= r.y ? l : r, down = up === l ? r : l
          const x2 = round ? r.x + r.w - 8 : r.x + 8, y = round ? l.y + 118 : down.y, m = (x1 + x2) / 2
          const path = l.y === r.y ? (round ? `M${x1} ${l.y} V${y} H${m - 13} M${m + 13} ${y} H${x2} V${r.y}` : `M${x1} ${y} H${m - 13} M${m + 13} ${y} H${x2}`)
            : up === l ? `M${x1} ${l.y} V${y} H${m - 13} M${m + 13} ${y} H${x2}` : `M${x1} ${y} H${m - 13} M${m + 13} ${y} H${x2} V${r.y}`
          return (
            <g key={w.id}>
              <path d={path} fill="none" style={ink} strokeWidth={1.5} />
              <circle cx={m - 13} cy={y} r={3} style={{ fill: 'var(--color-text)' }} /><circle cx={m + 13} cy={y} r={3} style={{ fill: now === 'closed' ? 'var(--color-text)' : bg, ...ink }} />
              <path d={now === 'closed' ? `M${m - 13} ${y} H${m + 13}` : `M${m - 13} ${y} L${m + 9} ${y - 13}`} style={ink} strokeWidth={2.5} />
              {moved && <circle cx={m} cy={y} r={23} fill="none" style={ink} strokeWidth={1.2} strokeDasharray={s.noRelief ? '3 3' : undefined} />}
              <Label x={m} y={y + 38} />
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
      {campus.switches.some(w => state.positions?.[w.id] && state.positions[w.id] !== w.normal) && <span>{state.noRelief ? 'dashed ring: switched over, but it gives no relief' : 'ring: switched over in this outage'}</span>}
    </p>)
}
