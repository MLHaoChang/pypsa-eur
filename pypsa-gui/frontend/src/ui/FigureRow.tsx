// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { FigureRowProps } from './contracts'
import { Shown } from './Shown'
import { SourceMark } from './SourceMark'
import { StatusWord } from './StatusWord'

/** The two or three figures at the top of a result. */
export function FigureRow({ figures }: FigureRowProps) {
  // A link needs its full height, and the labels beside it stay in line.
  const links = figures.some(f => f.onOpen)
  const marks = figures.some(f => f.source)
  return (
    <div className="@container">
      <dl className="grid gap-6 border-y border-line py-4 text-ui text-text @lg:grid-cols-3">
        {figures.map(f => (
          <div key={f.id}>
            <dt className={`text-ink-600 ${links ? 'flex min-h-ui-control items-center' : ''}`}>
              {f.onOpen
                ? <button className="ui-focus min-h-ui-control cursor-pointer text-left underline underline-offset-3" onClick={f.onOpen} type="button">{f.label}</button>
                : f.label}
            </dt>
            <dd className={`flex flex-wrap items-center gap-2 text-ui-h2 font-semibold ${marks ? 'min-h-ui-control' : ''}`}>
              <span><Shown {...f.value} /></span>
              {f.outOfDate && <StatusWord kind="outOfDate" word="Out of date" />}
              {f.source && <SourceMark {...f.source} of={f.label} />}
            </dd>
            {f.period && <dd className="text-ui-small text-ink-600">{f.period}</dd>}
          </div>
        ))}
      </dl>
    </div>
  )
}
