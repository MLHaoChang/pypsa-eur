// A read the app sends by itself while something else holds the project for a moment (409 `network_busy`): it is
// tried again without a message; only then does the card say so in place, over any earlier values.
import { useRef, type ReactNode } from 'react'
import { errorKind } from '../api/profiles'
import { StateAction } from './ResultState'

export const BUSY_REASON = 'Could not be read, because the project is busy, for example with a save or an optimisation.'
/** The shortest wait before each new try, in ms; up to a quarter is added at random, so the reads of one page
 *  do not all come back at once. The browser waits, so no server thread does. */
export const BUSY_DELAYS_MS = [300, 800, 2000]

export function isNetworkBusy(e: unknown): boolean {
  return (e as { response?: { status?: number } } | null)?.response?.status === 409 && errorKind(e) === 'network_busy'
}

/** The `useQuery` options of such a read. `other`: the new tries after any other error. */
export const busyRetry = (other = 0) => ({
  retry: (n: number, e: unknown) => n < (isNetworkBusy(e) ? BUSY_DELAYS_MS.length : other),
  retryDelay: (n: number, e: unknown) => (isNetworkBusy(e) ? BUSY_DELAYS_MS[n] * (1 + Math.random() / 4) : 1000),
})

interface BusyQuery { data?: unknown; error: unknown; isError: boolean; isFetching: boolean; refetch: () => unknown }

/** A card's body with the busy note above it. Without earlier values the note stands alone: an empty body would
 *  read as a result. The focus moves to the body on "Try again", since the button goes away. */
export function BusyRead({ card, q, children }: { card: string; q: BusyQuery; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const busy = q.isError && isNetworkBusy(q.error)
  return (
    <div ref={box} tabIndex={-1} className="flex flex-col outline-none">
      <p role="status" className="text-[12px] leading-snug text-muted">{busy ? BUSY_REASON : ''}</p>
      {busy && (
        <div className="mb-2 mt-1.5 flex">
          <StateAction action={{ label: 'Try again', ariaLabel: `Try again: ${card}`, disabled: q.isFetching,
            onClick: () => { box.current?.focus({ preventScroll: true }); void q.refetch() } }} />
        </div>
      )}
      {(!busy || q.data !== undefined) && <div className="flex flex-col gap-2">{children}</div>}
    </div>
  )
}
