// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { memo } from 'react'
import { timeWords as words } from '../../../texts/parts/seriesOverTime'
import { joinFigure } from '../../../utils/format'
import type { PreparedSeries } from './timeViews'

const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 8 })

export const SeriesFigures = memo(function SeriesFigures({ sources, unit, sumUnit, formatTime }: {
  sources: readonly PreparedSeries[]
  unit: string
  sumUnit?: string
  formatTime: (time: number) => string
}) {
  const show = (value: number | null, unit: string) => value === null || !Number.isFinite(value)
    ? words.unknown : joinFigure({ value: number.format(value), unit })
  return <div className="grid gap-2">
    {sources.map(({ input, figures, sum }) => (
      <div key={input.id} className="grid gap-1 rounded-ui border border-line p-ui-field-x">
        <h4 className="text-ui-small font-semibold">{input.label}</h4>
        <dl className="flex flex-wrap gap-x-4 gap-y-2 text-ui-small">
          <div>
            <dt>{words.peak}</dt><dd className="font-semibold tabular-nums">{show(figures.peak, unit)}</dd>
            {figures.peakAt !== null && <dd>{formatTime(figures.peakAt)}</dd>}
          </div>
          <div><dt>{words.mean}</dt><dd className="font-semibold tabular-nums">{show(figures.mean, unit)}</dd></div>
          <div><dt>{words.low}</dt><dd className="font-semibold tabular-nums">{show(figures.low, unit)}</dd></div>
          {sumUnit && <div><dt>{words.sum}</dt><dd className="font-semibold tabular-nums">{show(sum, sumUnit)}</dd></div>}
          <div><dt>{words.missing}</dt><dd className="font-semibold tabular-nums">{show(figures.missingHours, 'h')}</dd></div>
        </dl>
      </div>
    ))}
  </div>
})
