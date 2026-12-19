// The party board's stream splits (site-commercial-ux 04, K4): pure helpers
// over `ValueFlowConfig.splits`. A split names a shared stream (the whole
// bill, one bill item, the connection fees, the export price) and each
// party's share; the site party pays the stream and every other party pays
// the site its share. Shares are stored as fractions that sum to 1.
import type { StreamSplit, ValueFlowConfig } from '../../api/types'
import type { DesignerContext } from '../../api/commercial'
import { update } from './designerModel'
import { STREAM_WORDS, streamWords } from '../results/investment/businessCaseWords'

export interface StreamOption { id: string; label: string }

type Items = Pick<DesignerContext, 'tariff_items'>

/** The board's words for the streams a split can name, from the bill's own
 *  stream words (`STREAM_WORDS`): the connection fees are booked as the
 *  network capacity charge, the export price as export sales. */
export const SPLIT_STREAM_WORDS: Record<'bill' | 'connection' | 'export_price', string> = {
  bill: `${STREAM_WORDS.bill} (all items)`,
  connection: STREAM_WORDS.network_capacity,
  export_price: STREAM_WORDS.export,
}

/** A stream's label. A bill item reads by its stream's words, as the ledger
 *  and the business case name it ("Energy bill: network energy charge"); the
 *  item's own id never shows. Two items on one stream read "(1)", "(2)". */
export function streamLabel(stream: string, ctx?: Items): string {
  if (stream.startsWith('bill:')) {
    const id = stream.slice(5)
    const items = ctx?.tariff_items ?? []
    const item = items.find(i => i.id === id)
    const words = item ? streamWords(item.stream).toLowerCase() : 'one item'
    const same = item ? items.filter(i => i.stream === item.stream) : []
    const nth = same.length > 1 ? ` (${same.indexOf(item!) + 1})` : ''
    return `${STREAM_WORDS.bill}: ${words}${nth}`
  }
  return SPLIT_STREAM_WORDS[stream as keyof typeof SPLIT_STREAM_WORDS] ?? STREAM_WORDS.bill
}

/** The streams a split can name, in board order. */
export function streamOptions(ctx: Items): StreamOption[] {
  return ['bill', ...ctx.tariff_items.map(i => `bill:${i.id}`), 'connection', 'export_price']
    .map(id => ({ id, label: streamLabel(id, ctx) }))
}

/** A server problem about a split, in the board's words: the stream's label
 *  first, each party by its board name (`names`, id → name; the id where
 *  none), and no stream keys or raw share numbers (UX 50, condition 4).
 *  `split of bill:energy: x is not a participant` →
 *  `Energy bill: energy import: x is not a party on this board.` */
export function splitProblemWords(problem: string, ctx?: Items,
                                  names: Record<string, string> = {}): string {
  const p = problem.trim()
  // Matched trimmed and case-insensitive, as the server matches parties.
  const who = (id: string) => {
    const key = Object.keys(names).find(k => k.trim().toLowerCase() === id.trim().toLowerCase())
    return key === undefined ? id.trim() : names[key]
  }
  const m = /^split of (bill(?::\S+?)?|connection|export_price): (.*)$/.exec(p)
  if (m) {
    const label = streamLabel(m[1], ctx)
    const rest = m[2]
    const missing = /^(.+?) is not a participant$/.exec(rest)
    if (missing) return `${label}: ${who(missing[1])} is not a party on this board.`
    const twice = /^(.+?) is named twice\b/.exec(rest)
    if (twice) return `${label}: ${who(twice[1])} is named twice.`
    if (rest.startsWith('the hub allocation key already splits')) {
      return `${label}: The energy hub's allocation key already shares this stream. Use one or the other.`
    }
    return `${label}: this split cannot be saved as it is.`
  }
  const twice = /^stream (\S+) is split twice$/.exec(p)
  if (twice) return `${streamLabel(twice[1], ctx)}: It is split twice.`
  const item = /^split names bill item (\S+), which the import tariff does not have/.exec(p)
  if (item) return `${streamLabel(`bill:${item[1]}`, ctx)}: The import tariff has no such item.`
  if (/^split names bill item \S+, but the project has no import tariff$/.test(p)) {
    return 'A split names a bill item, but the project has no import tariff. Remove that split.'
  }
  if (/split shares must sum to 1/.test(p)) return 'Each split must sum to 100 %.'
  if (/each share is between 0 and 1/.test(p)) return 'Each share must be between 0 % and 100 %.'
  if (/unknown split stream/.test(p)) return 'A split names a stream this project does not have.'
  if (/a split needs a non-empty shares map/.test(p)) return 'Each split needs at least one party.'
  return p
}

const splitsOf = (cfg: ValueFlowConfig): StreamSplit[] => cfg.splits ?? []

/** A new split on `stream`, all of it with the site party. */
export function addSplit(cfg: ValueFlowConfig, stream: string, site: string): ValueFlowConfig {
  if (splitsOf(cfg).some(s => s.stream === stream)) return cfg
  return update(cfg, { splits: [...splitsOf(cfg), { stream, shares: { [site]: 1 } }] })
}

export function removeSplit(cfg: ValueFlowConfig, stream: string): ValueFlowConfig {
  return update(cfg, { splits: splitsOf(cfg).filter(s => s.stream !== stream) })
}

/** Set `party`'s share of `stream` in percent; an empty or zero cell drops it. */
export function setSharePct(cfg: ValueFlowConfig, stream: string, party: string,
                            pct: number | null): ValueFlowConfig {
  return update(cfg, {
    splits: splitsOf(cfg).map(s => {
      if (s.stream !== stream) return s
      const shares = { ...s.shares }
      if (pct === null || !Number.isFinite(pct) || pct === 0) delete shares[party]
      else shares[party] = pct / 100
      return { ...s, shares }
    }),
  })
}

/** The row's total in percent, rounded to 0.01 %. */
export function totalPct(split: StreamSplit): number {
  return Math.round(Object.values(split.shares).reduce((a, b) => a + b, 0) * 10000) / 100
}

/** Every split is non-empty, each share in [0, 100] %, and each row sums to 100 %. */
export function splitsReady(cfg: ValueFlowConfig): boolean {
  return splitsOf(cfg).every(s => Object.keys(s.shares).length > 0
    && Object.values(s.shares).every(v => Number.isFinite(v) && v >= 0 && v <= 1)
    && totalPct(s) === 100)
}

/** The config as saved: each row's float residue (70 % + 30 % entered as
 *  0.7 + 0.3) put on its last party, so the server's exact sum-to-1 holds. */
export function normalisedSplits(cfg: ValueFlowConfig): ValueFlowConfig {
  if (!cfg.splits?.length) return cfg
  return {
    ...cfg,
    splits: cfg.splits.map(s => {
      const keys = Object.keys(s.shares)
      if (keys.length === 0 || totalPct(s) !== 100) return s
      const last = keys[keys.length - 1]
      const rest = keys.slice(0, -1).reduce((a, k) => a + s.shares[k], 0)
      return { ...s, shares: { ...s.shares, [last]: 1 - rest } }
    }),
  }
}
