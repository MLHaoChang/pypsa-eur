// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useRef, useState, type KeyboardEvent } from 'react'
import { TextLink } from './Button'
import type { WhyProps } from './contracts'

/** "Why?": what a value changes, and what happens when it is left as it is. */
export function Why({ of, text, leftAsIs, onAsk }: WhyProps) {
  const [open, setOpen] = useState(false)
  const boxId = useId()
  const opener = useRef<HTMLButtonElement>(null)
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || !open) return
    e.stopPropagation() // closes this box only, not the dialog around it
    setOpen(false)
    opener.current?.focus()
  }
  return (
    <span onKeyDown={onKeyDown}>
      <button
        aria-controls={open ? boxId : undefined}
        aria-expanded={open}
        aria-label={`Why? ${of}`}
        className="ui-focus min-h-6 min-w-6 cursor-pointer text-ui-small text-ink-600 underline underline-offset-3"
        onClick={() => setOpen(!open)}
        ref={opener}
        type="button"
      >
        Why?
      </button>
      {open && (
        <span className="mt-2 block rounded-ui bg-chosen-tint px-4 py-3 text-ui font-normal text-text" id={boxId}>
          <span className="block">{text}</span>
          {leftAsIs && <span className="mt-1 block">Left as it is: {leftAsIs}</span>}
          {onAsk && <TextLink ariaLabel={`Ask the assistant about ${of}`} label="Ask the assistant" onClick={onAsk} />}
        </span>
      )}
    </span>
  )
}
