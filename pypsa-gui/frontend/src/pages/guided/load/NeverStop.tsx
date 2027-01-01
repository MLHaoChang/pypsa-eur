import { criticalLoadAtYear } from './criticalLoad'
import { guidedLoadText as t } from '../../../texts/pages/guidedLoad'

export interface NeverStopLoadYear {
  year: number
  loadMw: number
  unit: string
  criticalShare?: number | null
}

function amount(value: number): string {
  return new Intl.NumberFormat('en', { maximumFractionDigits: 3 }).format(value)
}

export function NeverStop({ years, order }: {
  years: readonly NeverStopLoadYear[]
  /** Supplied order only; this panel does not persist it. */
  order: readonly string[]
}) {
  const grouped = new Map<string, NeverStopLoadYear[]>()
  for (const row of years) {
    const key = `${row.year}\u0000${row.unit}`
    grouped.set(key, [...(grouped.get(key) ?? []), row])
  }
  const groups = [...grouped.entries()].map(([key, rows]) => {
    const [year, unit] = key.split('\u0000')
    const total = rows.reduce((sum, row) => sum + row.loadMw, 0)
    const shares = rows.map(row => criticalLoadAtYear(row.loadMw, row.criticalShare ?? undefined))
    const known = shares.every(share => share.state === 'known')
    const critical = known ? shares.reduce((sum, share) => sum + (share.state === 'known' ? share.mw : 0), 0) : null
    return { year, unit, total, critical }
  })
  return <section aria-labelledby="never-stop-title" className="grid gap-3">
    <h2 id="never-stop-title" className="text-ui-h2 font-semibold">{t.neverStop}</h2>
    <div className="grid gap-2">
      {groups.map(({ year, unit, total, critical }) => <article key={`${year}-${unit}`} aria-label={`${year}, ${unit}`} className="grid gap-1">
        <h3>{year}</h3>
        {critical === null
          ? <p>{t.yearUnavailable}</p>
          : <><p>{t.bar(critical, total, unit, amount)}</p><div role="img" aria-label={t.bar(critical, total, unit, amount)} className="h-2 overflow-hidden rounded bg-panel">
            <div className="h-full bg-accent" style={{ width: `${total > 0 ? Math.min(100, critical / total * 100) : 0}%` }} />
          </div></>}
      </article>)}
    </div>
    <section aria-label={t.orderTitle}>
      <h3>{t.orderTitle}</h3>
      {order.length ? <ol>{order.map((name, index) => <li key={`${index}-${name}`}>{index === 0 ? t.first(name) : name}</li>)}</ol> : <p>{t.orderNotSet}</p>}
      <p>{t.orderReadOnly}</p>
    </section>
  </section>
}
