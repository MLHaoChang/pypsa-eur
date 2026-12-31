// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, type KeyboardEvent, type ReactNode } from 'react'
import type { CheckBoxProps, ChipsProps, DisabledReason, Option, SelectBoxProps, SwitchProps, TabsProps } from './contracts'
import { GroupName, HiddenInput } from './Hidden'

const CELL = 'ui-focus-inside relative inline-flex min-h-ui-control cursor-pointer items-center gap-2 rounded-ui px-ui-control-x text-ui whitespace-nowrap has-aria-disabled:cursor-not-allowed has-aria-disabled:text-off'

/** A choice in a group, with its reason in view when it cannot be taken. */
function Cell({ option, look, checked, onPick, onAgain, disabled, icon }: {
  option: Option
  look: string
  checked: boolean
  onPick: () => void
  onAgain?: () => void
  disabled?: DisabledReason
  icon?: ReactNode
}) {
  const base = useId()
  const own = option.disabled
  const said = [option.about && `${base}-about`, own && `${base}-why`].filter(Boolean).join(' ') || undefined
  return (
    <span className="inline-flex flex-col items-start gap-1">
      <label className={`${CELL} ${look}`} title={option.about}>
        <HiddenInput
          checked={checked}
          describedBy={said}
          disabled={own ?? disabled}
          onAgain={onAgain}
          onPick={onPick}
        />
        {icon}
        {option.label}
        {option.detail && <span className="text-ui-small font-normal text-ink-600"> {option.detail}</span>}
      </label>
      {option.about && <span hidden id={`${base}-about`}>{option.about}</span>}
      {own && <span className="text-ui-small text-ink-600" id={`${base}-why`}>{own}</span>}
    </span>
  )
}

/** The group around the choices: its name, and one reason for all of them. */
function Group({ label, one, disabled, look, children }: {
  label: string
  one: boolean
  disabled?: DisabledReason
  look: string
  children: ReactNode
}) {
  const id = useId()
  return (
    <div aria-describedby={disabled ? `${id}-why` : undefined} aria-label={label} role={one ? 'radiogroup' : 'group'}>
      <div className={look}><GroupName value={one ? id : null}>{children}</GroupName></div>
      {disabled && <p className="mt-1 text-ui-small text-ink-600" id={`${id}-why`}>{disabled}</p>}
    </div>
  )
}

export function Switch<Id extends string>({ label, options, value, onChange, onAgain, disabled }: SwitchProps<Id>) {
  return (
    <Group disabled={disabled} label={label} look="inline-flex flex-wrap rounded-ui bg-plain-tint" one>
      {options.map(o => (
        <Cell
          checked={o.id === value}
          disabled={disabled}
          key={o.id}
          look={`border has-checked:font-semibold ${o.id === value ? 'border-line bg-bg' : 'border-transparent'}`}
          onAgain={onAgain}
          onPick={() => onChange(o.id)}
          option={o}
        />
      ))}
    </Group>
  )
}

export function Chips<Id extends string>(props: ChipsProps<Id>) {
  const { label, options, disabled } = props
  const isOn = (id: Id) => (props.several ? props.values.includes(id) : props.value === id)
  const pick = (id: Id) => {
    if (!props.several) props.onChange(id)
    else props.onChange(isOn(id) ? props.values.filter(v => v !== id) : [...props.values, id])
  }
  return (
    <Group disabled={disabled} label={label} look="flex flex-wrap gap-2" one={!props.several}>
      {options.map(o => (
        <Cell
          checked={isOn(o.id)}
          disabled={disabled}
          icon={o.icon}
          key={o.id}
          look={`bg-bg font-semibold ${isOn(o.id) ? 'border-2 border-chosen' : 'border border-control'}`}
          onPick={() => pick(o.id)}
          option={o}
        />
      ))}
    </Group>
  )
}

