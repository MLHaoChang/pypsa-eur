// On start only a 401 means "signed out". A server that errors or does not answer gets its own
// screen, and the app tries again by itself. The answers spa.html already has are not asked for twice.
import fs from 'node:fs'
import path from 'node:path'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthModeProvider } from './AuthModeProvider'
import { AuthProvider, useAuth } from './AuthProvider'
import RequireAuth from './RequireAuth'
import { keepBootAnswers } from './bootAnswers'

const me = vi.hoisted(() => vi.fn())
vi.mock('../api/auth', () => ({ authApi: { me, logout: vi.fn() } }))
vi.mock('./requests', () => ({ loginWithPassword: vi.fn() }))

const USER = { id: 'u', email: 'm@x', status: 'active', is_super_admin: false, org_id: 'o', role: 'member' as const }
const health = vi.fn()
const answer = (status: number, body: unknown = {}) => ({ ok: status === 200, status, json: async () => body })
const httpError = (status: number) => new AxiosError('failed', undefined, undefined, undefined,
  { status, statusText: '', data: {}, headers: {}, config: { headers: new AxiosHeaders() } })

let auth: ReturnType<typeof useAuth>
function Projects() {
  auth = useAuth()
  return <p>the projects page</p>
}

async function start() {
  render(
    <MemoryRouter initialEntries={['/projects']}>
      <QueryClientProvider client={new QueryClient()}>
        <AuthModeProvider>
          <AuthProvider>
            <Routes>
              <Route path="/login" element={<p>the sign-in page</p>} />
              <Route element={<RequireAuth />}><Route path="/projects" element={<Projects />} /></Route>
            </Routes>
          </AuthProvider>
        </AuthModeProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  )
  await act(async () => { await vi.advanceTimersByTimeAsync(0) })
}
// In steps: React arms the next try only after each `act` has ended.
const wait = async (ms: number) => {
  for (let left = ms; left >= 0; left -= 1000) await act(async () => { await vi.advanceTimersByTimeAsync(Math.min(left, 1000)) })
}

