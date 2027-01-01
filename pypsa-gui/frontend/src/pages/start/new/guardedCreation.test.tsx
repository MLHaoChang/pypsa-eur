// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { PropsWithChildren } from 'react'
import toast from 'react-hot-toast'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { LeaveUnsavedHost } from '../../../components/StoredResultsDialog'
import client from '../../../api/client'
import { networkApi } from '../../../api/network'
import { projectsApi } from '../../../api/projects'
import { useCreateFromTemplate } from '../../../hooks/useCreateFromTemplate'
import { useUIStore } from '../../../store/uiStore'
import { StartNew } from './StartNew'

vi.mock('react-hot-toast', () => ({
  default: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), custom: vi.fn() }),
}))
vi.mock('../../../api/projects')
vi.mock('../../../api/network')
vi.mock('../../../pages/TopologyCanvas', () => ({ flushPendingLayoutToServer: vi.fn(async () => ({ status: 'none' })) }))
vi.mock('../../../site3d/sitesStore', () => ({ flushPendingSitesToServer: vi.fn(async () => ({ status: 'none' })) }))
vi.mock('../../../pages/mapLayoutStore', () => ({ flushPendingMapLayoutToServer: vi.fn(async () => ({ status: 'none' })) }))
vi.mock('../../../utils/pendingEdgeDeletes', () => ({
  flushPendingEdgeDeletes: vi.fn(async () => ({ flushed: 0, failed: 0 })),
}))
vi.mock('../../../api/simulation', async importOriginal => ({
  ...await importOriginal<typeof import('../../../api/simulation')>(),
  resultsApi: { getEhTemplate: vi.fn(async () => null) },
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
  vi.resetAllMocks()
  useUIStore.setState({ currentProject: null, lastProjectId: null, unsavedNetwork: null, projectMismatch: null, saveHeldForResults: false, openTabs: [], readOnly: false })
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false } as Awaited<ReturnType<typeof networkApi.undoInfo>>)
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

it('does not offer blank creation before the blank operation is available', () => {
  render(<StartNew projects={[]} onOpened={vi.fn()} />, { wrapper: wrap })
  expect(screen.queryByRole('button', { name: 'Own empty site' })).toBeNull()
})

it.each([[409, 'project_exists'], [403, 'project_view_only']])(
  'retains the typed name and displays the same field message for blank refusal %s %s', async (status, error_kind) => {
    vi.mocked(projectsApi.createFromTemplate).mockRejectedValue({ response: { status, data: { detail: { error_kind, message: 'Server refusal' } } } })
    const onOpened = vi.fn()
    render(<StartNew projects={[]} onOpened={onOpened} blankAvailable />, { wrapper: wrap })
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
  render(<StartNew projects={[]} onOpened={onOpened} blankAvailable />, { wrapper: wrap })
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


const createdRow = { id: 'blank-id', name, created_at: '', has_solver_config: false, bus_count: 0, snapshot_count: 0, objective: null }
const savedProject = { saved: 'Retained network', path: '', ts_columns_saved: 0, bus_count: 0, snapshot_count: 0 }

async function startBlank() {
  const onOpened = vi.fn()
  render(<><StartNew projects={[]} onOpened={onOpened} blankAvailable /><LeaveUnsavedHost /></>, { wrapper: wrap })
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Own empty site' }))
  await user.click(screen.getByRole('button', { name: 'Create project' }))
  return { user, onOpened }
}

function markDirty() {
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: true })
}

function backendOn(loaded_project: string) {
  vi.mocked(networkApi.getMeta).mockResolvedValue({ loaded_project } as Awaited<ReturnType<typeof networkApi.getMeta>>)
}

it('waits for an explicit choice after a view-only save refusal and shows its reason', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  markDirty()
  vi.mocked(projectsApi.save).mockRejectedValueOnce({
    response: { status: 403, data: { detail: { error_kind: 'project_view_only', message: 'This project is view only.' } } },
  })
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow])
  const { user, onOpened } = await startBlank()
  await user.click(await screen.findByRole('button', { name: 'Save and continue' }))
  expect(await screen.findByText('The open project could not be saved')).toBeTruthy()
  expect(screen.getByText('This project is view only.')).toBeTruthy()
  expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'Continue without saving' }))
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1)
})

it('uses the stored-results decision before continuing with a create', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  markDirty()
  vi.mocked(projectsApi.save).mockRejectedValueOnce({
    response: { status: 409, data: { detail: {
      error_kind: 'stored_results_replaced', message: 'Stored results would be removed.', results: ['adequacy'],
    } } },
  })
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow])
  const { user, onOpened } = await startBlank()
  await user.click(await screen.findByRole('button', { name: 'Save and continue' }))
  const leave = await screen.findByRole('button', { name: 'Leave without saving' })
  expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
  await user.click(leave)
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
})

