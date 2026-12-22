// A server that is busy says nothing about who is signed in: only a 401 signs
// out. Anything else keeps the state and is tried again, ever more slowly.
import { act, cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import { AuthProvider, useAuth } from './AuthProvider'
import RequireAuth from './RequireAuth'
import { shouldRearmAuth } from './localMode'

const me = vi.hoisted(() => vi.fn())
const mode = vi.hoisted(() => ({ authEnabled: true, ready: true }))
vi.mock('./AuthModeProvider', () => ({ useAuthMode: () => mode }))
vi.mock('../api/auth', () => ({ authApi: { me, logout: vi.fn(async () => ({ ok: true })) } }))
vi.mock('./requests', () => ({
  loginWithPassword: vi.fn(async () => ({ user: { id: 'u-b', email: 'b@example.com' } })),
}))

const REFUSED = 'Your project could not be looked up just now, so this request was not carried out. Try again in a moment.'
const NEW_BODY = { code: 'project_lookup_unavailable', detail: REFUSED }
const OLD_BODY = {
  detail: 'Auth database unavailable. Start Postgres (or use a sqlite DATABASE_URL), run alembic upgrade head, then restart the backend.',
}
const LINE = 'The server is not answering properly yet. Still trying.'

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
  it.each([['the new refusal', NEW_BODY], ['the old one', OLD_BODY]])(
    'a first page load waits, explains itself and goes on (%s)', async (_name, body) => {
      me.mockRejectedValue(failure(503, body))
      setup()
      await pass(0)
      expect(screen.getByText('Checking your session…')).toBeTruthy()
      expect(screen.queryByText(LINE)).toBeNull()
      await pass(15_000)
      expect(screen.getByText(LINE)).toBeTruthy()
      expect(screen.queryByText('LOGIN')).toBeNull()
      me.mockResolvedValue({ id: 'u-a', email: 'a@example.com' })
      await pass(30_000)
      expect(screen.getByText('WORKBENCH')).toBeTruthy()
    })

  it('a signed-in user stays signed in', async () => {
    me.mockResolvedValue({ id: 'u-a', email: 'a@example.com' })
    setup()
    await pass(0)
    me.mockRejectedValue(failure(503, NEW_BODY))
    await act(async () => { await auth.refresh() })
    expect(auth.status).toBe('authenticated')
    expect(auth.user?.id).toBe('u-a')
    expect(screen.getByText('WORKBENCH')).toBeTruthy()
  })

  it('a 401 signs out', async () => {
    me.mockRejectedValue(failure(401, { detail: 'Authentication required' }))
    setup()
    await pass(0)
    expect(screen.getByText('LOGIN')).toBeTruthy()
    await pass(120_000)
    expect(me).toHaveBeenCalledTimes(1)
  })

  it('waits longer each time, up to 30 seconds, one try at a time', async () => {
    me.mockRejectedValue(failure(503, NEW_BODY))
    setup()
    await pass(0)
    await act(async () => { await auth.refresh() }) // replaces the waiting try
    expect(me).toHaveBeenCalledTimes(2)
    let calls = 2
    for (const wait of [2, 4, 8, 16, 30, 30, 30]) {
      await pass(wait * 1000 - 1)
      expect(me).toHaveBeenCalledTimes(calls)
      await pass(1)
      expect(me).toHaveBeenCalledTimes(++calls)
    }
  })

  it('stops when the page is left', async () => {
    me.mockRejectedValue(failure(503, NEW_BODY))
    const { unmount } = setup()
    await pass(0)
    unmount()
    await pass(120_000)
    expect(me).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['signs in', () => auth.login('b@example.com', 'pw'), 'u-b'],
    ['signs out', () => auth.logout(), undefined],
  ])('stops when the user %s, and a late answer changes nothing', async (_name, action, id) => {
    me.mockRejectedValueOnce(failure(503, NEW_BODY))
    let answer: (u: unknown) => void = () => {}
    me.mockImplementation(() => new Promise(resolve => { answer = resolve }))
    setup()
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
