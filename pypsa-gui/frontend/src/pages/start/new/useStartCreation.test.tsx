// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { useUIStore } from '../../../store/uiStore'
import { useStartCreation } from './useStartCreation'

const mocks = vi.hoisted(() => ({
  template: vi.fn(), list: vi.fn(), save: vi.fn(), open: vi.fn(), undo: vi.fn(), reset: vi.fn(), quietSave: vi.fn(),
}))
vi.mock('../../../hooks/useCreateFromTemplate', () => ({
  useCreateFromTemplate: () => ({ mutateAsync: mocks.template }),
  useOpenInWorkbench: () => mocks.open,
}))
vi.mock('../../../api/projects', () => ({ projectsApi: { list: mocks.list, save: mocks.save } }))
vi.mock('../../../api/network', () => ({ networkApi: { undoInfo: mocks.undo, resetNetwork: mocks.reset } }))
vi.mock('../../../utils/projectActions', () => ({
  invalidateNetworkQueries: vi.fn(),
  saveBeforeLeaving: async (name: string, _: false, onRefused: (reason?: unknown) => boolean) =>
    await mocks.quietSave(name) ? true : onRefused(),
}))

const request = { name: 'Example port', templateId: 'example-template' }
const saved = { imported: request.name }
const blankRequest = { name: request.name, templateId: 'blank' }

function fixture(taken: readonly string[] = [], disabled?: string, blankAvailable?: boolean) {
  const query = new QueryClient()
  const onOpened = vi.fn()
  const { result } = renderHook(() => useStartCreation({ taken, disabled, blankAvailable, onOpened }), {
    wrapper: ({ children }: PropsWithChildren) => <QueryClientProvider client={query}>{children}</QueryClientProvider>,
  })
  return { result, onOpened }
}

beforeEach(() => {
  vi.resetAllMocks()
  useUIStore.setState({ currentProject: null, lastProjectId: null, unsavedNetwork: null, projectMismatch: null, saveHeldForResults: false, readOnly: false })
  mocks.template.mockResolvedValue(saved)
  mocks.list.mockResolvedValue([{ id: 'example-project-id', name: request.name }])
  mocks.quietSave.mockResolvedValue(true)
  mocks.save.mockResolvedValue({ saved: request.name })
  mocks.undo.mockResolvedValue({ depth: 0, unsaved: false })
})

it('blocks a second submit before React renders and reports the created stable ID', async () => {
  let complete!: (result: typeof saved) => void
  mocks.template.mockReturnValue(new Promise(resolve => { complete = resolve }))
  const { result, onOpened } = fixture()
  act(() => {
    void result.current.start(request)
    void result.current.start(request)
  })
  await waitFor(() => expect(mocks.template).toHaveBeenCalledExactlyOnceWith(request))
  expect(onOpened).not.toHaveBeenCalled()
  await act(async () => complete(saved))
  expect(onOpened).toHaveBeenCalledExactlyOnceWith('example-project-id')
})

it('checks for unsaved work and saves only after explicit confirmation', async () => {
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id' })
  mocks.undo.mockResolvedValue({ depth: 1, unsaved: true })
  const { result, onOpened } = fixture()
  await act(() => result.current.start(request))
  expect(result.current.confirming).toBe('Example active')
  expect(mocks.template).not.toHaveBeenCalled()
  expect(mocks.quietSave).not.toHaveBeenCalled()
  act(() => result.current.cancel())
  expect(result.current.confirming).toBe(false)
  await act(() => result.current.start(request))
  await act(() => result.current.confirm())
  expect(mocks.quietSave).toHaveBeenCalledExactlyOnceWith('Example active')
  expect(mocks.quietSave.mock.invocationCallOrder[0]).toBeLessThan(mocks.template.mock.invocationCallOrder[0])
  expect(onOpened).toHaveBeenCalledExactlyOnceWith('example-project-id')
})

it.each([
  { signal: 'undo depth', depth: 2, unsaved: false },
  { signal: 'unsaved changes', depth: 0, unsaved: true },
])('requires confirmation for $signal alone', async ({ depth, unsaved }) => {
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id' })
  mocks.undo.mockResolvedValueOnce({ depth, unsaved })
  const { result } = fixture()
  await act(() => result.current.start(request))
  expect(result.current.confirming).toBe('Example active')
  expect(mocks.template).not.toHaveBeenCalled()
})

