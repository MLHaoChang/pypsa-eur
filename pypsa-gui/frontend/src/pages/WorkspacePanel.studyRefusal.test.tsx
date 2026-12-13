// template-e2e 59 item 3 review: the Workspace page's "branched from" link
// switches projects; a running study's refusal used to be dropped. It now
// toasts the study sentence through the shared helper, with "Abort and switch".
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { projectsApi } from '../api/projects'
import { useUIStore } from '../store/uiStore'
import { WRITABLE } from '../utils/lockState'

const switchToProject = vi.fn()
vi.mock('../utils/projectActions', async (orig) => ({
  ...(await orig<typeof import('../utils/projectActions')>()),
  switchToProject: (...a: unknown[]) => switchToProject(...a),
}))
const toastBusyStudy = vi.fn()
vi.mock('../utils/studySwitchToast', () => ({ toastBusyStudy: (...a: unknown[]) => toastBusyStudy(...a) }))
vi.mock('../api/projects')
vi.mock('../auth/AuthProvider', () => ({ useAuth: () => ({ user: { email: 'solo@example.com', role: null } }) }))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))
const WorkspacePanel = (await import('./WorkspacePanel')).default

beforeEach(() => {
  vi.mocked(projectsApi.list).mockResolvedValue([
    { name: 'base', parent_project: null, created_at: '2026-01-01T00:00:00' },
    { name: 'child', parent_project: 'base', created_at: '2026-01-02T00:00:00' },
  ] as never)
  useUIStore.setState({ currentProject: 'child', recents: [] })
  useUIStore.getState().setLockState(WRITABLE)
})

describe('WorkspacePanel switch during a study', () => {
  it('hands the refusal to toastBusyStudy, whose retry is the same open', async () => {
    const BUSY = { status: 'busy-study', label: 'a margin-loop study',
      message: 'A margin-loop study is running on “child”. Wait for it to finish, or abort it, then switch.' }
    switchToProject.mockResolvedValueOnce(BUSY).mockResolvedValueOnce({ status: 'switched' })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter><WorkspacePanel /></MemoryRouter>
      </QueryClientProvider>,
    )
    await userEvent.click(await screen.findByText(/branched from base/))
    expect(toastBusyStudy).toHaveBeenCalledWith(BUSY, expect.any(Function))
    await (toastBusyStudy.mock.calls[0][1] as () => Promise<void>)()
    expect(switchToProject).toHaveBeenLastCalledWith('base', expect.anything())
    expect(switchToProject).toHaveBeenCalledTimes(2)
  })
})
