// The refusal reaches the session check like any other failed answer (see
// startUp.test.tsx): what the user did since is never undone by a late one.
import { act, cleanup, render } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import { AuthProvider, useAuth } from './AuthProvider'
import RequireAuth from './RequireAuth'
import { shouldRearmAuth } from './localMode'

const me = vi.hoisted(() => vi.fn())
const signOut = vi.hoisted(() => vi.fn(async () => ({ ok: true })))
const mode = vi.hoisted(() => ({ authEnabled: true, ready: true }))
vi.mock('./AuthModeProvider', () => ({ useAuthMode: () => mode }))
vi.mock('../api/auth', () => ({ authApi: { me, logout: signOut } }))
vi.mock('./requests', () => ({
  loginWithPassword: vi.fn(async () => ({ user: { id: 'u-b', email: 'b@example.com' } })),
}))

const REFUSED = 'Your project could not be looked up just now, so this request was not carried out. Try again in a moment.'
const NEW_BODY = { code: 'project_lookup_unavailable', detail: REFUSED }

function failure(status: number, data: unknown) {
  const config = { headers: new AxiosHeaders() }
  return new AxiosError('failed', undefined, config, undefined,
    { status, statusText: '', headers: {}, config, data })
}

let auth: ReturnType<typeof useAuth>
function Probe() {
  auth = useAuth()
  return null
}

function setup() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <AuthProvider>
        <Probe />
        <MemoryRouter initialEntries={['/projects']}>
          <Routes>
            <Route element={<RequireAuth />}><Route path="/projects" element={<div>WORKBENCH</div>} /></Route>
            <Route path="/login" element={<div>LOGIN</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  )
}

const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => {
  vi.useFakeTimers()
  me.mockReset()
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('while the server cannot answer', () => {
  it('a page that is left asks no more', async () => {
    me.mockRejectedValue(failure(503, NEW_BODY))
    const { unmount } = setup()
    await pass(0)
    unmount()
    await pass(120_000)
    expect(me).toHaveBeenCalledTimes(1)
  })

  it('signing out ends a try that is still waiting', async () => {
    me.mockRejectedValue(failure(503, NEW_BODY))
    setup()
    await pass(0)
    await act(async () => { await auth.logout() })
    await pass(120_000)
    expect(me).toHaveBeenCalledTimes(1)
    expect(auth.status).toBe('unauthenticated')
  })

  it('signing out clears the user even when its request fails', async () => {
    me.mockResolvedValue({ id: 'u-a', email: 'a@example.com' })
    setup()
    await pass(0)
    expect(auth.user?.id).toBe('u-a')
    signOut.mockRejectedValueOnce(failure(503, NEW_BODY))
    await act(async () => { await auth.logout().catch(() => {}) })
    expect(auth.user).toBeNull()
    expect(auth.status).toBe('unauthenticated')
  })

  it.each([
    ['signs in', () => auth.login('b@example.com', 'pw'), 'u-b'],
    ['signs out', () => auth.logout(), undefined],
  ])('stops when the user %s, and a late answer changes nothing', async (_name, action, id) => {
    me.mockRejectedValueOnce(failure(503, NEW_BODY))
    let answer: (u: unknown) => void = () => {}
    me.mockImplementation(() => new Promise(resolve => { answer = resolve }))
    setup()
    await pass(0) // the next try is armed once this has ended
    await pass(2_000) // the second try is on its way
    expect(me).toHaveBeenCalledTimes(2)
    await act(async () => { await action() })
    await act(async () => { answer({ id: 'u-late', email: 'late@example.com' }) })
    expect(auth.user?.id).toBe(id)
    await pass(120_000)
    expect(me).toHaveBeenCalledTimes(2)
  })
})

it('the refusal does not turn the sign-in screen on', () => {
  expect(shouldRearmAuth(503, REFUSED, false)).toBe(false)
})