it('stops before creating when the active-project save fails', async () => {
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id' })
  mocks.undo.mockResolvedValue({ depth: 0, unsaved: true })
  mocks.quietSave.mockResolvedValue(false)
  const { result } = fixture()
  await act(() => result.current.start(request))
  await act(() => result.current.confirm())
  expect(mocks.template).not.toHaveBeenCalled()
  expect(result.current.error).toMatch(/sav/i)
})

it('refuses a taken name and a denied creation before calling a mutation', async () => {
  const taken = fixture([request.name])
  await act(() => taken.result.current.start(request))
  expect(taken.result.current.error).toMatch(/already exists/i)
  const denied = fixture([], 'Example permission required')
  await act(() => denied.result.current.start(request))
  expect(denied.result.current.error).toBe('Example permission required')
  expect(mocks.template).not.toHaveBeenCalled()
})

it('retries identifying a created project without creating it again', async () => {
  mocks.list.mockRejectedValueOnce(new Error('Example list failed'))
  const { result, onOpened } = fixture()
  await act(() => result.current.start(request))
  expect(onOpened).not.toHaveBeenCalled()
  expect(result.current.error).toContain('Example list failed')
  await act(() => result.current.retry())
  await waitFor(() => expect(onOpened).toHaveBeenCalledExactlyOnceWith('example-project-id'))
  expect(mocks.template).toHaveBeenCalledTimes(1)
})

it.each([
  { kind: 'no rows', rows: [] },
  { kind: 'duplicate names', rows: [{ id: 'one', name: request.name }, { id: 'two', name: request.name }] },
  { kind: 'an unrelated name', rows: [{ id: 'unrelated', name: 'Different project' }] },
])('does not open a project when identification returns $kind', async ({ rows }) => {
  mocks.list.mockResolvedValueOnce(rows)
  const { result, onOpened } = fixture()
  await act(() => result.current.start(request))
  expect(onOpened).not.toHaveBeenCalled()
  expect(useUIStore.getState().currentProject).toBeNull()
  expect(result.current.error).toBeDefined()
})

it('does not create after the active workspace changes while confirmation is shown', async () => {
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id' })
  mocks.undo.mockResolvedValue({ depth: 1, unsaved: true })
  const { result } = fixture()
  await act(() => result.current.start(request))
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'another-id' })
  await act(() => result.current.confirm())
  expect(result.current.error).toMatch(/open project changed/i)
  expect(mocks.quietSave).not.toHaveBeenCalled()
  expect(mocks.template).not.toHaveBeenCalled()
})

it('stops when the active project ID changes during the dirty check', async () => {
  let finish!: (undo: { depth: number; unsaved: boolean }) => void
  mocks.undo.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id' })
  const { result } = fixture()
  let pending!: Promise<void>
  act(() => { pending = result.current.start(request) })
  expect(mocks.undo).toHaveBeenCalledTimes(1)
  useUIStore.setState({ lastProjectId: 'different-id' })
  await act(async () => {
    finish({ depth: 2, unsaved: false })
    await pending
  })
  expect(result.current.confirming).toBe(false)
  expect(result.current.error).toMatch(/open project changed/i)
  expect(mocks.template).not.toHaveBeenCalled()
})

it('stops when the active project ID changes during the confirmed save', async () => {
  let finish!: (saved: boolean) => void
  mocks.quietSave.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  mocks.undo.mockResolvedValueOnce({ depth: 2, unsaved: false })
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id' })
  const { result } = fixture()
  await act(() => result.current.start(request))
  let pending!: Promise<void>
  act(() => { pending = result.current.confirm() })
  expect(mocks.quietSave).toHaveBeenCalledTimes(1)
  useUIStore.setState({ lastProjectId: 'different-id' })
  await act(async () => {
    finish(true)
    await pending
  })
  expect(mocks.template).not.toHaveBeenCalled()
  expect(result.current.error).toMatch(/open project changed/i)
})

