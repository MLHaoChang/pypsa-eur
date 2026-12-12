// template-e2e 59 item 3 review: every switch caller that meets a running
// study shows the study's own sentence and "Abort and switch", which stops
// the study and runs the same switch again.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'

const switchToProject = vi.fn()
const stopRunningStudy = vi.fn()
vi.mock('../utils/projectActions', async (orig) => ({
  ...(await orig<typeof import('../utils/projectActions')>()),
  switchToProject: (...a: unknown[]) => switchToProject(...a),
  stopRunningStudy: (...a: unknown[]) => stopRunningStudy(...a),
}))
const toastError = vi.fn()
vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), { error: (...a: unknown[]) => toastError(...a), dismiss: vi.fn(), success: vi.fn(), loading: vi.fn() }),
}))

const { useUIStore } = await import('../store/uiStore')
const MismatchBanner = (await import('./ProjectMismatchBanner')).default
const OpeningBanner = (await import('./ProjectOpeningBanner')).default
const { retryOpen } = await import('../hooks/useProjectDeepLink')

const MESSAGE = 'A margin-loop study is running on “X”. Wait for it to finish, or abort it, then switch.'
const BUSY = { status: 'busy-study', message: MESSAGE, label: 'a margin-loop study' }
const wrap = (ui: ReactNode) => {
  const qc = new QueryClient()
  render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
  return qc
}

beforeEach(() => {
  switchToProject.mockReset(); stopRunningStudy.mockReset(); toastError.mockReset()
  stopRunningStudy.mockResolvedValue({ ok: true })
})
afterEach(() => { cleanup(); useUIStore.setState({ projectMismatch: null, openFailure: null, openingProject: null }) })

describe('ProjectMismatchBanner', () => {
  it('shows the study sentence and "Abort and switch", which stops it and switches again', async () => {
    useUIStore.setState({ currentProject: 'X', projectMismatch: { tab: 'X', backend: 'Y' } as never })
    switchToProject.mockResolvedValueOnce(BUSY).mockResolvedValueOnce({ status: 'switched' })
    wrap(<MismatchBanner />)
    await userEvent.click(screen.getByText('Switch to Y'))
    const line = await screen.findByTestId('project-mismatch-switch-error')
    expect(line.textContent).toBe(`${MESSAGE} Abort and switch`)
    await userEvent.click(screen.getByTestId('study-switch-abort'))
    await waitFor(() => expect(switchToProject).toHaveBeenCalledTimes(2))
    expect(stopRunningStudy).toHaveBeenCalledWith('switching')
  })
})

describe('the deep-link open failure strip', () => {
  it('carries the study label, and its "Abort and switch" stops the study and retries the open', async () => {
    useUIStore.setState({ openFailure: { target: 'Y', message: 'x' } })
    switchToProject.mockResolvedValueOnce(BUSY)
    const qc = new QueryClient()
    await retryOpen(qc)
    expect(useUIStore.getState().openFailure).toEqual({ target: 'Y', message: MESSAGE, study: 'a margin-loop study' })
    switchToProject.mockResolvedValueOnce({ status: 'switched' })
    wrap(<OpeningBanner />)
    expect(screen.getByTestId('project-open-failed').textContent).toContain(MESSAGE)
    await userEvent.click(screen.getByTestId('study-switch-abort'))
    await waitFor(() => expect(switchToProject).toHaveBeenCalledTimes(2))
    expect(stopRunningStudy).toHaveBeenCalledWith('switching')
    expect(useUIStore.getState().openFailure).toBeNull()
  })
})

