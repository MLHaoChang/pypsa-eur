import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import toast, { Toaster } from 'react-hot-toast'
import { afterEach, describe, expect, it, vi } from 'vitest'
import client from './client'
import { projectsApi } from './projects'
import { appLog } from '../store/simulationStore'

vi.mock('../store/simulationStore', async original => ({ ...(await original<object>()), appLog: vi.fn() }))

const post = vi.spyOn(client, 'post')
const saved = { saved: 'Copy', path: '/x', ts_columns_saved: 0, bus_count: 1, snapshot_count: 1 }
const notice = '“Copy” was saved, but without the chat.'

afterEach(() => {
  act(() => toast.remove())
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('projectsApi.save: the notice of an incomplete copy', () => {
  it('stays until it is closed and is kept in the log', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<Toaster />)
    post.mockResolvedValue({ data: { ...saved, side_files_warning: notice } } as never)
    await act(async () => { expect((await projectsApi.save('Copy')).saved).toBe('Copy') })
    expect(appLog).toHaveBeenCalledWith('WARN', notice)
    act(() => { vi.advanceTimersByTime(10 * 60_000) })
    expect(screen.getByRole('alert').textContent).toContain(notice)

    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(screen.getByRole('button', { name: 'Close' }))
    act(() => { vi.advanceTimersByTime(5_000) })
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows the notice about the grid study beside it when a save has both', async () => {
    render(<Toaster />)
    const study = 'The grid study was not copied: a grid study is running.'
    post.mockResolvedValue({ data: { ...saved, side_files_warning: notice, grid_study_warning: study } } as never)
    await act(async () => { await projectsApi.save('Copy') })
    expect(screen.getByRole('alert').textContent).toContain(notice)
    expect(screen.getByText(study)).toBeTruthy()
  })

  it('shows nothing when the response has no notice', async () => {
    render(<Toaster />)
    post.mockResolvedValue({ data: saved } as never)
    await act(async () => { await projectsApi.save('Copy') })
    expect(screen.queryByRole('alert')).toBeNull()
    expect(appLog).not.toHaveBeenCalled()
  })
})
