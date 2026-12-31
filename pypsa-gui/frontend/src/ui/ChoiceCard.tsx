// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId } from 'react'
import type { ChoiceCardProps, ChoiceCardsProps } from './contracts'
import { GroupName, HiddenInput } from './Hidden'
import { StatusWord } from './StatusWord'

/** A choice with a picture. Inside `ChoiceCards` it is chosen; without `selected` it starts something. */
export function ChoiceCard({ title, text, picture, detail, status, selected, onSelect, disabled, children }: ChoiceCardProps) {
  const id = useId()
  const describedBy = [text && `${id}-text`, detail && `${id}-detail`, status && `${id}-status`, disabled && `${id}-why`].filter(Boolean).join(' ') || undefined
  const area = `flex w-full flex-1 cursor-pointer flex-col text-left ${picture ? '' : 'justify-center'}`
  const content = (
    <>
      {picture && <span className="block overflow-hidden">{picture}</span>}
      <span className="flex flex-col items-start gap-1 p-ui-card">
        <span className={`font-semibold ${disabled ? 'text-off' : ''}`} id={`${id}-title`}>{title}</span>
        {text && <span className="text-ui-small text-ink-600" id={`${id}-text`}>{text}</span>}
        {detail && <span className="text-ui-small font-semibold" id={`${id}-detail`}>{detail}</span>}
        {status && <span id={`${id}-status`}><StatusWord {...status} /></span>}
        {disabled && <span className="text-ui-small text-ink-600" id={`${id}-why`}>{disabled}</span>}
      </span>
    </>
  )
  return (
    // The outline is a ring, so that choosing a card moves nothing.
    <div className={`relative flex flex-col overflow-hidden rounded-ui-card border bg-bg text-ui text-text has-[:focus-visible]:overflow-visible ${selected ? 'border-chosen ring-1 ring-chosen' : 'border-line'}`}>
      {selected === undefined ? (
        <button
          aria-describedby={describedBy}
          aria-disabled={disabled ? true : undefined}
          aria-labelledby={`${id}-title`}
          className={`ui-focus rounded-ui-card aria-disabled:cursor-not-allowed ${area}`}
          onClick={() => { if (!disabled) onSelect() }}
          type="button"
        >
          {content}
        </button>
      ) : (
        <label className={`ui-focus-inside rounded-ui-card has-aria-disabled:cursor-not-allowed ${area}`}>
          <HiddenInput checked={selected} describedBy={describedBy} disabled={disabled} labelledBy={`${id}-title`} onPick={onSelect} />
          {content}
        </label>
      )}
      {children && <div className="px-ui-card pb-ui-card">{children}</div>}
    </div>
  )
}

/** The group around the cards; `several` lets more than one be chosen. */
export function ChoiceCards({ label, several, starts, small, children }: ChoiceCardsProps) {
  const id = useId()
  return (
    <div aria-label={label} className="@container" role={several || starts ? 'group' : 'radiogroup'}>
      <div className={`grid gap-3 @sm:grid-cols-2 ${small ? '@lg:grid-cols-3 @4xl:grid-cols-6' : '@2xl:grid-cols-4'}`}>
        <GroupName value={several ? null : id}>{children}</GroupName>
      </div>
    </div>
  )
}