it('can save a loaded file as a separate project before starting a new project', async () => {
  useUIStore.setState({ unsavedNetwork: 'Imported file' })
  markDirty()
  vi.mocked(projectsApi.save).mockResolvedValueOnce(savedProject)
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow]).mockResolvedValueOnce([createdRow])
  const { user, onOpened } = await startBlank()
  expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
  await user.click(await screen.findByRole('button', { name: 'Save as project' }))
  const input = await screen.findByRole('textbox', { name: 'Name for the loaded network' })
  await user.clear(input)
  await user.type(input, savedProject.saved)
  await user.click(screen.getByRole('button', { name: 'Save and continue' }))
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(projectsApi.save).toHaveBeenCalledExactlyOnceWith(savedProject.saved, false, true, savedProject.saved)
  expect(vi.mocked(projectsApi.save).mock.invocationCallOrder[0])
    .toBeLessThan(vi.mocked(projectsApi.createFromTemplate).mock.invocationCallOrder[0])
})

it('offers a protected explicit open after the workspace changes during creation', async () => {
  let finish!: (value: typeof result) => void
  vi.mocked(projectsApi.createFromTemplate).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow])
  vi.mocked(projectsApi.activate).mockResolvedValueOnce({ activated: name })
  const { user, onOpened } = await startBlank()
  await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1))
  useUIStore.setState({ currentProject: 'Replaced workspace', lastProjectId: 'replaced-id' })
  backendOn('Replaced workspace')
  await act(async () => finish(result))
  expect(onOpened).not.toHaveBeenCalled()
  expect(useUIStore.getState().projectMismatch).toEqual({ tab: 'Replaced workspace', backend: name })
  expect(await screen.findByText(`“${name}” was created. Another project is open now.`)).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Back' })).toBeTruthy()
  markDirty()
  await user.click(screen.getByRole('button', { name: `Open ${name}` }))
  expect(projectsApi.activate).not.toHaveBeenCalled()
  const cancel = await screen.findByRole('button', { name: 'Cancel' })
  expect(useUIStore.getState().projectMismatch).toBeNull()
  await user.click(cancel)
  await user.click(screen.getByRole('button', { name: `Open ${name}` }))
  vi.mocked(projectsApi.save).mockResolvedValueOnce(savedProject)
  await user.click(await screen.findByRole('button', { name: 'Save and continue' }))
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1)
  expect(projectsApi.activate).toHaveBeenCalledExactlyOnceWith('blank-id')
  expect(useUIStore.getState().projectMismatch).toBeNull()
})

it('uses distinct create and opening failure titles', async () => {
  vi.mocked(projectsApi.createFromTemplate).mockRejectedValueOnce(new Error('Server refused creation'))
    .mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockResolvedValueOnce([])
  const { user, onOpened } = await startBlank()
  expect(await screen.findByText('The project could not be created')).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByText('The project was created but could not be opened')).toBeTruthy()
  expect(onOpened).not.toHaveBeenCalled()
})


it.each(['Cancel', 'Continue without saving'])(
  'requires a decision for an unsaved network without a project or file label: %s', async decision => {
    markDirty()
    if (decision === 'Continue without saving') {
      vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
      vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow])
    }
    const { user, onOpened } = await startBlank()
    expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
    await user.click(await screen.findByRole('button', { name: decision }))
    expect(projectsApi.save).not.toHaveBeenCalled()
    if (decision === 'Cancel') {
      expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
      expect(onOpened).not.toHaveBeenCalled()
    } else {
      await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
      expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1)
    }
  },
)

it('keeps Back available and never activates duplicate matches after creation', async () => {
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  backendOn(name)
  const duplicates = [createdRow, { ...createdRow, id: 'same-name-other-id' }]
  vi.mocked(projectsApi.list).mockResolvedValueOnce(duplicates).mockResolvedValueOnce(duplicates)
  const { user, onOpened } = await startBlank()
  await user.click(await screen.findByRole('button', { name: `Open ${name}` }))
  expect(await screen.findByText('The project was created but could not be opened')).toBeTruthy()
  expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1)
  expect(projectsApi.activate).not.toHaveBeenCalled()
  expect(onOpened).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'Back' }))
  expect(screen.getByRole('heading', { name: 'What do you want to plan?' })).toBeTruthy()
})


