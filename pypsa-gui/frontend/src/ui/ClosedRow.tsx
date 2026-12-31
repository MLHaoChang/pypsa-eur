// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId } from 'react'
import { Minus, Plus } from 'lucide-react'
import { Assumed } from './Assumed'
import type { ClosedRowProps } from './contracts'
import { StatusWord } from './StatusWord'

/** Details behind one line that already says what matters most. */
export function ClosedRow({ title, summary, assumed, fault, quiet, open, onToggle, disabled, children }: ClosedRowProps) {
  const id = useId()
  const shown = open && !disabled
  const Sign = shown ? Minus : Plus
  return (
    // The spaces between the parts are for the spoken name; the row does not draw them.
    <div className="border-b border-line text-ui text-text">
      <h3>
        <button
          aria-controls={shown ? `${id}-content` : undefined}
          aria-describedby={[fault && `${id}-fault`, disabled && `${id}-why`].filter(Boolean).join(' ') || undefined}
          aria-disabled={disabled ? true : undefined}
          aria-expanded={shown}
          className="ui-focus flex min-h-ui-row w-full cursor-pointer flex-wrap items-center gap-x-4 text-left aria-disabled:cursor-not-allowed aria-disabled:text-off"
          onClick={() => { if (!disabled) onToggle() }}
          type="button"
        >
          <span className={quiet ? `text-ui-small ${disabled ? '' : 'text-ink-600'}` : 'text-ui-row font-semibold'}>{title}</span>{' '}
          <span className="ml-auto flex items-center gap-3 text-ink-700">
            {typeof summary === 'string' ? <span>{summary}</span> : summary && <StatusWord {...summary} />}{' '}
            <Assumed count={assumed} />
            <Sign aria-hidden className="size-4 flex-none" />
          </span>
        </button>
      </h3>
      {fault && <p className="pb-2 text-ui-small font-semibold text-failed" id={`${id}-fault`}>{fault}</p>}
      {disabled && <p className="pb-2 text-ui-small text-ink-600" id={`${id}-why`}>{disabled}</p>}
      {shown && <div className="pt-2 pb-5" id={`${id}-content`}>{children}</div>}
    </div>
  )
}
