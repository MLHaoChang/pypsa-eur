// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { PanelTop } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import type { SmallWindowProps } from '../contracts'

export function SmallWindow({ steps, children }: SmallWindowProps) {
  return (
    <div className="grid min-w-0 gap-ui-field-x text-ui text-text">
      <p aria-label={words.smallWindow} className="flex items-center gap-2 text-ink-700" role="status">
        <PanelTop aria-hidden="true" className="size-4 shrink-0" />
        <span>{words.smallWindow}. {words.smallWindowHelp}</span>
      </p>
      {steps}
      <div className="min-w-0">{children}</div>
    </div>
  )
}
