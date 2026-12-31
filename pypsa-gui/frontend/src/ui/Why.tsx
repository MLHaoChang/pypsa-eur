// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { WhyProps } from './contracts'

const LINK = 'ui-focus min-h-ui-control cursor-pointer text-ui-small underline underline-offset-3'

/** The opener and its box apart, for a part that shows the box across its full width (Field). */
export function useWhy(why: WhyProps | undefined): { opener: ReactNode; box: ReactNode } {
  const [open, setOpen] = useState(false)
  const boxId = useId()
  const opener = useRef<HTMLButtonElement>(null)
  const box = useRef<HTMLDivElement>(null)

  // Escape closes this box only. On `window`, because a dialog around it
  // listens on `document` in the capture phase and would close itself first.
  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      const at = document.activeElement
      if (e.key !== 'Escape' || !(opener.current === at || box.current?.contains(at))) return
      e.stopPropagation()
      setOpen(false)
      opener.current?.focus()
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => window.removeEventListener('keydown', onKeyDown, true)
  }, [open])

  if (!why) return { opener: null, box: null }
  return {
    opener: (
      <button
        aria-controls={open ? boxId : undefined}
        aria-expanded={open}
        aria-label={`Why? ${why.of}`}
        className={`${LINK} text-ink-600`}
        onClick={() => setOpen(!open)}
        ref={opener}
        type="button"
      >
        Why?
      </button>
    ),
    box: open && (
      <div className="my-2 rounded-ui bg-chosen-tint px-4 py-3 text-ui text-text" id={boxId} ref={box}>
        <p>{why.text}</p>
        {why.leftAsIs && <p className="text-ink-600">Left as it is: {why.leftAsIs}</p>}
        {why.onAsk && (
          <button aria-label={`Ask the assistant about ${why.of}`} className={`${LINK} font-semibold`} onClick={why.onAsk} type="button">
            Ask the assistant
          </button>
        )}
      </div>
    ),
  }
}

/** "Why?": what a value changes, and what happens when it is left as it is. */
export function Why(props: WhyProps) {
  const { opener, box } = useWhy(props)
  return <div>{opener}{box}</div>
}
