// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
// E4-27: a sizing loop draws outages for one plan until it is clearly below or
// above the goal. While it does, where it stands and how long it may take.
import type { LoopDrawingState } from '../../api/simulation'

/** What Abort does now that a stop reaches into the draws. */
export const LOOP_ABORT_TITLE =
  'Stops soon: while outages are drawn, the plan in work is dropped; a solve already running finishes first. '
  + 'Your network is not touched.'

export function timeWords(seconds: number): string {
  if (seconds < 90) return `${Math.max(1, Math.round(seconds))} s`
  const minutes = Math.round(seconds / 60)
  return minutes < 90 ? `${minutes} min` : `${(seconds / 3600).toFixed(1)} h`
}

export function LoopDrawing({ drawing, testId }: { drawing?: LoopDrawingState | null; testId: string }) {
  if (!drawing) return null
  if ('rare_runs' in drawing) {
    return (
      <span className="text-[10px] text-muted" data-testid={testId}>
        Now simulating the outages that are too rare to draw.
      </span>
    )
  }
  const n = (x: number) => x.toLocaleString('en-US')
  return (
    <span className="text-[10px] text-muted" data-testid={testId}>
      Drawing outages for this plan: {n(drawing.draws)} draws so far.{' '}
      {drawing.expected_draws != null && drawing.seconds_left != null
        && `It will probably be decided at ${n(drawing.expected_draws)}, in about ${timeWords(drawing.seconds_left)}. `}
      The most is{' '}
      {n(drawing.limit_draws)}, in about {timeWords(drawing.seconds_left_at_most)}.
    </span>
  )
}
