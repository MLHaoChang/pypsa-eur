// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { CircleDot } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import { Button } from '../Button'
import { Heading } from '../Heading'
import type { PartlyFinishedProps } from '../contracts'

export function PartlyFinished({ finished, open, cause, action }: PartlyFinishedProps) {
  return (
    <section className="@container grid gap-ui-field-x text-ui text-text">
      <div aria-label={words.partlyFinished} className="grid gap-ui-tag-y" role="status">
        <div className="flex items-center gap-2">
          <CircleDot aria-hidden="true" className="size-4 shrink-0 text-attention" />
          <Heading level={2} text={words.partlyFinished} />
        </div>
        <p className="wrap-anywhere">{cause}</p>
      </div>
      <div className="grid gap-ui-field-x @md:grid-cols-2">
        {([[words.finished, finished], [words.stillOpen, open]] as const).map(([label, items]) =>
          items.length > 0 && <div className="min-w-0 wrap-anywhere" key={label}>
            <Heading level={3} text={label} />
            <ul aria-label={label} className="list-disc ps-ui-control-x">
              {items.map((item, index) => <li key={index}>{item}</li>)}
            </ul>
          </div>,
        )}
      </div>
      {action && <div className="justify-self-start"><Button {...action} /></div>}
    </section>
  )
}
