// The power-quality read says "busy" in its card, never in a pop-up; another failure keeps the pop-up.
import { beforeEach, expect, it, vi } from 'vitest'

const get = vi.hoisted(() => vi.fn())
const error = vi.hoisted(() => vi.fn())
vi.mock('./client', async () => ({ ...(await vi.importActual<object>('./client')), default: { get } }))
vi.mock('react-hot-toast', () => ({ default: { error } }))
import { powerQualityApi } from './studyChain'

const refusal = (kind: string) =>
  Object.assign(new Error('x'), { response: { status: 409, data: { detail: { error_kind: kind, message: `${kind} words` } } } })
beforeEach(() => { error.mockReset() })

it.each([['network_busy', 0], ['pq_check_refused', 1]])('%s gives %i pop-ups', async (kind, n) => {
  get.mockRejectedValue(refusal(kind))
  await expect(powerQualityApi.get('Site A')).rejects.toThrow()
  expect(error).toHaveBeenCalledTimes(n)
})
