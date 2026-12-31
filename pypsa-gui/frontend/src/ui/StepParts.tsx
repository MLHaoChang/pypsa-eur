// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId } from 'react'
import { AssistantSign } from './AssistantSign'
import { Button, MainButton, TextLink } from './Button'
import { ClosedRow } from './ClosedRow'
import type { AskLinksProps, ExpertValuesProps, NeededLineProps, StepEndProps } from './contracts'

/** More names than this make the line longer than the values themselves. */
const NAMES = 5

export function NeededLine({ needed, onGo, onUseDefaults }: NeededLineProps) {
  if (!needed.length) {
    return <p className="text-ui font-semibold text-chosen">Nothing is needed from you here.{onUseDefaults && ' All values have defaults you can change.'}</p>
  }
  return (
    <div className="flex flex-wrap items-center gap-x-5 text-ui">
      <p className="font-semibold text-chosen">
        {needed.length === 1 ? '1 value' : `${needed.length} values`} needed from you:{' '}
        {needed.slice(0, NAMES).map((name, i) => (
          <span key={name}>
            {i > 0 && ', '}
            {onGo
              ? <button className="ui-focus min-h-ui-control cursor-pointer underline underline-offset-3" onClick={() => onGo(name)} type="button">{name}</button>
              : name}
          </span>
        ))}
        {needed.length > NAMES && ` and ${needed.length - NAMES} more`}.{onUseDefaults && ' The rest has defaults.'}
      </p>
      {onUseDefaults && <TextLink label="Use the defaults and go on" onClick={onUseDefaults} />}
    </div>
  )
}

export function ExpertValues({ count, assumed, fault, open, onToggle, children }: ExpertValuesProps) {
  if (!count) return null
  return (
    <ClosedRow
      fault={fault}
      onToggle={onToggle}
      open={open}
      quiet
      summary={open ? undefined : 'See them'}
      title={`${count === 1 ? '1 expert value' : `${count} expert values`}, set for you${assumed ? `, ${assumed} assumed` : ''}`}
    >
      {children}
    </ClosedRow>
  )
}

export function StepEnd({ back, next }: StepEndProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 py-8">
      {back ? <Button {...back} /> : <span />}
      <MainButton {...next} />
    </div>
  )
}

export function AskLinks({ questions, onAsk, disabled }: AskLinksProps) {
  const id = useId()
  if (!questions.length) return null
  return (
    <div aria-describedby={disabled ? id : undefined} aria-label="Ask the assistant" className="flex flex-wrap items-center gap-x-6 text-ui" role="group">
      <AssistantSign />
      {questions.map(q => (
        <button
          aria-describedby={disabled ? id : undefined}
          aria-disabled={disabled ? true : undefined}
          className="ui-focus min-h-ui-control cursor-pointer text-left underline underline-offset-3 aria-disabled:cursor-not-allowed aria-disabled:text-off aria-disabled:no-underline"
          key={q}
          onClick={() => { if (!disabled) onAsk(q) }}
          type="button"
        >
          {q}
        </button>
      ))}
      {disabled && <p className="text-ui-small text-ink-600" id={id}>{disabled}</p>}
    </div>
  )
}
