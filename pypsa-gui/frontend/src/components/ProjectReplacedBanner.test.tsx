// Real client and real store; an adapter answers in place of the backend.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AxiosAdapter, InternalAxiosRequestConfig } from 'axios'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

const toastError = vi.fn()
vi.mock('react-hot-toast', () => {
  const toast = Object.assign(vi.fn(), {
    error: (...a: unknown[]) => toastError(...a), success: vi.fn(), dismiss: vi.fn(), loading: vi.fn(),
  })
  return { default: toast, toast }
})
const client = (await import('../api/client')).default
const { useUIStore } = await import('../store/uiStore')
const { replacedSentence } = await import('../utils/projectReplaced')
const Banner = (await import('./ProjectReplacedBanner')).default

const REFUSAL = { error_kind: 'project_context_replaced', message: 'replaced' }
const seen: string[] = []
let loadFails: { status: number; detail: string } | null = null
const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
  seen.push(`${config.method} ${config.url}`)
  if (config.method !== 'get' || loadFails) {
    const response = config.method === 'get'
      ? { status: loadFails?.status, data: { detail: loadFails?.detail } }
      : { status: 409, data: { detail: REFUSAL, code: REFUSAL.error_kind } }
    return Promise.reject(Object.assign(new Error('refused'), { config, response }))
  }
  return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config }
}
const original = client.defaults.adapter

beforeEach(() => {
  seen.length = 0
  loadFails = null
  toastError.mockReset()
  client.defaults.adapter = adapter
  useUIStore.setState({ currentProject: 'X', projectReplaced: null, projectMismatch: null })
})
afterEach(() => {
  cleanup()
  client.defaults.adapter = original
  useUIStore.setState({ projectReplaced: null })
})

function show() {
  render(<QueryClientProvider client={new QueryClient()}><Banner /></QueryClientProvider>)
}
const refusedWrite = () => act(async () => { await client.put('/network/buses/a', {}).catch(() => {}) })

describe('ProjectReplacedBanner', () => {
  it('shows the sentence once for any number of refused changes, with no toast', async () => {
    show()
    expect(screen.queryByTestId('project-replaced')).toBeNull()
    await refusedWrite()
    await refusedWrite()
    expect(screen.getAllByRole('alert')).toHaveLength(1)
    expect(screen.getByRole('alert').textContent).toContain(replacedSentence('X'))
    expect(toastError).not.toHaveBeenCalled()
  })

  it('Reload loads the project and clears the banner', async () => {
    show()
    await refusedWrite()
    fireEvent.click(screen.getByTestId('project-replaced-reload'))
    await waitFor(() => expect(screen.queryByTestId('project-replaced')).toBeNull())
    expect(seen).toContain('get /projects/X')
    expect(useUIStore.getState().projectReplaced).toBeNull()
  })

  it.each([
    [409, 'A sweep is running. Wait for it to finish.', 'A sweep is running. Wait for it to finish.'],
    [500, 'KeyError: 0x1', 'The project could not be reloaded. Try again, or open another project.'],
  ])('a reload that fails with %i keeps the banner and says why in plain words', async (status, detail, words) => {
    show()
    await refusedWrite()
    loadFails = { status, detail }
    fireEvent.click(screen.getByTestId('project-replaced-reload'))
    expect((await screen.findByTestId('project-replaced-error')).textContent).toBe(words)
    expect(screen.getByTestId<HTMLButtonElement>('project-replaced-reload').disabled).toBe(false)
    expect(toastError).not.toHaveBeenCalled()
  })

  it('does not show on another project', async () => {
    show()
    await refusedWrite()
    act(() => { useUIStore.setState({ currentProject: 'Z' }) })
    expect(screen.queryByTestId('project-replaced')).toBeNull()
  })
})
