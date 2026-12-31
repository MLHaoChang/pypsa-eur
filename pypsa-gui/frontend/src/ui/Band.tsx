// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { MainButton, TextLink } from './Button'
import type { BandKind, BandProps } from './contracts'

const TONE: Record<BandKind, string> = {
  outOfDate: 'bg-attention-tint text-attention',
  viewOnly: 'bg-plain-tint text-ink-700',
  openedFrom: 'bg-chosen-tint text-chosen',
}

/**
 * One line across the page about the whole page. The frame keeps the live region
 * it appears in: a region that arrives together with its text is often not read.
 */
export function Band({ kind, text, main, action }: BandProps) {
  return (
    <div className={`flex flex-wrap items-center gap-4 px-8 py-2 text-ui font-semibold ${TONE[kind]}`}>
      <p>{text}</p>
      {main && <MainButton {...main} />}
      {action && <TextLink {...action} />}
    </div>
  )
}
