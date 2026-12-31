// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId } from 'react'
import { ChevronRight } from 'lucide-react'
import type { ListRowProps } from './contracts'
import { Shown } from './Shown'
import { StatusWord } from './StatusWord'

/** A row that leads somewhere: a project, a unit, a series. */
export function ListRow({ title, detail, value, status, picture, current, onOpen, disabled }: ListRowProps) {
  const id = useId()
  return (
    <div className="border-b border-line text-ui text-text">
      <button
        aria-current={current ? 'true' : undefined}
        aria-describedby={disabled ? id : undefined}
        aria-disabled={disabled ? true : undefined}
        className={`ui-focus flex min-h-ui-row w-full cursor-pointer items-center gap-4 text-left aria-disabled:cursor-not-allowed aria-disabled:text-off ${current ? 'bg-plain-tint px-2' : ''}`}
        onClick={() => { if (!disabled) onOpen() }}
        type="button"
      >
        {picture && <span className="w-20 flex-none">{picture}</span>}
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">{title}</span>{' '}
          {detail && <span className="block text-ui-small text-ink-600">{detail}</span>}
        </span>{' '}
        {value && <span><Shown {...value} /></span>}{' '}
        {status && <StatusWord {...status} />}
        <ChevronRight aria-hidden className="size-4 flex-none" />
      </button>
      {disabled && <p className="pb-2 text-ui-small text-ink-600" id={id}>{disabled}</p>}
    </div>
  )
}