beforeEach(() => {
  vi.useFakeTimers()
  me.mockReset().mockResolvedValue(USER)
  health.mockReset().mockResolvedValue(answer(200, { auth_enabled: true }))
  vi.stubGlobal('fetch', health)
  keepBootAnswers(undefined)
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('the session check on start', () => {
  it.each([
    ['a 500', httpError(500)],
    ['a 503', httpError(503)],
    ['a timeout', new AxiosError('timeout of 30000ms exceeded', AxiosError.ECONNABORTED)],
    ['no connection', new AxiosError('Network Error', AxiosError.ERR_NETWORK)],
  ])('%s says the server cannot be reached, tries again and opens the page', async (_what, error) => {
    me.mockRejectedValue(error)
    await start()
    expect(screen.queryByText('the sign-in page')).toBeNull()
    expect(screen.getByRole('status').textContent).toContain('The server can’t be reached')
    await wait(30000)
    expect(me.mock.calls.length).toBeGreaterThan(2)
    expect(screen.getByRole('status')).toBeTruthy()
    me.mockResolvedValue(USER)
    await wait(15000)
    expect(screen.getByText('the projects page')).toBeTruthy()
    const calls = me.mock.calls.length
    await wait(60000)
    expect(me.mock.calls.length).toBe(calls) // no more checks once signed in
  })

  it('a 401 leads to sign-in, at once or after an outage', async () => {
    me.mockRejectedValueOnce(httpError(503)).mockRejectedValue(httpError(401))
    await start()
    expect(screen.queryByText('the sign-in page')).toBeNull()
    await wait(5000)
    expect(screen.getByText('the sign-in page')).toBeTruthy()
  })

  it('"Try again" checks at once', async () => {
    me.mockRejectedValueOnce(httpError(503))
    await start()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await wait(0)
    expect(screen.getByText('the projects page')).toBeTruthy()
    const calls = me.mock.calls.length
    await wait(60000)
    expect(me.mock.calls.length).toBe(calls) // the automatic try that was waiting is gone too
  })

  it.each([['/api/health', health], ['/api/auth/me', me]])(
    'the automatic try stays quiet while "Try again" waits for %s, and goes on after it failed', async (_what, question) => {
      question.mockRejectedValue(new AxiosError('Network Error', AxiosError.ERR_NETWORK))
      await start()
      let fail = (_e: Error) => {}
      question.mockReset().mockImplementation(() => new Promise((_, reject) => { fail = reject }))
      fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
      await wait(25000)
      expect(question).toHaveBeenCalledTimes(1)
      await act(async () => { fail(new AxiosError('Network Error', AxiosError.ERR_NETWORK)) })
      await wait(5000)
      expect(question).toHaveBeenCalledTimes(2)
    })

  it.each([
    ['an error', () => health.mockResolvedValue(answer(500))],
    ['no answer', () => health.mockRejectedValue(new TypeError('Failed to fetch'))],
  ])('%s from /api/health waits for the server too, and asks nobody to sign in', async (_what, fail) => {
    fail()
    await start()
    expect(screen.getByRole('status').textContent).toContain('The server can’t be reached')
    expect(me).not.toHaveBeenCalled()
    health.mockResolvedValue(answer(200, { auth_enabled: true }))
    await wait(5000)
    expect(screen.getByText('the projects page')).toBeTruthy()
  })

  it.each([['/api/health', health], ['/api/auth/me', me]])(
    '"Try again" says "Checking…" and keeps the focus until %s has answered', async (_what, question) => {
      question.mockRejectedValue(new AxiosError('Network Error', AxiosError.ERR_NETWORK))
      await start()
      let fail = (_e: Error) => {}
      question.mockReset().mockImplementation(() => new Promise((_, reject) => { fail = reject }))
      const button = screen.getByRole('button', { name: 'Try again' })
      button.focus()
      fireEvent.click(button)
      await wait(0)
      expect(button.textContent).toBe('Checking…')
      expect(document.activeElement).toBe(button)
      fireEvent.click(button) // no second question while the first is open
      await wait(0)
      expect(question).toHaveBeenCalledTimes(1)
      await act(async () => { fail(new AxiosError('Network Error', AxiosError.ERR_NETWORK)) })
      expect(button.textContent).toBe('Try again')
    })

  it('a failed check later keeps the signed-in user on the page', async () => {
    await start()
    me.mockRejectedValue(httpError(503))
    await act(async () => { await auth.refresh() })
    expect(screen.getByText('the projects page')).toBeTruthy()
    expect(auth.user?.id).toBe('u')
  })
})

describe('the answers spa.html already has', () => {
  it('reach the app: main.tsx hands them over', async () => {
    const rendered = vi.fn()
    vi.resetModules()
    vi.doMock('react-dom/client', () => ({ createRoot: () => ({ render: rendered }) }))
    vi.doMock('../routes', () => ({ default: () => null }))
    vi.stubGlobal('__PYPSA_AUTH_BOOT__', Promise.resolve({ state: 'ok', health: { auth_enabled: true }, me: USER }))
    await import('../main')
    await vi.waitFor(() => expect(rendered).toHaveBeenCalledOnce())
    const { takeBootAnswer } = await import('./bootAnswers')
    expect(takeBootAnswer('health')).toEqual({ auth_enabled: true })
    expect(takeBootAnswer('me')).toEqual(USER)
  })

  it('are not asked for again on start, and are used only once', async () => {
    keepBootAnswers({ state: 'ok', health: { auth_enabled: true }, me: USER })
    await start()
    expect(screen.getByText('the projects page')).toBeTruthy()
    expect(health).not.toHaveBeenCalled()
    expect(me).not.toHaveBeenCalled()
    me.mockRejectedValue(httpError(401)) // the session ended since
    await act(async () => { await auth.refresh() })
    expect(me).toHaveBeenCalledTimes(1)
    expect(screen.getByText('the sign-in page')).toBeTruthy()
  })

  const html = fs.readFileSync(path.resolve(__dirname, '../../spa.html'), 'utf8')
  const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).find(s => s.includes('pypsaAuthBoot'))!
  const gate = (...answers: unknown[]) => {
    const page = { __PYPSA_AUTH_BOOT__: undefined as Promise<unknown> | undefined }
    const replace = vi.fn()
    const fetch = vi.fn()
    for (const a of answers) if (a instanceof Error) fetch.mockRejectedValueOnce(a); else fetch.mockResolvedValueOnce(a)
    new Function('window', 'location', 'fetch', 'document', script)(page, { pathname: '/projects', replace }, fetch, document)
    return { boot: page.__PYPSA_AUTH_BOOT__!, replace }
  }
  it('the gate hands over both answers', async () => {
    const { boot, replace } = gate(answer(200, { auth_enabled: true }), answer(200, USER))
    expect(await boot).toEqual({ state: 'ok', health: { auth_enabled: true }, me: USER })
    expect(replace).not.toHaveBeenCalled()
  })
  it('the gate hands over no user when the session check fails, and only a 401 leaves for sign-in', async () => {
    for (const bad of [answer(403), answer(500), answer(503), new TypeError('Failed to fetch')]) {
      const { boot, replace } = gate(answer(200, { auth_enabled: true }), bad)
      expect(((await boot) as { me?: unknown }).me).toBeUndefined()
      expect(replace).not.toHaveBeenCalled()
    }
    const out = gate(answer(200, { auth_enabled: true }), answer(401))
    await out.boot
    expect(out.replace).toHaveBeenCalledOnce()
  })
})
