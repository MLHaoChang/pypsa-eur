// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

import { afterEach, describe, expect, it, vi } from 'vitest'
import client from './client'
import { intentComparisonApi } from './intentComparison'
import { timeBaseFidelityApi, FidelityRefusal, NOT_LINKED_KIND } from './timeBaseFidelity'

const get = vi.spyOn(client, 'get')
afterEach(() => vi.clearAllMocks())

describe('expected empty states answer 200', () => {
  it('reads a null intent comparison as "no run"', async () => {
    get.mockResolvedValueOnce({ data: null } as never)
    await expect(intentComparisonApi.get('P')).resolves.toBeNull()
  })

  it('reads the time-base not_linked body as the not-linked refusal', async () => {
    get.mockResolvedValueOnce({ data: { state: 'not_linked', error_kind: NOT_LINKED_KIND, message: 'No linked days.' } } as never)
    const err = await timeBaseFidelityApi.get('P').then(() => null, e => e)
    expect(err).toBeInstanceOf(FidelityRefusal)
    expect(err).toMatchObject({ status: 409, kind: NOT_LINKED_KIND, message: 'No linked days.' })
  })
})
