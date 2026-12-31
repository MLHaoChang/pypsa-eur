// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useRef, type KeyboardEvent } from 'react'
import type { FieldProps } from './contracts'
import { SourceMark } from './SourceMark'
import { useWhy } from './Why'

const INPUT = 'ui-focus h-ui-control w-full min-w-0 rounded-ui border px-ui-field-x text-ui'
const YES_NO = [{ id: 'yes', label: 'yes' }, { id: 'no', label: 'no' }]

/** One value to enter: label, input, unit and where it comes from. In a narrow place the unit and the source go below. */
export function Field(props: FieldProps) {
  const { id, label, value, unit, input, source, help, why, fault, needed, readOnly, onChange, onCommit, onReset } = props
  const base = useId()
  const whyParts = useWhy(why && { ...why, of: label })
  // Commit only what was typed: passing through a field with Tab stores nothing.
  const typed = useRef(false)
  const change = (next: string) => {
    typed.current = true
    onChange(next)
  }
  const commit = () => {
    if (typed.current && !readOnly) onCommit?.()
    typed.current = false
  }
  const reset = () => {
    typed.current = false
    onReset?.()
  }
  const [unitId, helpId, faultId, readOnlyId] = ['unit', 'help', 'fault', 'read'].map(n => `${base}-${n}`)
  const shared = {
    id,
    'aria-describedby': [unit && unitId, help && helpId, fault && faultId, readOnly && readOnlyId].filter(Boolean).join(' ') || undefined,
    'aria-invalid': fault ? true : undefined,
    'aria-required': needed || undefined,
    onBlur: commit,
  }
  const edge = fault ? 'border-failed' : readOnly ? 'border-line' : 'border-control'
  const look = `${INPUT} ${edge} ${readOnly ? 'bg-panel text-ink-600' : 'bg-bg text-text'}`
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Enter') commit()
  }
  const options = input.type === 'select' ? input.options : input.type === 'yesNo' ? YES_NO : null
  // A choice nobody can change now is shown as text: a disabled list box cannot be reached by keyboard.
  const shown = options?.find(o => o.id === value)?.label ?? value ?? ''

  return (
    <div className="@container border-b border-grid text-ui text-text">
      <div className="grid min-h-ui-row grid-cols-2 items-center gap-x-3 py-0.5 @xl:grid-cols-[minmax(var(--ui-label),1fr)_minmax(0,var(--ui-input))_var(--ui-unit)_var(--ui-source)]">
        <div>
          <label htmlFor={id}>{label}</label>
          {needed && <span className="text-ui-small text-attention"> needed</span>}
          {why && <> {whyParts.opener}</>}
          {help && <p className="text-ui-small text-ink-600" id={helpId}>{help}</p>}
        </div>
        {options && !readOnly ? (
          <select {...shared} className={look} onChange={e => change(e.target.value)} value={value ?? ''}>
            {/* An empty or unknown value is shown as what it is, never as the first choice. */}
            {!options.some(o => o.id === value) && <option disabled value={value ?? ''}>{value ?? 'Choose'}</option>}
            {options.map(o => {
              const reason = 'disabled' in o ? o.disabled : undefined
              return <option disabled={!!reason} key={o.id} value={o.id}>{reason ? `${o.label}: ${reason}` : o.label}</option>
            })}
          </select>
        ) : (
          <input
            {...shared}
            autoComplete="off"
            className={look}
            inputMode={input.type === 'number' ? 'decimal' : undefined}
            onChange={e => change(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={input.type === 'text' ? input.placeholder : undefined}
            readOnly={!!readOnly}
            type={input.type === 'date' ? 'date' : 'text'}
            value={shown}
          />
        )}
        <span className="text-ink-600" id={unitId}>{unit}</span>
        <span className="justify-self-end text-ui-small whitespace-nowrap">
          {source && <SourceMark {...source} of={label} />}
          {onReset && !readOnly && (
            <>
              {source && ', '}
              <button
                aria-label={`Undo your value for ${label}`}
                className="ui-focus min-h-ui-control cursor-pointer text-chosen underline underline-offset-3"
                onClick={reset}
                onMouseDown={e => e.preventDefault()} // keeps the focus: leaving the input would commit first
                type="button"
              >
                undo
              </button>
            </>
          )}
        </span>
      </div>
      {whyParts.box}
      {fault && <p className="pb-2 text-ui-small font-semibold text-failed" id={faultId} role="alert">{fault}</p>}
      {readOnly && <p className="pb-2 text-ui-small text-ink-600" id={readOnlyId}>{readOnly}</p>}
    </div>
  )
}
