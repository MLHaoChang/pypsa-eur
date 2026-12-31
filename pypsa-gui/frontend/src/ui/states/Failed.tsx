// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { TriangleAlert } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import { Button, MainButton, TextLink } from '../Button'
import { Heading } from '../Heading'
import type { FailedProps } from '../contracts'
import { StageList } from './StageList'

export function Failed({ title, cause, details, fix, others, kept, stages, toInput }: FailedProps) {
  return (
    <section className="grid gap-ui-field-x text-ui text-text">
      <div className="grid gap-ui-tag-y" role="alert">
        <div className="flex items-center gap-2">
          <TriangleAlert aria-hidden="true" className="size-4 shrink-0 text-failed" />
          <Heading level={2} text={title} />
        </div>
        <p className="min-w-0 wrap-anywhere">{cause}</p>
      </div>
      {(fix || !!others?.length || toInput) && <div className="flex flex-wrap items-start gap-2">
        {fix && <MainButton {...fix} />}
        {others?.map(action => <Button key={action.label} {...action} />)}
        {toInput && <TextLink {...toInput} />}
      </div>}
      {kept && <p className="wrap-anywhere text-ink-700">{kept}</p>}
      {details && <details>
        <summary className="ui-focus cursor-pointer font-semibold">{words.details}</summary>
        <p className="mt-2 whitespace-pre-wrap wrap-anywhere text-ink-700">{details}</p>
      </details>}
      {!!stages?.length && <StageList stages={stages} />}
    </section>
  )
}
