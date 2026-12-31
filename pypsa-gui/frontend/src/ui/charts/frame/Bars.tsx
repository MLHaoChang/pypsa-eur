// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { carrierColour } from '../../../components/charts/chartTheme'
import { TextLink } from '../../Button'
import type { BarsProps, BarValue } from '../../contracts'
import { barScale, isValue, spanStyle, valueText } from './chartScale'

function stackedParts(bar: BarValue) {
  let negative = 0
  let positive = 0
  if (!isValue(bar.value)) return []
  return (bar.parts ?? []).filter(part => isValue(part.value)).map(part => {
    const start = part.value < 0 ? negative : positive
    const end = start + part.value
    if (part.value < 0) negative = end
    else positive = end
    return { part, start, end }
  })
}

export function Bars({ label, bars, mark, empty }: BarsProps) {
  const stacks = bars.map(stackedParts)
  const values = bars.flatMap(b => isValue(b.value) ? [b.value] : [])
  for (const stack of stacks) for (const { end } of stack) values.push(end)
  if (isValue(mark?.value)) values.push(mark.value)
  const position = barScale(values)
  const zero = position(0)
  const base = mark && isValue(mark.value) ? position(mark.value) : null

  return (
    <figure aria-label={label} className="grid gap-2 text-ui-small text-text">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-ui-h3 font-semibold">{label}</span>
        {base !== null && <span className="flex items-center gap-2">
          <span aria-hidden className="w-4 border-b-2 border-dashed" />{mark?.label}
        </span>}
      </figcaption>
      {!bars.length && <p>{empty}</p>}
      {bars.map((bar, i) => {
        const parts = stacks[i]
        return (
          <div key={bar.id} className="grid grid-cols-[minmax(0,1fr)_minmax(0,3fr)_minmax(0,1fr)] items-center gap-x-2">
            <span className="wrap-anywhere">{bar.onOpen ? <TextLink label={bar.label} onClick={bar.onOpen} /> : bar.label}</span>
            <div aria-hidden className={`relative h-ui-tag-x rounded-ui ${isValue(bar.value) ? 'bg-plain-tint' : ''}`}>
              <div data-plot-track className="absolute inset-x-1 inset-y-0">
                {isValue(bar.value) && (
                  <>
                    <span data-bar-value className="absolute inset-y-0"
                      style={{ ...spanStyle(zero, position(bar.value)), backgroundColor: parts.length ? undefined
                        : bar.carrier ? carrierColour(bar.carrier, i) : bar.role === 'key' ? 'var(--color-chosen)' : 'var(--color-ink-600)' }} />
                    {parts.map(({ part, start, end }, j) => <span key={part.id} data-bar-part className="absolute inset-y-0"
                      style={{ ...spanStyle(position(start), position(end)), backgroundColor: carrierColour(part.carrier, j) }} />)}
                    <span data-zero-line className="absolute inset-y-0 border-l border-control" style={{ left: `${zero}%` }} />
                  </>
                )}
                {base !== null && <span data-bar-mark className="absolute inset-y-0 -translate-x-1/2 border-l-2 border-dashed"
                  style={{ left: `${base}%` }} />}
              </div>
            </div>
            <span className="wrap-anywhere text-right tabular-nums">{valueText(bar.value, bar.shown)}</span>
            {parts.length > 0 && <ul className="col-span-3 flex flex-wrap gap-x-4 gap-y-1">
              {parts.map(({ part }, j) => <li className="flex items-center gap-2" key={part.id}>
                <span className="w-4 border-b-2" aria-hidden style={{ borderColor: carrierColour(part.carrier, j) }} />
                <span>{part.label}</span> <span className="tabular-nums">{valueText(part.value, part.shown)}</span>
              </li>)}
            </ul>}
          </div>
        )
      })}
    </figure>
  )
}