it.each([null, 'Existing'])('accepts an ID supplied for the same previously unresolved project (%s)', async id => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: id })
  let finish!: (value: typeof result) => void
  vi.mocked(projectsApi.createFromTemplate).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow])
  const { onOpened } = await startBlank()
  await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1))
  useUIStore.getState().setLastProjectId('existing-id')
  await act(async () => finish(result))
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(useUIStore.getState().projectMismatch).toBeNull()
})

it('latches mismatch before the first lookup and never saves the displayed workspace against the created backend', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockImplementationOnce(async () => {
    expect(useUIStore.getState().projectMismatch).toEqual({ tab: 'Existing', backend: name })
    throw new Error('Example list failed')
  }).mockResolvedValueOnce([createdRow])
  vi.mocked(projectsApi.activate).mockResolvedValueOnce({ activated: name })
  backendOn(name)
  const { user, onOpened } = await startBlank()
  expect(await screen.findByText('Example list failed')).toBeTruthy()
  expect(useUIStore.getState().projectMismatch).toEqual({ tab: 'Existing', backend: name })
  const adapter = vi.fn()
  await expect(client.post('/network/undo', null, { adapter })).rejects.toMatchObject({
    response: { status: 409, data: { detail: { error_kind: 'project_mismatch' } } },
  })
  expect(adapter).not.toHaveBeenCalled()
  markDirty()
  await user.click(screen.getByRole('button', { name: `Open ${name}` }))
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(networkApi.undoInfo).toHaveBeenCalledTimes(1)
  expect(projectsApi.save).not.toHaveBeenCalled()
  expect(projectsApi.activate).toHaveBeenCalledExactlyOnceWith('blank-id')
  expect(useUIStore.getState().projectMismatch).toBeNull()
})

it('does not write to a third backend workspace when opening after a mismatch', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockRejectedValueOnce(new Error('Example list failed'))
  backendOn('Third workspace')
  const { user, onOpened } = await startBlank()
  await user.click(await screen.findByRole('button', { name: `Open ${name}` }))
  expect(await screen.findByText(/this tab shows Existing, but the app is now on Third workspace/i)).toBeTruthy()
  expect(useUIStore.getState().projectMismatch).toEqual({ tab: 'Existing', backend: 'Third workspace' })
  expect(projectsApi.save).not.toHaveBeenCalled()
  expect(projectsApi.activate).not.toHaveBeenCalled()
  expect(onOpened).not.toHaveBeenCalled()
  expect(screen.getByRole('button', { name: 'Back' })).toBeTruthy()
})

it('does not ask about unsaved work when the undo response says it is in the file', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 2, unsaved: true, in_file: true })
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockResolvedValueOnce([createdRow])
  const { onOpened } = await startBlank()
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('blank-id'))
  expect(projectsApi.save).not.toHaveBeenCalled()
  expect(screen.queryByRole('dialog')).toBeNull()
})


it('refuses automatic opening after the displayed name has changed to another known ID', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  let finish!: (value: typeof result) => void
  vi.mocked(projectsApi.createFromTemplate).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { onOpened } = await startBlank()
  await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalledTimes(1))
  useUIStore.getState().setLastProjectId('different-existing-id')
  await act(async () => finish(result))
  expect(await screen.findByText(`“${name}” was created. Another project is open now.`)).toBeTruthy()
  expect(useUIStore.getState().lastProjectId).toBe('different-existing-id')
  expect(projectsApi.list).not.toHaveBeenCalled()
  expect(onOpened).not.toHaveBeenCalled()
})


it('preserves a newer backend mismatch that arrives during explicit recovery lookup', async () => {
  useUIStore.setState({ currentProject: 'Existing', lastProjectId: 'existing-id' })
  let finish!: (rows: typeof createdRow[]) => void
  vi.mocked(projectsApi.createFromTemplate).mockResolvedValueOnce(result)
  vi.mocked(projectsApi.list).mockRejectedValueOnce(new Error('Example list failed'))
    .mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  backendOn(name)
  const { user, onOpened } = await startBlank()
  await user.click(await screen.findByRole('button', { name: `Open ${name}` }))
  await waitFor(() => expect(projectsApi.list).toHaveBeenCalledTimes(2))
  useUIStore.getState().setProjectMismatch({ tab: 'Existing', backend: 'Third workspace' })
  await act(async () => finish([createdRow]))
  expect(projectsApi.activate).not.toHaveBeenCalled()
  expect(projectsApi.save).not.toHaveBeenCalled()
  expect(onOpened).not.toHaveBeenCalled()
  expect(useUIStore.getState().projectMismatch).toEqual({ tab: 'Existing', backend: 'Third workspace' })
})
