// template-e2e 59 item 3: a switch during a margin-loop study is refused,
// cause first, and the same toast line offers "Abort and switch", which stops
// the study and then switches; a stop that times out leaves the tab alone.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'

const error = vi.fn()
const dismiss = vi.fn()
vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), {
    error: (...a: unknown[]) => error(...a),
    dismiss: (...a: unknown[]) => dismiss(...a),
    loading: vi.fn(), success: vi.fn(),
  }),
}))
const stopRunningStudy = vi.fn()
vi.mock('./projectActions', () => ({ stopRunningStudy: (...a: unknown[]) => stopRunningStudy(...a) }))
const getRunningStudy = vi.fn()
vi.mock('../api/simulation', () => ({ resultsApi: { getRunningStudy: (...a: unknown[]) => getRunningStudy(...a) } }))

const { toastBusyStudy } = await import('./studySwitchToast')

const REFUSAL = {
  status: 'busy-study' as const, label: 'a margin-loop study',
  message: 'A margin-loop study is running on “A”. Wait for it to finish, or abort it, then switch.',
}

function renderToast(): void {
  const [content] = error.mock.calls[0] as [(t: { id: string }) => ReactNode]
  render(<>{content({ id: 't1' })}</>)
}

const RUNNING = { study: 'margin_loop', label: 'a margin-loop study', aborting: false, kind: null, study_id: null, running: [] }
const IDLE = { study: null, label: null, aborting: false, kind: null, study_id: null, running: [] }

beforeEach(() => {
  error.mockReset(); dismiss.mockReset(); stopRunningStudy.mockReset()
  getRunningStudy.mockReset(); getRunningStudy.mockResolvedValue(RUNNING)
})
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('toastBusyStudy', () => {
  it('shows the refusal, cause first, with one "Abort and switch" button on the same line', () => {
    toastBusyStudy(REFUSAL, vi.fn(), 'tid')
    expect(error.mock.calls[0][1]).toMatchObject({ id: 'tid' })
    renderToast()
    expect(screen.getByTestId('study-switch-refusal').textContent).toBe(`${REFUSAL.message}Abort and switch×`)
    // One action; the × only dismisses (the toast no longer times out, UX on #2674).
    expect(screen.getAllByRole('button').map(b => b.getAttribute('aria-label') ?? b.textContent))
      .toEqual(['Abort and switch', 'Dismiss'])
    expect(document.body.textContent).not.toMatch(/margin_loop|status code/)
  })

  it('"Abort and switch" stops the study, then switches', async () => {
    stopRunningStudy.mockResolvedValue({ ok: true })
    const retry = vi.fn()
    toastBusyStudy(REFUSAL, retry)
    renderToast()
    await userEvent.click(screen.getByTestId('study-switch-abort'))
    expect(stopRunningStudy).toHaveBeenCalledWith('switching')
    expect(retry).toHaveBeenCalledTimes(1)
    expect(stopRunningStudy.mock.invocationCallOrder[0]).toBeLessThan(retry.mock.invocationCallOrder[0])
  })

  it('a stop that times out does not switch, and says the study is still stopping', async () => {
    stopRunningStudy.mockResolvedValue({ ok: false, label: 'a margin-loop study',
      message: 'A margin-loop study is still stopping. Try again in a moment.' })
    const retry = vi.fn()
    toastBusyStudy(REFUSAL, retry)
    renderToast()
    await userEvent.click(screen.getByTestId('study-switch-abort'))
    expect(retry).not.toHaveBeenCalled()
    expect(error).toHaveBeenLastCalledWith('A margin-loop study is still stopping. Try again in a moment.')
  })

  it('a switch that throws after the stop shows the label, never raw text or an unhandled rejection', async () => {
    stopRunningStudy.mockResolvedValue({ ok: true })
    const retry = vi.fn().mockRejectedValue(new Error('Request failed with status code 500'))
    const { abortAndSwitch } = await import('./studySwitchToast')
    await expect(abortAndSwitch(retry, 'a margin-loop study')).resolves.toBeUndefined()
    expect(error).toHaveBeenLastCalledWith(
      'A margin-loop study was stopped, but the switch did not finish. Try again in a moment.')
  })

  it('stays until dismissed or the study stops: it polls the route, then dismisses itself', async () => {
    vi.useFakeTimers()
    toastBusyStudy(REFUSAL, vi.fn(), 'tid')
    expect(error.mock.calls[0][1]).toMatchObject({ id: 'tid', duration: Infinity })
    renderToast()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(getRunningStudy).toHaveBeenCalled()
    expect(dismiss).not.toHaveBeenCalled()
    getRunningStudy.mockResolvedValue(IDLE)
    await vi.advanceTimersByTimeAsync(3_000)
    expect(dismiss).toHaveBeenCalledWith('t1')
    const calls = getRunningStudy.mock.calls.length
    await vi.advanceTimersByTimeAsync(10_000)
    expect(getRunningStudy).toHaveBeenCalledTimes(calls)
  })

  it('the × dismisses it, and unmounting stops the poll', async () => {
    vi.useFakeTimers()
    toastBusyStudy(REFUSAL, vi.fn())
    renderToast()
    screen.getByRole('button', { name: 'Dismiss' }).click()
    expect(dismiss).toHaveBeenCalledWith('t1')
    cleanup()
    const calls = getRunningStudy.mock.calls.length
    await vi.advanceTimersByTimeAsync(20_000)
    expect(getRunningStudy).toHaveBeenCalledTimes(calls)
  })

  it('the poll is bounded', async () => {
    vi.useFakeTimers()
    toastBusyStudy(REFUSAL, vi.fn())
    renderToast()
    await vi.advanceTimersByTimeAsync(60 * 60_000)
    const calls = getRunningStudy.mock.calls.length
    expect(calls).toBeLessThanOrEqual(300)
    await vi.advanceTimersByTimeAsync(60 * 60_000)
    expect(getRunningStudy).toHaveBeenCalledTimes(calls)
    expect(dismiss).not.toHaveBeenCalled()
  })

  it("the backend's own 409 sentence (no label) stays a plain toast, as before", () => {
    toastBusyStudy({ message: 'Cannot switch projects while a frontier study is running.' }, vi.fn(), 'tid')
    expect(error).toHaveBeenCalledWith('Cannot switch projects while a frontier study is running.', { id: 'tid' })
  })
})
