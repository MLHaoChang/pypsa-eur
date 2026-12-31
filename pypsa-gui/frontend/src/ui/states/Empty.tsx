// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Circle } from 'lucide-react'
import { Button } from '../Button'
import type { EmptyProps } from '../contracts'

export function Empty({ text, action, second }: EmptyProps) {
  return (
    <section className="grid gap-ui-field-x text-ui text-text">
      <p className="flex items-center gap-2 font-semibold" role="status">
        <Circle aria-hidden="true" className="size-ui-small shrink-0 text-ink-600" />{text}
      </p>
      {(action || second) && <div className="flex flex-wrap items-start gap-2">
        {action && <Button {...action} />}
        {second && <Button {...second} />}
      </div>}
    </section>
  )
}
