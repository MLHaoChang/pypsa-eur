// SPDX-License-Identifier: MIT
import { Heading } from '../../../ui/Heading'
import { SourceMark } from '../../../ui/SourceMark'
import { libraryEntryText as w } from '../../../texts/pages/libraryEntry'
import type { Figure, Mark } from '../api'

export function figureText(figure?: Figure | null): string {
  return figure?.value == null ? w.unknown : [figure.value, figure.unit].filter(part => part !== '').join(' ')
}

export function FigureDetails({ figure, mark }: { figure: Figure; mark?: Mark }) {
  const sourceKind = figure.assumed || figure.source?.toLowerCase() === 'assumed' ? 'assumed' :
    mark === 'yours' ? 'yours' : figure.source ? 'source' : undefined
  return (
    <div className="grid gap-1">
      <span>{figureText(figure)}</span>
      {sourceKind && (figure.value != null || sourceKind === 'assumed') && <SourceMark kind={sourceKind} of={figure.label} />}
      {(figure.source != null || figure.source_year != null) &&
        <span className="text-ui-small text-ink-600">{figure.source ?? w.unknown}{figure.source_year != null && <> · {figure.source_year}</>}</span>}
      {figure.money_year != null && <span className="text-ui-small text-ink-600">{w.moneyYear(figure.money_year)}</span>}
      {figure.projection_year != null && <span className="text-ui-small text-ink-600">{w.projectionYear(figure.projection_year)}</span>}
      {(figure.low != null || figure.high != null) && <span className="text-ui-small text-ink-600">
        {w.usualRange(figure.low ?? w.unknown, figure.high ?? w.unknown)} {figure.unit}
        {figure.range_source && <> · {figure.range_source}</>}
      </span>}
    </div>
  )
}

export function ValuePage({ name, project, library, own, mark }: {
  name: string
  project?: Figure | null
  library?: Figure | null
  own?: Figure | null
  mark?: Mark
}) {
  return (
    <section className="grid gap-4 text-ui text-text">
      <Heading level={2} text={name} subtitle={w.viewValue} />
      <dl className="grid gap-3">
        {([{ label: w.projectValue, figure: project }, { label: w.libraryValue, figure: library, mark },
          { label: w.ownValue, figure: own, mark: 'yours' }] as const).map(row => (
          <div key={row.label}>
            <dt className="font-semibold">{row.label}</dt>
            <dd>{row.figure ? <FigureDetails figure={row.figure} mark={'mark' in row ? row.mark : undefined} /> : w.unknown}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
