// The one empty state of the three canvases (ui-cohesion CV3, expert-catalogue
// spec §5.1): what is missing as the title, one sentence, one action, centred
// over the canvas in the same card (`EmptyState`). The SLD, the map and the 3D
// view each keep their own words; the layout and the pattern are this one.
import type { ReactNode } from 'react'
import EmptyState, { type EmptyStateAction } from './EmptyState'

export default function CanvasEmptyState({ title, children, action, testId, actionTestId, overlay = true }: {
  /** What is missing: "No buses yet". */
  title: string
  /** One sentence: the reason or the next step. A status line may follow it. */
  children: ReactNode
  /** The one next step. */
  action?: EmptyStateAction
  testId?: string
  actionTestId?: string
  /** Over a live canvas (absolute, the canvas stays clickable around it), or filling a view that has no canvas yet. */
  overlay?: boolean
}) {
  return (
    <div data-canvas-empty
      className={overlay
        ? 'pointer-events-none absolute inset-0 z-[900] flex items-center justify-center p-4'
        : 'flex h-full items-center justify-center p-4'}>
      <div className="pointer-events-auto w-[min(26rem,calc(100%-2rem))] shadow-lg rounded-card">
        <EmptyState title={title} action={action} testId={testId} actionTestId={actionTestId}>{children}</EmptyState>
      </div>
    </div>
  )
}
