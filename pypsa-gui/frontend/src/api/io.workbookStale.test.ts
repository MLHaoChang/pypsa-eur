// Reports 09 (GK B B3): the results-workbook refusal that `stored=true` lifts (the route's `stored_export`)
// is a WorkbookStaleError; every other refusal stays a plain Error with the route's sentence; `stored`
// reaches the route as stored=true.
import { afterEach, describe, expect, it, vi } from 'vitest'
import client from './client'
import { WorkbookStaleError, ioApi } from './io'

vi.mock('./client', () => ({ default: { get: vi.fn() } }))

const refusal = (detail: object) => ({
  response: { status: 409, data: new Blob([JSON.stringify({ detail })], { type: 'application/json' }) },
})

afterEach(() => vi.clearAllMocks())

describe('ioApi.exportResultsWorkbook', () => {
  it('a refusal marked stored_export is a WorkbookStaleError with the route sentence', async () => {
    vi.mocked(client.get).mockRejectedValueOnce(refusal({
      error_kind: 'results_workbook_stale', message: 'Out of date: x.', stored_export: true }))
    const err = await ioApi.exportResultsWorkbook([], false).catch(e => e)
    expect(err).toBeInstanceOf(WorkbookStaleError)
    expect(err.message).toBe('Out of date: x.')
  })

  it('a stale refusal without stored_export stays a plain Error', async () => {
    vi.mocked(client.get).mockRejectedValueOnce(refusal({
      error_kind: 'results_workbook_stale', message: 'A solve is running; export once it finishes.' }))
    const err = await ioApi.exportResultsWorkbook([], false).catch(e => e)
    expect(err).not.toBeInstanceOf(WorkbookStaleError)
    expect(err).toBeInstanceOf(Error)
    expect(err.message).toBe('A solve is running; export once it finishes.')
  })

  it('stored sends stored=true, and only then', async () => {
    vi.mocked(client.get).mockResolvedValue({ status: 200, data: new Blob(['x']) })
    await ioApi.exportResultsWorkbook(['a'], false, true)
    expect(vi.mocked(client.get).mock.calls[0][1]?.params).toMatchObject({ views: 'a', stored: true })
    await ioApi.exportResultsWorkbook(['a'], false)
    expect(vi.mocked(client.get).mock.calls[1][1]?.params?.stored).toBeUndefined()
  })
})
