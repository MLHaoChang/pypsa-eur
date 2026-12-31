// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { SourceKind, SourceMarkProps } from './contracts'

export const SOURCE_WORDS: Record<SourceKind, string> = {
  yours: 'Yours',
  source: 'Source',
  template: 'Template',
  gridCode: 'Grid code',
  assumed: 'Assumed',
  calculated: 'Calculated',
}

const TONE: Partial<Record<SourceKind, string>> = {
  assumed: 'font-semibold text-attention',
  yours: 'font-semibold text-chosen',
}

/** Where a value comes from. A button that opens the value's page (TEMPLATE-LINK-1). */
export function SourceMark({ kind, of, onOpen }: SourceMarkProps) {
  const look = `text-ui-small whitespace-nowrap ${TONE[kind] ?? 'text-ink-600'}`
  const word = SOURCE_WORDS[kind]
  if (!onOpen) return <span className={look}>{word}</span>
  return (
    <button
      aria-label={`${word}: where ${of} comes from`}
      className={`ui-focus min-h-ui-control cursor-pointer underline underline-offset-3 ${look}`}
      onClick={onOpen}
      type="button"
    >
      {word}
    </button>
  )
}
