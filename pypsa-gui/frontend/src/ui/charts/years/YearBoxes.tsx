// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useState } from 'react'
import { yearText } from '../../../texts/parts/valueOverYears'
import { parseEnteredNumber } from '../../../utils/parseEnteredNumber'
import type { useYearEdit } from './useYearEdit'

interface BoxProps {
  label: string
  unit: string
  year: number
  value: number
  edit: ReturnType<typeof useYearEdit>
  limits?: { min?: number; max?: number }
}

function read(text: string, unit: string, limits: BoxProps['limits']): { value: number } | { fault: string } {
  const parsed = parseEnteredNumber(text)
  if (parsed.kind === 'ambiguous') return { fault: yearText.ambiguous(parsed.whole, parsed.decimal) }
  if (parsed.kind !== 'number') return { fault: yearText.enterNumber }
  const { value } = parsed
  if (limits?.min !== undefined && value < limits.min) return { fault: yearText.minimum(limits.min, unit) }
  if (limits?.max !== undefined && value > limits.max) return { fault: yearText.maximum(limits.max, unit) }
  return { value }
}

function YearBox({ label, unit, year, value, edit, limits }: BoxProps) {
  const faultId = useId()
  const [typed, setTyped] = useState<string | null>(null)
  const { chartCommit } = edit
  const chartEdit = edit.draft?.year === year && edit.draft.origin === 'chart'
  const shown = chartEdit ? null : typed
  const reading = shown === null ? undefined : read(shown, unit, limits)
  const fault = reading && 'fault' in reading ? reading.fault : undefined

  // A different control can replace this year's value while rejected text is still visible.
  useEffect(() => {
    if (chartCommit?.year === year) setTyped(null)
  }, [chartCommit, year])

  function commit() {
    if (chartEdit) return
    if (fault) {
      edit.finishYear(year, false)
      return
    }
    if (reading && 'value' in reading) edit.write(year, value, reading.value)
    edit.finishYear(year, true)
    setTyped(null)
  }
  function cancel() {
    edit.finishYear(year, false)
    setTyped(null)
  }

  return (
    <label className="flex flex-col text-ui-small text-text">
      {year}
      <input type="text" inputMode="decimal" aria-label={yearText.edit(label, year)}
        className={`ui-focus w-ui-unit min-h-ui-control rounded-ui border bg-bg px-ui-field-x text-ui tabular-nums
          ${fault ? 'border-failed' : 'border-control'}`}
        aria-invalid={fault ? true : undefined} aria-describedby={fault ? faultId : undefined}
        value={shown ?? String(value)}
        onChange={e => {
          const text = e.currentTarget.value
          setTyped(text)
          const parsed = read(text, unit, limits)
          if ('value' in parsed) edit.write(year, value, parsed.value)
        }}
        onBlur={commit}
        onKeyDown={e => {
          if (e.key === 'Enter') {
            e.preventDefault()
            commit()
          } else if (e.key === 'Escape') {
            e.preventDefault()
            e.stopPropagation()
            cancel()
          }
        }}
      />
      {fault && <span className="max-w-ui-input text-failed" role="alert" id={faultId}>{fault}</span>}
    </label>
  )
}

export function YearBoxes({ points, ...box }: Omit<BoxProps, 'year' | 'value'> & {
  points: readonly { year: number; value: number }[]
}) {
  return <div className="flex flex-wrap gap-ui-field-x">{points.map(point => <YearBox key={point.year} {...box} {...point} />)}</div>
}
