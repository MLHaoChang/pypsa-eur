import { afterEach, describe, expect, it, vi } from 'vitest'
import toast from 'react-hot-toast'
import client from './client'
import { projectsApi } from './projects'
import { appLog } from '../store/simulationStore'

vi.mock('react-hot-toast', () => ({ default: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }))
vi.mock('../store/simulationStore', async original => ({ ...(await original<object>()), appLog: vi.fn() }))

const post = vi.spyOn(client, 'post')
const saved = { saved: 'Copy', path: '/x', ts_columns_saved: 0, bus_count: 1, snapshot_count: 1 }
const notice = 'Copy was saved, but the side files were not copied.'

afterEach(() => vi.clearAllMocks())

describe('projectsApi.save: the side files notice', () => {
  it('shows the notice of the response and keeps it in the log', async () => {
    post.mockResolvedValue({ data: { ...saved, side_files_warning: notice } } as never)
    const result = await projectsApi.save('Copy')
    expect(result.saved).toBe('Copy')
    expect(toast).toHaveBeenCalledTimes(1)
    expect(toast).toHaveBeenCalledWith(notice, expect.objectContaining({ duration: 10000 }))
    expect(appLog).toHaveBeenCalledWith('WARN', notice)
  })

  it('shows nothing when the response has no notice', async () => {
    post.mockResolvedValue({ data: saved } as never)
    await projectsApi.save('Copy')
    expect(toast).not.toHaveBeenCalled()
    expect(appLog).not.toHaveBeenCalled()
  })
})