export function Tabs<Id extends string>({ label, options, value, onChange, disabled, children }: TabsProps<Id>) {
  const base = useId()
  // Each reason names its tab: the arrow keys pass over a tab that cannot be used.
  const reasons = disabled ? [disabled] : options.filter(o => o.disabled).map(o => `${o.label}: ${o.disabled}`)
  const move = (e: KeyboardEvent) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return // the browser's own, such as Alt+Left for Back
    const usable = options.filter(o => !o.disabled)
    const at = usable.findIndex(o => o.id === value)
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: usable.length - 1 }[e.key]
    if (to === undefined || disabled || !usable.length) return
    e.preventDefault()
    const next = usable[(to + usable.length) % usable.length]
    onChange(next.id)
    document.getElementById(`${base}-${next.id}`)?.focus()
  }
  return (
    <div>
      <div aria-describedby={reasons.length ? `${base}-why` : undefined} aria-label={label} className="flex flex-wrap gap-4 border-b border-line" onKeyDown={move} role="tablist">
        {options.map(o => (
          <button
            aria-controls={o.id === value ? `${base}-panel` : undefined}
            aria-disabled={disabled || o.disabled ? true : undefined}
            aria-selected={o.id === value}
            className="ui-focus min-h-ui-control cursor-pointer border-b-3 border-transparent text-ui whitespace-nowrap aria-disabled:cursor-not-allowed aria-disabled:text-off aria-selected:border-text aria-selected:font-semibold"
            id={`${base}-${o.id}`}
            key={o.id}
            onClick={() => { if (!disabled && !o.disabled) onChange(o.id) }}
            role="tab"
            tabIndex={o.id === value ? 0 : -1}
            type="button"
          >
            {o.label}
            {o.detail && <span className="text-ui-small font-normal text-ink-600"> {o.detail}</span>}
          </button>
        ))}
      </div>
      {reasons.length > 0 && (
        <div className="mt-1 text-ui-small text-ink-600" id={`${base}-why`}>{reasons.map(r => <p key={r}>{r}</p>)}</div>
      )}
      <div aria-labelledby={`${base}-${value}`} id={`${base}-panel`} role="tabpanel">{children}</div>
    </div>
  )
}

export function CheckBox({ label, detail, checked, onChange, disabled }: CheckBoxProps) {
  const id = useId()
  return (
    <div className="text-ui">
      <label className="flex min-h-ui-control cursor-pointer items-center gap-3 has-aria-disabled:cursor-not-allowed has-aria-disabled:text-off">
        <input
          aria-describedby={[detail && `${id}-detail`, disabled && `${id}-why`].filter(Boolean).join(' ') || undefined}
          aria-disabled={disabled ? true : undefined}
          checked={checked}
          className="ui-focus size-5 flex-none accent-chosen"
          onChange={e => { if (!disabled) onChange(e.target.checked) }}
          type="checkbox"
        />
        {label}
      </label>
      {detail && <p className="text-ui-small text-ink-600" id={`${id}-detail`}>{detail}</p>}
      {disabled && <p className="text-ui-small text-ink-600" id={`${id}-why`}>{disabled}</p>}
    </div>
  )
}

export function SelectBox<Id extends string>({ label, options, value, onChange, disabled }: SelectBoxProps<Id>) {
  const id = useId()
  return (
    <span className="inline-flex flex-col gap-1 text-ui">
      <span className="inline-flex items-center gap-2">
        <label htmlFor={id}>{label}</label>
        {disabled ? (
          // Shown as text: a disabled list box cannot be reached by keyboard, nor its reason.
          <input aria-describedby={`${id}-why`} className="ui-focus h-ui-control rounded-ui border border-line bg-panel px-ui-field-x text-ink-600" id={id} readOnly value={chosenWord(options, value)} />
        ) : (
          <select
            className="ui-focus h-ui-control rounded-ui border border-control bg-bg px-ui-field-x text-text"
            id={id}
            onChange={e => onChange(e.target.value as Id)}
            value={value ?? ''}
          >
            <Options options={options} value={value} />
          </select>
        )}
      </span>
      {disabled && <span className="text-ui-small text-ink-600" id={`${id}-why`}>{disabled}</span>}
    </span>
  )
}

const GONE = 'Not in the list any more'

/** The word of the chosen entry, for a list box nobody can change now. */
export function chosenWord(options: readonly Option[], value: string | null) {
  return options.find(o => o.id === value)?.label ?? (value ? GONE : 'No value')
}

/** The entries of a list box. An empty or unknown value says so and is never shown as the first choice. */
export function Options({ options, value }: { options: readonly Option[]; value: string | null }) {
  return (
    <>
      {!options.some(o => o.id === value) && <option disabled value={value ?? ''}>{value ? `${GONE}. Choose again.` : 'Choose'}</option>}
      {options.map(o => (
        <option disabled={!!o.disabled} key={o.id} value={o.id}>{o.disabled ? `${o.label}: ${o.disabled}` : o.label}</option>
      ))}
    </>
  )
}
