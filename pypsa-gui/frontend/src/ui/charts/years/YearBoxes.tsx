// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useState } from 'react'
import { yearText } from '../../../texts/parts/valueOverYears'
import type { useYearEdit } from './useYearEdit'

interface BoxProps {
  label: string
  year: number
  value: number
  edit: ReturnType<typeof useYearEdit>
  limits?: { min?: number; max?: number }
}

function YearBox({ label, year, value, edit, limits }: BoxProps) {
  const [blank, setBlank] = useState(false)
  const reset = (save: boolean) => {
    setBlank(false)
    edit.finishYear(year, save && !blank)
  }
  return (
    <label className="flex flex-col text-ui-small text-text">
      {year}
      <input type="number" aria-label={yearText.edit(label, year)}
        className="ui-focus w-ui-unit min-h-ui-control rounded-ui border border-control bg-bg px-ui-field-x text-ui tabular-nums"
        min={limits?.min} max={limits?.max} step={edit.step}
        value={blank && !edit.draft?.pointer ? '' : value}
        onChange={e => {
          const next = e.currentTarget.valueAsNumber
          setBlank(!Number.isFinite(next))
          if (Number.isFinite(next)) edit.write(year, value, next)
        }}
        onBlur={() => reset(true)}
        onKeyDown={e => {
          if (e.key !== 'Enter' && e.key !== 'Escape') return
          e.preventDefault()
          reset(e.key === 'Enter')
        }}
      />
    </label>
  )
}

export function YearBoxes({ points, ...box }: Omit<BoxProps, 'year' | 'value'> & {
  points: readonly { year: number; value: number }[]
}) {
  return <div className="flex flex-wrap gap-ui-field-x">{points.map(point => <YearBox key={point.year} {...box} {...point} />)}</div>
}
