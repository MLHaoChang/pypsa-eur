// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { StatusKind, StatusWordProps } from './contracts'

const TONE: Record<StatusKind, string> = {
  passed: 'bg-passed-tint text-passed',
  attention: 'bg-attention-tint text-attention',
  failed: 'bg-failed-tint text-failed',
  new: 'border border-passed text-passed',
  outOfDate: 'bg-attention-tint text-attention',
  neutral: 'bg-plain-tint text-ink-700',
}

/** A state in a word. The colour only repeats it. */
export function StatusWord({ kind, word }: StatusWordProps) {
  return (
    <span className={`inline-block rounded-ui px-ui-tag-x py-ui-tag-y text-ui-small font-semibold ${TONE[kind]}`}>
      {word}
    </span>
  )
}
