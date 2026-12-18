// The state marks the three canvases share (expert-catalogue spec §5.1): the
// needs-input triangle, a different shape from any round dot so it never reads
// by colour alone. It paints in a token, so a theme toggle repaints it.
import type { CSSProperties } from 'react'
import type { NeedsMark } from './assetStates'

/** The triangle's colour: red only when the missing value blocks a run (UX GO 7). */
export const needsColour = (blocking: boolean): string =>
  blocking ? 'var(--color-state-blocks)' : 'var(--color-state-needs)'

/** The warn triangle with its "!" (decorative: its words are in the tooltip and the legend). */
export function NeedsTriangle({ blocking, size = 11 }: { blocking: boolean; size?: number }) {
  return (
    <svg aria-hidden width={size} height={size} viewBox="0 0 12 12" style={{ flexShrink: 0, display: 'block' }}
      data-needs={blocking ? 'blocks' : 'lens'}>
      <path d="M6 1 L11.2 10.6 H0.8 Z" fill={needsColour(blocking)} stroke="var(--color-bg)" strokeWidth="0.8" strokeLinejoin="round" />
      <path d="M6 4.4 V7.2" stroke="var(--color-bg)" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="6" cy="9" r="0.75" fill="var(--color-bg)" />
    </svg>
  )
}

/** A node's triangle badge with its words as the accessible name and tooltip. */
export function NeedsBadge({ needs, size, style }: { needs: NeedsMark; size?: number; style?: CSSProperties }) {
  return (
    <span role="img" aria-label={needs.words} title={needs.words} data-testid="asset-needs"
      style={{ display: 'inline-flex', ...style }}>
      <NeedsTriangle blocking={needs.blocking} size={size} />
    </span>
  )
}

/** The Assumed dot: round, in the Assumed chip's warn tone, ringed in the canvas colour (decorative alone). */
export function AssumedDot({ size = 8 }: { size?: number }) {
  return (
    <svg aria-hidden width={size} height={size} viewBox="0 0 10 10" style={{ flexShrink: 0, display: 'block' }} data-assumed-dot="">
      <circle cx="5" cy="5" r="4.2" fill="var(--color-state-assumed)" stroke="var(--color-bg)" strokeWidth="1.2" />
    </svg>
  )
}

/** A node's Assumed dot with its words ("Assumed: Marginal cost, …") as the accessible name and tooltip. */
export function AssumedBadge({ words, size, style }: { words: string; size?: number; style?: CSSProperties }) {
  return (
    <span role="img" aria-label={words} title={words} data-testid="asset-assumed" style={{ display: 'inline-flex', ...style }}>
      <AssumedDot size={size} />
    </span>
  )
}
