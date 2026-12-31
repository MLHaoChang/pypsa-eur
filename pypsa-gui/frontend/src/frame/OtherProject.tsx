// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ReactNode } from 'react'
import { Button, TextLink } from '../ui/Button'
import type { OtherProjectProps } from '../ui/contracts'
import { mismatchSentence } from '../utils/projectMismatch'

function Way({ children, fault }: { children: ReactNode; fault?: string | null }) {
  return (
    <div className="flex max-w-ui-steps flex-col items-start gap-1">
      {children}
      {fault && <p className="text-ui-small font-semibold text-failed">{fault}</p>}
    </div>
  )
}

/** The project in this tab is not the one the server has open: nothing is saved until one of the two is chosen. */
export function OtherProject({ here, server, onReload, onSwitch, busy, reloadFault, switchFault, abortAndSwitch }: OtherProjectProps) {
  const wait = busy ? 'Opening the project' : undefined
  return (
    <div className="flex flex-none flex-wrap items-start gap-4 bg-attention-tint px-8 py-2 text-ui text-attention" role="alert">
      <p className="flex min-h-ui-control min-w-0 flex-1 items-center font-semibold">{mismatchSentence({ tab: here, backend: server })}</p>
      <Way fault={reloadFault}><Button disabled={wait} label={`Reload ${here}`} onClick={onReload} /></Way>
      <Way fault={switchFault}>
        <Button disabled={wait} label={`Switch to ${server}`} onClick={onSwitch} />
        {abortAndSwitch && <TextLink {...abortAndSwitch} disabled={wait ?? abortAndSwitch.disabled} />}
      </Way>
    </div>
  )
}
