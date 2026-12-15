// The party board's "Streams between parties" table (site-commercial-ux 04,
// K4): one row per split stream, one column per participant, each cell the
// party's share in percent. The site party pays the stream; every other
// party pays the site its share (export revenue runs the other way). The
// designer's Save writes it with the rest of the config.
import { useState } from 'react'
import type { DesignerContext } from '../../api/commercial'
import type { Participant, ValueFlowConfig } from '../../api/types'
import {
  addSplit, removeSplit, setSharePct, splitProblemWords, streamLabel, streamOptions, totalPct,
} from './splitsModel'

const input = 'border border-border rounded px-1 py-0.5 text-[11px] bg-bg'

export default function StreamSplits({ cfg, ctx, participants, problems, onChange }: {
  cfg: ValueFlowConfig
  ctx: DesignerContext
  participants: Participant[]
  problems: string[]
  onChange: (next: ValueFlowConfig) => void
}) {
  const splits = cfg.splits ?? []
  const free = streamOptions(ctx).filter(o => !splits.some(s => s.stream === o.id))
  const [pick, setPick] = useState('')
  const chosen = free.some(o => o.id === pick) ? pick : (free[0]?.id ?? '')
  const site = participants.find(p => p.id.trim().toLowerCase() === ctx.site_party.trim().toLowerCase())
  const siteName = site?.name || ctx.site_party
  const names = Object.fromEntries(participants.filter(p => p.name?.trim()).map(p => [p.id, p.name]))
  const both = splits.some(s => s.stream === 'bill') && splits.some(s => s.stream.startsWith('bill:'))

  return (
    <div className="space-y-1" data-testid="party-board-splits">
      <p className="text-muted">
        The supplier is paid by {siteName}. Each other party pays {siteName} its share.
        For export sales, {siteName} pays each party its share.</p>
      {splits.length === 0
        ? <p className="text-muted" data-testid="party-board-no-splits">
            No stream is split. {siteName} carries all of each.</p>
        : (
          <div className="overflow-x-auto max-w-full border border-border rounded">
            <table className="min-w-max">
              <thead>
                <tr className="text-left text-muted">
                  <th scope="col" className="font-normal sticky left-0 bg-bg px-1">Stream</th>
                  {participants.map(p => <th key={p.id} scope="col" className="font-normal px-1">{p.name || p.id}</th>)}
                  <th scope="col" className="font-normal px-1">Total</th>
                  <th scope="col" className="px-1"><span className="sr-only">Remove</span></th>
                </tr>
              </thead>
              <tbody>
                {splits.map(s => {
                  const label = streamLabel(s.stream, ctx)
                  const total = totalPct(s)
                  const ok = total === 100
                  return (
                    <tr key={s.stream} data-testid={`split-row-${s.stream}`}>
                      <th scope="row" className="font-normal text-left sticky left-0 bg-bg px-1">{label}</th>
                      {participants.map(p => {
                        const v = s.shares[p.id]
                        return (
                          <td key={p.id} className="px-1">
                            <input type="number" min={0} max={100} step="any" className={`${input} w-16`}
                                   aria-label={`${p.name || p.id} share of ${label} (%)`}
                                   value={v === undefined ? '' : Math.round(v * 1e6) / 1e4}
                                   onChange={e => onChange(setSharePct(cfg, s.stream, p.id,
                                     e.target.value === '' ? null : Number(e.target.value)))} />
                          </td>
                        )
                      })}
                      <td className={`px-1 ${ok ? 'text-muted' : 'text-warn'}`} data-testid={`split-total-${s.stream}`}>
                        {ok ? '100 %' : `Sums to ${total} %. Needs 100 %.`}</td>
                      <td className="px-1">
                        <button type="button" className="underline" aria-label={`Remove ${label} split`}
                                onClick={() => onChange(removeSplit(cfg, s.stream))}>Remove</button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      {both && (
        <p className="text-muted" data-testid="party-board-item-wins">
          A bill item&apos;s own row wins over {streamLabel('bill')} for that item.</p>
      )}
      <div className="flex items-center gap-2">
        <label className="flex items-center gap-1">
          <span>Split a stream</span>
          <select className={input} value={chosen} disabled={free.length === 0}
                  onChange={e => setPick(e.target.value)}>
            {free.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        </label>
        <button type="button" className="px-2 py-0.5 rounded border border-border disabled:opacity-50"
                disabled={free.length === 0}
                onClick={() => chosen && onChange(addSplit(cfg, chosen, ctx.site_party))}>Add split</button>
        {free.length === 0 && <span className="text-muted" data-testid="party-board-all-split">Every stream is split.</span>}
      </div>
      {problems.length > 0 && (
        <ul role="alert" className="text-danger pl-3 list-disc" data-testid="party-board-problems">
          {problems.map(p => <li key={p}>{splitProblemWords(p, ctx, names)}</li>)}
        </ul>
      )}
    </div>
  )
}
