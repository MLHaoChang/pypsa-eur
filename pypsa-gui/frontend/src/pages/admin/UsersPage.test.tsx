// accounts-onboarding 02 (TRIAGE-1201): when no email goes out, a super-admin
// gets a one-time set-password link to hand over, with its expiry and a way to
// revoke it; an org admin gets no link, only where to turn.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { adminApi } from '../../api/admin'
import { useAuth } from '../../auth/AuthProvider'
import UsersPage from './UsersPage'

vi.mock('../../auth/AuthProvider', () => ({ useAuth: vi.fn() }))
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../../api/admin', () => ({
  adminApi: {
    listUsers: vi.fn(),
    listOrganizations: vi.fn(),
    createUser: vi.fn(),
    resendSetPassword: vi.fn(),
    revokeSetPassword: vi.fn(),
  },
}))

const ORG = { id: 'org-1', name: 'Org One' }
const LINK = 'http://localhost:5173/set-password?token=abc'
const EXPIRES = '2026-12-04T10:00:00+00:00'

function signInAs(isSuperAdmin: boolean) {
  vi.mocked(useAuth).mockReturnValue({
    user: { id: 'me', email: 'me@example.com', is_super_admin: isSuperAdmin, org_id: 'org-1' },
  } as unknown as ReturnType<typeof useAuth>)
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <UsersPage />
    </QueryClientProvider>,
  )
}

async function invite(email: string) {
  await userEvent.type(screen.getByPlaceholderText('new.user@example.com'), email)
  await userEvent.click(screen.getByRole('button', { name: 'Invite user' }))
}

beforeEach(() => {
  vi.mocked(adminApi.listUsers).mockResolvedValue([
    { id: 'u-2', email: 'pending@example.com', status: 'invited', is_super_admin: false, org_id: 'org-1', role: 'member' },
  ])
  vi.mocked(adminApi.listOrganizations).mockResolvedValue([ORG] as never)
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('UsersPage invite without email', () => {
  it('shows a super-admin the link once, with its expiry, and revokes it', async () => {
    signInAs(true)
    vi.mocked(adminApi.createUser).mockResolvedValue({
      id: 'u-1', email: 'new@example.com', status: 'invited', is_super_admin: false, org_id: 'org-1', role: 'member',
      email_sent: false, set_password_link: LINK, set_password_expires_at: EXPIRES, warning: 'w',
    })
    vi.mocked(adminApi.revokeSetPassword).mockResolvedValue({ ok: true, revoked: 1 })
    renderPage()
    await waitFor(() => expect(screen.getByRole('option', { name: 'Org One' })).toBeTruthy())

    await invite('new@example.com')

    expect((await screen.findByLabelText('Set-password link') as HTMLInputElement).value).toBe(LINK)
    expect(screen.getByText(new RegExp(`until ${new Date(EXPIRES).toLocaleString().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`))).toBeTruthy()

    await userEvent.click(screen.getByRole('button', { name: 'Revoke link' }))

    await waitFor(() => expect(screen.queryByLabelText('Set-password link')).toBeNull())
    expect(adminApi.revokeSetPassword).toHaveBeenCalledWith('u-1')
  })

  it('gives an org admin no link, only where to turn', async () => {
    signInAs(false)
    vi.mocked(adminApi.createUser).mockResolvedValue({
      id: 'u-1', email: 'new@example.com', status: 'invited', is_super_admin: false, org_id: 'org-1', role: 'member',
      email_sent: false, warning: 'w',
    })
    renderPage()

    await invite('new@example.com')

    expect(await screen.findByText(/Ask a super-admin to share a set-password link/)).toBeTruthy()
    expect(screen.queryByLabelText('Set-password link')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Revoke link' })).toBeNull()
  })

  it('opens a fresh link on resend when email is down and says the old one is dead', async () => {
    signInAs(true)
    vi.mocked(adminApi.resendSetPassword).mockResolvedValue({
      ok: true, email_sent: false, set_password_link: LINK, set_password_expires_at: EXPIRES,
    })
    renderPage()

    await userEvent.click(await screen.findByRole('button', { name: 'Resend set-password' }))

    expect((await screen.findByLabelText('Set-password link') as HTMLInputElement).value).toBe(LINK)
    expect(screen.getByText(/Copy this link and give it to pending@example.com/)).toBeTruthy()
    expect(screen.getByText(/Any earlier link for this user no longer works/)).toBeTruthy()
  })
})
