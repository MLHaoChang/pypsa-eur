// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createContext, useContext, useId } from 'react'
import type { DisabledReason } from './contracts'

/** The name that joins the radio buttons of one group; null = tick boxes. */
export const GroupName = createContext<string | null>(null)

/**
 * The radio button or tick box behind a chip, a switch or a card. The browser
 * gives the arrow keys, the space bar and the spoken state; the label around it
 * draws the look and carries `ui-focus-inside`. One that cannot be used stays
 * reachable, so that its reason is heard.
 */
export function HiddenInput({ checked, onPick, onAgain, disabled, describedBy, labelledBy }: {
  checked: boolean
  onPick: () => void
  /** A radio button that is already chosen says nothing by itself when it is picked again. */
  onAgain?: () => void
  disabled?: DisabledReason
  describedBy?: string
  labelledBy?: string
}) {
  const group = useContext(GroupName)
  const alone = useId()
  return (
    <input
      aria-describedby={describedBy}
      aria-disabled={disabled ? true : undefined}
      aria-labelledby={labelledBy}
      checked={checked}
      className="sr-only"
      name={group ?? alone}
      onClick={() => { if (checked && !disabled) onAgain?.() }}
      onChange={() => { if (!disabled) onPick() }}
      type={group ? 'radio' : 'checkbox'}
    />
  )
}
