// A read the app sends by itself while the project is busy: tried again, then said in the card (UX 68).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { BUSY_DELAYS_MS, BUSY_REASON, BusyRead, busyRetry, isNetworkBusy } from './BusyRead'

const refusal = (status: number, kind: string) =>
  Object.assign(new Error('x'), { response: { status, data: { detail: { error_kind: kind } } } })
const BUSY = refusal(409, 'network_busy')
const read = vi.fn()

function Card({ other }: { other?: number }) {
  const q = useQuery({ queryKey: ['x'], queryFn: read, ...busyRetry(other) })
  return (
    <BusyRead card="My card" q={q}>
      {q.data === undefined ? <p>{q.isError ? 'failed' : 'reading'}</p> : <p>{`value ${String(q.data)}`}</p>}
    </BusyRead>
  )
}
function mount(ui = <Card />, qc = new QueryClient()) {
  return { qc, ...render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>) }
}
/** `ms`, and the tick in which the query tells the card. */
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms + 5) })
const ALL = BUSY_DELAYS_MS.reduce((a, b) => a + b, 0)
const again = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Try again: My card' })

beforeEach(() => { vi.useFakeTimers(); read.mockReset(); vi.spyOn(Math, 'random').mockReturnValue(0) })
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks() })

describe('a read the app sends by itself', () => {
  it('is tried again while the project is busy, and shows its loading state meanwhile', async () => {
    read.mockRejectedValueOnce(BUSY).mockRejectedValueOnce(BUSY).mockResolvedValue(7)
    mount()
    await pass(BUSY_DELAYS_MS[0])
    expect(read).toHaveBeenCalledTimes(2)
    expect(screen.getByText('reading')).toBeTruthy()
    expect(screen.queryByText(BUSY_REASON)).toBeNull()
    await pass(BUSY_DELAYS_MS[1])
    expect(screen.getByText('value 7')).toBeTruthy()
    expect(read).toHaveBeenCalledTimes(3)
  })

  it('says it in the card after a bounded number of tries, with no result beside it', async () => {
    read.mockRejectedValue(BUSY)
    mount()
    await pass(ALL)
    expect(screen.getByRole('status').textContent).toBe(BUSY_REASON)
    expect(screen.queryByText('failed')).toBeNull()
    await pass(60_000)
    expect(read).toHaveBeenCalledTimes(BUSY_DELAYS_MS.length + 1)
  })

  it('reads again on the button and keeps the focus on the card', async () => {
    read.mockRejectedValue(BUSY)
    mount()
    await pass(ALL)
    read.mockResolvedValue(7)
    again().focus()
    fireEvent.click(again())
    await pass(0)
    expect(screen.getByText('value 7')).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe('')
    expect(document.activeElement?.contains(screen.getByText('value 7'))).toBe(true)
    expect(document.activeElement).not.toBe(document.body)
  })

  it('keeps the earlier values under the sentence, and the button is off while it reads', async () => {
    read.mockResolvedValueOnce(7).mockRejectedValue(BUSY)
    const { qc } = mount()
    await pass(0)
    void qc.invalidateQueries({ queryKey: ['x'] })
    await pass(ALL)
    expect(screen.getByRole('status').textContent).toBe(BUSY_REASON)
    expect(screen.getByText('value 7')).toBeTruthy()
    fireEvent.click(again())
    await pass(0)
    expect(again().disabled).toBe(true)
    await pass(ALL)
    expect(again().disabled).toBe(false)
  })

  it.each([[0, 1], [1, 2]])('leaves any other error to the card, with %i new tries', async (other, calls) => {
    read.mockRejectedValue(refusal(409, 'project_not_open'))
    mount(<Card other={other} />)
    await pass(60_000)
    expect(read).toHaveBeenCalledTimes(calls)
    expect(screen.getByText('failed')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('spreads the new tries by up to a quarter', () => {
    vi.spyOn(Math, 'random').mockReturnValue(1)
    expect(BUSY_DELAYS_MS.map((_, n) => busyRetry().retryDelay(n, BUSY))).toEqual([375, 1000, 2500])
    expect(busyRetry().retryDelay(0, new Error('x'))).toBe(1000)
  })

  it('is only the 409 of that kind', () => {
    expect(isNetworkBusy(BUSY)).toBe(true)
    expect(isNetworkBusy(refusal(500, 'network_busy'))).toBe(false)
    expect(isNetworkBusy(new Error('x'))).toBe(false)
    expect(isNetworkBusy(null)).toBe(false)
  })
})
