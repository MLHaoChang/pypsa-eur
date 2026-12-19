import { describe, it, expect, vi, beforeEach } from 'vitest'

const post = vi.fn()
vi.mock('./client', () => ({ default: { post: (...a: unknown[]) => post(...a) } }))

import { marketPricesApi } from './marketPrices'

describe('marketPricesApi.fetchDayAhead', () => {
  beforeEach(() => { post.mockReset(); post.mockResolvedValue({ data: {} }) })

  it('carries native only when asked for', async () => {
    await marketPricesApi.fetchDayAhead('Demo', 'DE-LU', 2024)
    await marketPricesApi.fetchDayAhead('Demo', 'DE-LU', 2024, false)
    await marketPricesApi.fetchDayAhead('Demo', 'DE-LU', 2025, true)
    expect(post.mock.calls[0][1]).toEqual({ zone: 'DE-LU', year: 2024 })
    expect(post.mock.calls[1][1]).toEqual({ zone: 'DE-LU', year: 2024 })
    expect(post.mock.calls[2][1]).toEqual({ zone: 'DE-LU', year: 2025, native: true })
  })
})

describe('marketPricesApi.uploadCaisoOasis', () => {
  beforeEach(() => { post.mockReset(); post.mockResolvedValue({ data: {} }) })

  it('posts the file as the raw body with market, node and date as query parameters', async () => {
    const file = new Blob(['x'])
    await marketPricesApi.uploadCaisoOasis('Demo', 'DAM', 'TH_NP15_GEN-APND', file, '2026-12-01')
    await marketPricesApi.uploadCaisoOasis('Demo', 'RTM', 'N1', file)
    expect(post.mock.calls[0][0]).toBe('/projects/Demo/market-prices/caiso-oasis')
    expect(post.mock.calls[0][1]).toBe(file)
    expect(post.mock.calls[0][2].params).toEqual({ market: 'DAM', node: 'TH_NP15_GEN-APND', fetched: '2026-12-01' })
    expect(post.mock.calls[0][2].headers['Content-Type']).toBe('application/octet-stream')
    expect(post.mock.calls[1][2].params).toEqual({ market: 'RTM', node: 'N1' })
  })
})
