import { beforeEach, expect, it, vi } from 'vitest'

const toast = vi.fn()
vi.mock('react-hot-toast', () => ({ default: Object.assign((...a: unknown[]) => toast(...a), { error: vi.fn(), success: vi.fn() }) }))
const post = vi.fn()
vi.mock('./client', () => ({ default: { post: (...a: unknown[]) => post(...a) }, formatApiDetail: String }))

const { projectsApi } = await import('./projects')
const saved = { saved: 'copy', path: '', ts_columns_saved: 0, bus_count: 1, snapshot_count: 1 }

beforeEach(() => { toast.mockClear(); post.mockReset() })

it('says why a copy has no grid study, and the save still succeeds', async () => {
  const why = 'The grid study was not copied: a grid study is running.'
  post.mockResolvedValue({ data: { ...saved, grid_study_warning: why } })
  await expect(projectsApi.save('copy', false, true, undefined, true)).resolves.toMatchObject({ saved: 'copy' })
  expect(toast.mock.calls.map(c => c[0])).toEqual([why])
})

it('says nothing when the study was copied or there is none', async () => {
  post.mockResolvedValue({ data: saved })
  await projectsApi.save('copy')
  expect(toast).not.toHaveBeenCalled()
})