it('keeps the attempted name and opens only after retrying a refused create', async () => {
  mocks.template.mockRejectedValueOnce({ response: { data: { detail: 'Example creation limit reached' } } })
  const { result, onOpened } = fixture()
  await act(() => result.current.start(request))
  expect(result.current.error).toBe('Example creation limit reached')
  expect(onOpened).not.toHaveBeenCalled()
  await act(() => result.current.retry())
  expect(mocks.template.mock.calls).toEqual([[request], [request]])
  expect(onOpened).toHaveBeenCalledExactlyOnceWith('example-project-id')
})

it('refuses to write while offline and allows the same choice after reconnecting', async () => {
  const online = vi.spyOn(window.navigator, 'onLine', 'get').mockReturnValue(false)
  try {
    const { result, onOpened } = fixture()
    await act(() => result.current.start(request))
    expect(result.current.error).toMatch(/offline/i)
    expect(mocks.template).not.toHaveBeenCalled()
    online.mockReturnValue(true)
    await act(() => result.current.retry())
    expect(onOpened).toHaveBeenCalledExactlyOnceWith('example-project-id')
  } finally {
    online.mockRestore()
  }
})

it('does not apply the returned ID after the workspace changes during identification', async () => {
  let finish!: (rows: { id: string; name: string }[]) => void
  mocks.list.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { result, onOpened } = fixture()
  let pending!: Promise<void>
  act(() => { pending = result.current.start(request) })
  await waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(1))
  useUIStore.setState({ currentProject: 'Example different workspace', lastProjectId: 'example-other-id' })
  await act(async () => {
    finish([{ id: 'example-project-id', name: request.name }])
    await pending
  })
  expect(onOpened).not.toHaveBeenCalled()
  expect(useUIStore.getState().lastProjectId).toBe('example-other-id')
  expect(result.current.error).toMatch(/open project changed/i)
})

it('does not let a delayed opening retry replace a workspace selected after a failed lookup', async () => {
  mocks.list.mockRejectedValueOnce(new Error('Example list failed'))
  const { result, onOpened } = fixture()
  await act(() => result.current.start(request))
  useUIStore.setState({ currentProject: 'Example different workspace', lastProjectId: 'example-other-id' })
  await act(() => result.current.retry())
  expect(mocks.list).toHaveBeenCalledTimes(1)
  expect(mocks.template).toHaveBeenCalledTimes(1)
  expect(onOpened).not.toHaveBeenCalled()
  expect(useUIStore.getState().lastProjectId).toBe('example-other-id')
})

it('cannot reset or save a blank project when Blank is unavailable', async () => {
  const { result, onOpened } = fixture()
  await act(() => result.current.start(blankRequest))
  expect(mocks.reset).not.toHaveBeenCalled()
  expect(mocks.save).not.toHaveBeenCalled()
  expect(onOpened).not.toHaveBeenCalled()
  expect(mocks.template).not.toHaveBeenCalled()
  expect(result.current.error).toMatch(/unavailable/i)
})

it('keeps the active workspace bound on a refused Blank creation and retries the reserved operation', async () => {
  useUIStore.setState({ currentProject: 'Example active', lastProjectId: 'active-id', projectName: 'Example active' })
  mocks.template
    .mockRejectedValueOnce({ response: { status: 500, data: { detail: 'Example creation refused' } } })
    .mockResolvedValueOnce(saved)
  const { result, onOpened } = fixture([], undefined, true)
  await act(() => result.current.start(blankRequest))
  expect(mocks.reset).not.toHaveBeenCalled()
  expect(mocks.save).not.toHaveBeenCalled()
  expect(onOpened).not.toHaveBeenCalled()
  expect(useUIStore.getState()).toMatchObject({
    currentProject: 'Example active', lastProjectId: 'active-id', projectName: 'Example active',
  })
  expect(result.current.error).toContain('Example creation refused')
  await act(() => result.current.retry())
  expect(mocks.template.mock.calls).toEqual([[blankRequest], [blankRequest]])
  expect(mocks.reset).not.toHaveBeenCalled()
  expect(mocks.save).not.toHaveBeenCalled()
  expect(onOpened).toHaveBeenCalledExactlyOnceWith('example-project-id')
})
