// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Circle, CircleAlert, LoaderCircle } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import { Button } from '../Button'
import type { LoadingProps } from '../contracts'

const SHAPE = {
  rows: 'grid gap-ui-tag-y',
  cards: 'grid grid-cols-2 gap-ui-field-x',
  chart: 'grid h-ui-row grid-cols-4 items-end gap-ui-tag-x',
  form: 'grid grid-cols-2 gap-ui-tag-y',
}
const BARS = {
  rows: ['h-ui-control', 'h-ui-control', 'h-ui-control'],
  cards: ['h-ui-row', 'h-ui-row'],
  chart: ['h-1/4', 'h-3/4', 'h-1/2', 'h-full'],
  form: ['h-ui-control', 'h-ui-control', 'h-ui-control', 'h-ui-control'],
}

export function Loading(props: LoadingProps) {
  if (props.state === 'loading') {
    const shape = props.shape ?? 'rows'
    const label = `${words.loading} ${props.what}`
    return (
      <div className="grid gap-ui-field-x text-ui text-text">
        <p className="flex items-center gap-2 font-semibold" role="status">
          <LoaderCircle aria-hidden="true" className="size-4 shrink-0 motion-safe:animate-spin" />{label}
        </p>
        <section aria-busy="true" aria-label={label}>
          <div aria-hidden="true" className={`${SHAPE[shape]} motion-safe:animate-pulse`} data-placeholder={shape}>
            {BARS[shape].map((height, index) => <span className={`${height} rounded-ui bg-plain-tint`} key={index} />)}
          </div>
        </section>
      </div>
    )
  }
  const unreadable = props.state === 'unreadable'
  const sign = unreadable ? <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-attention" />
    : <Circle aria-hidden="true" className="size-4 shrink-0 text-ink-600" />
  return (
    <div className="grid justify-items-start gap-ui-field-x text-ui text-text">
      <div className="flex items-start gap-2" role="status">
        {sign}
        <div className="min-w-0 wrap-anywhere">
          <p className="font-semibold">{props.what}</p>
          <p>{unreadable ? words.unreadable : words.notRun}</p>
        </div>
      </div>
      {props.state === 'unreadable' ? <Button label={words.retry} onClick={props.onRetry} />
        : props.action && <Button {...props.action} />}
    </div>
  )
}
