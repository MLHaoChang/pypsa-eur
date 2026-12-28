import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createLogStream, simulationApi } from './simulation'

class FakeEventSource {
  static readonly CLOSED = 2
  static last: FakeEventSource
  readyState = 1
  onmessage: ((e: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  listeners: Record<string, (e: { data: string }) => void> = {}
  constructor() { FakeEventSource.last = this }
  addEventListener(type: string, cb: (e: { data: string }) => void) { this.listeners[type] = cb }
  close() { this.readyState = FakeEventSource.CLOSED }
}

beforeEach(() => { vi.stubGlobal('EventSource', FakeEventSource) })
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('createLogStream', () => {
  it('stops for good on `closed`, without an outcome or an error', async () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(1_000)
    const status = vi.spyOn(simulationApi, 'getStatus').mockResolvedValue({ running: false } as never)
    const [line, done, error, closed] = [vi.fn(), vi.fn(), vi.fn(), vi.fn()]
    createLogStream(line, done, error, closed)
    const es = FakeEventSource.last
    es.onmessage?.({ data: 'one' })

    es.listeners.closed({ data: '{}' })
    now.mockReturnValue(1_000 + 60_000)
    es.onerror?.()
    await Promise.resolve()

    expect(line).toHaveBeenCalledWith('one')
    expect(es.readyState).toBe(FakeEventSource.CLOSED)
    expect(closed).toHaveBeenCalledTimes(1)
    expect(done).not.toHaveBeenCalled()
    expect(error).not.toHaveBeenCalled()
    expect(status).not.toHaveBeenCalled()
  })

  it('ignores a status check that answers after `closed`', async () => {
    const now = vi.spyOn(Date, 'now').mockReturnValue(1_000)
    let answer!: (s: never) => void
    vi.spyOn(simulationApi, 'getStatus').mockReturnValue(new Promise((r) => { answer = r }))
    const error = vi.fn()
    createLogStream(vi.fn(), vi.fn(), error)
    const es = FakeEventSource.last
    now.mockReturnValue(1_000 + 60_000)
    es.onerror?.()

    es.listeners.closed({ data: '{}' })
    answer({ running: false } as never)
    await new Promise((r) => setTimeout(r, 0))

    expect(error).not.toHaveBeenCalled()
  })
})
