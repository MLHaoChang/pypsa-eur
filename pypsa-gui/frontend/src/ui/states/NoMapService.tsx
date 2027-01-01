// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { MapPinOff } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import { Button, TextLink } from '../Button'
import type { NoMapServiceProps } from '../contracts'

export function NoMapService({ service, onDiagram, onRetry }: NoMapServiceProps) {
  return (
    <section className="grid gap-ui-field-x text-ui text-text">
      <div className="flex items-start gap-2 wrap-anywhere" role="status">
        <MapPinOff aria-hidden="true" className="size-4 shrink-0 text-attention" />
        <div className="min-w-0">
          <p className="font-semibold">{words.mapUnavailable(service)}</p>
          <p>{words.mapAlternative}</p>
        </div>
      </div>
      {(onDiagram || onRetry) && <div className="flex flex-wrap items-start gap-2">
        {onDiagram && <TextLink label={words.openDiagram} onClick={onDiagram} />}
        {onRetry && <Button label={words.retry} onClick={onRetry} />}
      </div>}
    </section>
  )
}
