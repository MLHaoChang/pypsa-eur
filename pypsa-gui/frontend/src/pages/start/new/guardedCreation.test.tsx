// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { PropsWithChildren } from 'react'
import toast from 'react-hot-toast'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import client from '../../../api/client'
import { networkApi } from '../../../api/network'
import { projectsApi } from '../../../api/projects'
import { useCreateFromTemplate } from '../../../hooks/useCreateFromTemplate'
import { useUIStore } from '../../../store/uiStore'
import type { FailedProps, LoadingProps } from '../../../ui/contracts'
import { StartNew } from './StartNew'

vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), custom: vi.fn() }),
}))
vi.mock('../../../api/projects')
vi.mock('../../../api/network')
vi.mock('../../../api/simulation', async importOriginal => ({
  ...await importOriginal<typeof import('../../../api/simulation')>(),
  resultsApi: { getEhTemplate: vi.fn().mockResolvedValue(null) },
}))

function wrap({ children }: PropsWithChildren) {
  const query = new QueryClient()
  return <QueryClientProvider client={query}><MemoryRouter initialEntries={['/projects']}>
    {children}
  </MemoryRouter></QueryClientProvider>
}

const name = 'Example reserved name'
const clash = { response: { status: 409, data: { detail: `Project '${name}' already exists` } } }
const result = { imported: name, summary: { buses: 1 } } as Awaited<ReturnType<typeof projectsApi.createFromTemplate>>

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ currentProject: null, lastProjectId: null, openTabs: [], readOnly: false })
})

it('guarded template success returns the result before any workspace navigation or binding', async () => {
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValue(result)
  const { result: hook } = renderHook(() => ({
    mutation: useCreateFromTemplate({ guarded: true }), path: useLocation().pathname,
  }), { wrapper: wrap })
  await act(async () => expect(await hook.current.mutation.mutateAsync('eh_datacenter')).toEqual(result))
  expect(hook.current.path).toBe('/projects')
  expect(useUIStore.getState()).toMatchObject({ currentProject: null, openTabs: [] })
})

it('suppresses actionable name conflict toasts only for guarded template callers', async () => {
  vi.mocked(projectsApi.createFromTemplate).mockRejectedValue(clash)
  const { result: hook } = renderHook(() => ({
    guarded: useCreateFromTemplate({ guarded: true }), legacy: useCreateFromTemplate(),
  }), { wrapper: wrap })
  await act(async () => expect(hook.current.guarded.mutateAsync('eh_datacenter')).rejects.toEqual(clash))
  expect(toast.custom).not.toHaveBeenCalled()
  await act(async () => expect(hook.current.legacy.mutateAsync('eh_datacenter')).rejects.toEqual(clash))
  expect(toast.custom).toHaveBeenCalledTimes(1)
})

afterEach(() => vi.restoreAllMocks())

const Failed = ({ cause }: FailedProps) => <p role="alert">{cause}</p>
const Loading = ({ what }: LoadingProps) => <p role="status">{what}</p>

it('does not offer blank creation before the blank operation is available', () => {
  render(<StartNew projects={[]} onOpened={vi.fn()} Failed={Failed} Loading={Loading} />, { wrapper: wrap })
  expect(screen.queryByRole('button', { name: 'Own empty site' })).toBeNull()
})

it.each([[409, 'project_exists'], [403, 'project_view_only']])(
  'retains the typed name and displays the same field message for blank refusal %s %s', async (status, error_kind) => {
    vi.mocked(projectsApi.createFromTemplate).mockRejectedValue({ response: { status, data: { detail: { error_kind, message: 'Server refusal' } } } })
    const onOpened = vi.fn()
    render(<StartNew projects={[]} onOpened={onOpened} Failed={Failed} Loading={Loading} blankAvailable />, { wrapper: wrap })
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Own empty site' }))
    const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Project name' })
    await user.clear(input)
    await user.type(input, name)
    await user.click(screen.getByRole('button', { name: 'Create project' }))
    const fault = await screen.findByRole('alert')
    expect(fault.textContent).toBe('This name is taken. Choose another one.')
    expect(input.getAttribute('aria-describedby')?.split(' ')).toContain(fault.id)
    expect(input.value).toBe(name)
    expect(projectsApi.createFromTemplate).toHaveBeenCalledExactlyOnceWith('blank', name, undefined)
    expect(projectsApi.save).not.toHaveBeenCalled()
    expect(onOpened).not.toHaveBeenCalled()
    await user.type(input, ' revised')
    expect(screen.queryByText('This name is taken. Choose another one.')).toBeNull()
  },
)

it('posts the reserved blank operation with the typed name and no body before opening the returned project', async () => {
  const actual = await vi.importActual<typeof import('../../../api/projects')>('../../../api/projects')
  vi.mocked(projectsApi.createFromTemplate).mockImplementationOnce(actual.projectsApi.createFromTemplate)
  const post = vi.spyOn(client, 'post').mockResolvedValueOnce({ data: result })
  vi.mocked(projectsApi.list).mockResolvedValueOnce([{
    id: 'blank-id', name, created_at: '', has_solver_config: false, bus_count: 0, snapshot_count: 0, objective: null,
  }])
  const onOpened = vi.fn()
  render(<StartNew projects={[]} onOpened={onOpened} Failed={Failed} Loading={Loading} blankAvailable />, { wrapper: wrap })
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Own empty site' }))
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Project name' })
  await user.clear(input)
  await user.type(input, name)
  await user.click(screen.getByRole('button', { name: 'Create project' }))
  expect(post).toHaveBeenCalledExactlyOnceWith('/projects/from_template/blank', null, {
    params: { name }, skipErrorToast: true,
  })
  expect(networkApi.resetNetwork).not.toHaveBeenCalled()
  expect(projectsApi.save).not.toHaveBeenCalled()
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(useUIStore.getState()).toMatchObject({ currentProject: name, lastProjectId: 'blank-id' })
})
