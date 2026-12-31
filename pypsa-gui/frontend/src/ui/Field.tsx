// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, type KeyboardEvent } from 'react'
import type { FieldProps } from './contracts'
import { SourceMark } from './SourceMark'
import { Why } from './Why'

const INPUT = 'ui-focus h-ui-control w-full min-w-0 rounded-ui border bg-bg px-ui-field-x text-ui text-text'
const YES_NO = [{ id: 'yes', label: 'yes' }, { id: 'no', label: 'no' }]

/** One value to enter: label, input, unit and where it comes from. In a narrow place the unit and the source go below. */
export function Field(props: FieldProps) {
  const { id, label, value, unit, input, source, help, why, fault, needed, readOnly, onChange, onCommit, onReset } = props
  const base = useId()
  const [unitId, helpId, faultId, readOnlyId] = ['unit', 'help', 'fault', 'read'].map(n => `${base}-${n}`)
  const shared = {
    id,
    'aria-describedby': [unit && unitId, help && helpId, fault && faultId, readOnly && readOnlyId].filter(Boolean).join(' ') || undefined,
    'aria-invalid': fault ? true : undefined,
    'aria-required': needed || undefined,
    onBlur: readOnly ? undefined : onCommit,
  }
  const look = `${INPUT} ${fault ? 'border-failed' : readOnly ? 'border-line bg-panel text-ink-600' : 'border-control'}`
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Enter' && !readOnly) onCommit?.()
  }
  const options = input.type === 'select' ? input.options : input.type === 'yesNo' ? YES_NO : null

  return (
    <div className="@container border-b border-grid text-ui text-text">
      <div className="grid min-h-ui-row grid-cols-2 items-center gap-x-3 py-0.5 @xl:grid-cols-[minmax(0,1fr)_var(--ui-input)_var(--ui-unit)_var(--ui-source)]">
        <div>
          <label htmlFor={id}>{label}</label>
          {needed && <span className="text-ui-small text-attention"> needed</span>}
          {why && <> <Why {...why} of={label} /></>}
          {help && <p className="text-ui-small text-ink-600" id={helpId}>{help}</p>}
        </div>
        {options ? (
          <select {...shared} className={look} disabled={!!readOnly} onChange={e => onChange(e.target.value)} value={value ?? ''}>
            {/* An empty or unknown value is shown as what it is, never as the first choice. */}
            {!options.some(o => o.id === value) && <option disabled value={value ?? ''}>{value ?? 'Choose'}</option>}
            {options.map(o => (
              <option disabled={'disabled' in o && !!o.disabled} key={o.id} title={'disabled' in o ? o.disabled : undefined} value={o.id}>{o.label}</option>
            ))}
          </select>
        ) : (
          <input
            {...shared}
            autoComplete="off"
            className={look}
            inputMode={input.type === 'number' ? 'decimal' : undefined}
            onChange={e => onChange(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={input.type === 'text' ? input.placeholder : undefined}
            readOnly={!!readOnly}
            type={input.type === 'date' ? 'date' : 'text'}
            value={value ?? ''}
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
                onClick={onReset}
                type="button"
              >
                undo
              </button>
            </>
          )}
        </span>
      </div>
      {fault && <p className="pb-2 text-ui-small font-semibold text-failed" id={faultId} role="alert">{fault}</p>}
      {readOnly && <p className="pb-2 text-ui-small text-ink-600" id={readOnlyId}>{readOnly}</p>}
    </div>
  )
}
