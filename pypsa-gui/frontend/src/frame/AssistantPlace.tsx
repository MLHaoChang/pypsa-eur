// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { TextLink } from '../ui/Button'
import { AssistantSign } from '../ui/AssistantSign'
import type { AssistantPlaceProps } from '../ui/contracts'

/**
 * The assistant's own column, so it never covers a value. Closed, its content
 * stays mounted: an answer on its way goes on. Escape does not close it, since
 * the key has a meaning in the field where the user types.
 */
export function AssistantPlace({ open, onClose, unavailable, children }: AssistantPlaceProps) {
  return (
    <aside aria-label="Assistant" className="flex w-ui-assistant flex-none flex-col border-l border-line bg-bg" hidden={!open}>
      <div className="flex min-h-ui-row flex-none items-center gap-2.5 border-b border-line px-4">
        <AssistantSign />
        <h2 className="flex-1 text-ui font-semibold">Assistant</h2>
        <TextLink ariaLabel="Close the assistant" label="Close" onClick={onClose} />
      </div>
      {unavailable && <p className="flex-none px-4 py-3 text-ui text-ink-700">{unavailable}</p>}
      <div className="flex min-h-0 flex-1 flex-col">{children}</div>
    </aside>
  )
}
