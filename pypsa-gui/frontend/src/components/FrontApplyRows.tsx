// DC review 01a (UX 42): the apply card's rows in the front panel's words.
// The labels are the panel's table headers (frontModel), so the card and the
// table read the same; the source, level and revision args are the call's
// bookkeeping and stay in the full request only.
import AssetName from './AssetName'
import { costScale, type FrontRow } from '../pages/results/front/frontModel'

export interface FrontApplyRow {
  label: string
  value: string
  /** A built asset: the name is shown through AssetName. */
  asset?: string
}

const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)

/** One built asset from the read's "name: size unit"; the name may hold a colon. */
function splitBuilt(s: string): { name: string; size: string } {
  const at = s.lastIndexOf(': ')
  return at < 0 ? { name: s, size: '' } : { name: s.slice(0, at), size: s.slice(at + 2) }
}

export function frontApplyRows(args: Record<string, unknown>): FrontApplyRow[] {
  const rows: FrontApplyRow[] = []
  if (typeof args.index === 'number') rows.push({ label: 'Design', value: `#${args.index + 1}` })
  const cap = str(args.co2_cap)
  if (cap) rows.push({ label: 'CO₂ limit (t/yr)', value: cap })
  if (typeof args.cost === 'number' || args.cost === null) {
    const cost = typeof args.cost === 'number' ? args.cost : null
    const scale = costScale([{ cost } as FrontRow], str(args.currency))
    rows.push({ label: `Cost (${scale.unit})`, value: scale.cell(cost) })
  }
  if (Array.isArray(args.built)) {
    for (const b of args.built) {
      if (typeof b !== 'string') continue
      const { name, size } = splitBuilt(b)
      rows.push({ label: 'Built', value: size, asset: name })
    }
  }
  return rows
}

export function FrontApplyRows({ args }: { args: Record<string, unknown> }) {
  return (
    <ul className="text-[11px] text-muted mb-2 break-words" data-testid="chat-confirmation-args">
      {frontApplyRows(args).map((r, i) => (
        <li key={`${r.label}-${i}`}>
          {r.label}: {r.asset !== undefined
            ? <><AssetName id={r.asset} />{r.value ? ` · ${r.value}` : ''}</>
            : r.value}
        </li>
      ))}
    </ul>
  )
}
