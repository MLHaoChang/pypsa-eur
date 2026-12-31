// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { HeadingProps } from './contracts'
import { StatusWord } from './StatusWord'
import { useWhy } from './Why'

const SIZE = {
  1: 'text-ui-h1 leading-tight font-semibold tracking-tight',
  2: 'text-ui-h2 font-semibold',
  3: 'text-ui-h3 font-semibold',
}

export function Heading({ text, level, subtitle, status, why, aside, id }: HeadingProps) {
  const { opener, box } = useWhy(why && { ...why, of: text })
  const Tag = `h${level}` as const
  return (
    <div className="text-text">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
          <Tag className={SIZE[level]} id={id}>{text}</Tag>
          {status && <StatusWord {...status} />}
          {opener}
        </div>
        {aside}
      </div>
      {subtitle && <p className="text-ui text-ink-600">{subtitle}</p>}
      {box}
    </div>
  )
}
