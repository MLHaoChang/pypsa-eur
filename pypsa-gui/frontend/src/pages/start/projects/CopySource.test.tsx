// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import toast from 'react-hot-toast'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { networkApi } from '../../../api/network'
import { projectsApi } from '../../../api/projects'
import type { ProjectInfo } from '../../../api/types'
import NewProjectWizard from '../../../layout/NewProjectWizard'
import { useUIStore } from '../../../store/uiStore'
import { ProjectsPage } from './ProjectsPage'

vi.mock('../../../api/projects')
vi.mock('../../../api/network', () => ({ networkApi: { undoInfo: vi.fn() } }))

const source: ProjectInfo = {
  id: 'example-source-id', name: 'Example shared name', owner_email: 'example-a@invalid.test',
  created_at: '2026-02-05', has_solver_config: false, bus_count: 0, snapshot_count: 0, objective: null,
}
const other: ProjectInfo = {
  ...source, id: 'example-other-id', owner_email: 'example-b@invalid.test', my_access: 'view',
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.resetAllMocks()
  useUIStore.setState({ currentProject: null, lastProjectId: null, readOnly: false })
})

it('retains unsaved edits when copying the selected active row by ID despite a duplicate display name', async () => {
  useUIStore.setState({ currentProject: source.name, lastProjectId: source.id, readOnly: false })
  vi.mocked(projectsApi.list).mockResolvedValue([source, other])
  vi.mocked(projectsApi.listUnclaimed).mockResolvedValue([])
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 1, unsaved: true })
  const calls: string[] = []
  vi.mocked(projectsApi.load).mockImplementation(async id => { calls.push(`load ${id}`); return {} as never })
  vi.mocked(projectsApi.save).mockImplementation(async name => {
    calls.push(`save ${name}`)
    return { saved: name } as never
  })
  const user = userEvent.setup()
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  query.setQueryData(['projects'], [source, other])
  render(<MemoryRouter><QueryClientProvider client={query}>
    <ProjectsPage onNew={() => {}} />
  </QueryClientProvider></MemoryRouter>)
  await user.click(await screen.findByRole('button', { name: /more for Example shared name/i }))
  await user.click(screen.getByRole('menuitem', { name: 'Copy' }))
  const field = await screen.findByRole('textbox', { name: 'New name' }) as HTMLInputElement
  await waitFor(() => expect(field.value).toBe('Example shared name_copy'))
  expect(screen.getByText('Example shared name · example-a@invalid.test')).toBeTruthy()
  await user.click(await screen.findByRole('button', { name: 'Save & clone' }))
  await waitFor(() => expect(calls).toEqual([
    'save Example shared name', 'load example-source-id', 'save Example shared name_copy',
  ]))
  expect(projectsApi.save).toHaveBeenNthCalledWith(1, source.name, false, true, source.name)
  expect(projectsApi.save).toHaveBeenNthCalledWith(2, 'Example shared name_copy', false, true, undefined, true)
})

it('keeps the existing source picker and name-based duplicate flow without a fixed source', async () => {
  vi.mocked(projectsApi.list).mockResolvedValue([source])
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false })
  vi.mocked(projectsApi.load).mockResolvedValue({} as never)
  vi.mocked(projectsApi.save).mockImplementation(async name => ({ saved: name }) as never)
  const user = userEvent.setup()
  render(<MemoryRouter><QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <NewProjectWizard existingProjects={[source]} initialTab="clone" isPending={false}
      onClose={() => {}} onConfirm={() => {}} />
  </QueryClientProvider></MemoryRouter>)
  expect(screen.getByRole('dialog', { name: 'New project' })).toBeTruthy()
  const field = screen.getByRole('textbox', { name: 'New name' }) as HTMLInputElement
  expect(field.disabled).toBe(true)
  await user.click(await screen.findByRole('button', { name: /Example shared name/ }))
  expect(field.value).toBe('Example shared name_copy')
  await user.click(screen.getByRole('button', { name: 'Duplicate project' }))
  await waitFor(() => expect(projectsApi.save).toHaveBeenCalledWith(
    'Example shared name_copy', false, true, undefined, true,
  ))
  expect(projectsApi.load).toHaveBeenCalledExactlyOnceWith('Example shared name')
})

function showFixed(project: ProjectInfo = source, projects = [source, other]) {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  query.setQueryData(['projects'], projects)
  return render(<MemoryRouter><QueryClientProvider client={query}>
    <NewProjectWizard existingProjects={projects} fixedCloneProject={project} isPending={false}
      onClose={() => {}} onConfirm={() => {}} />
  </QueryClientProvider></MemoryRouter>)
}

it.each(['already known', 'found at confirmation'] as const)(
  'blocks a dirty name-only binding shared by two projects when ambiguity is %s', async phase => {
    useUIStore.setState({ currentProject: source.name, lastProjectId: source.name })
    vi.mocked(projectsApi.list).mockResolvedValue([source, other])
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 1, unsaved: true })
    const couldSubmit = phase === 'found at confirmation'
    if (couldSubmit) vi.mocked(networkApi.undoInfo).mockResolvedValueOnce({ depth: 0, unsaved: false })
    const toastError = vi.spyOn(toast, 'error').mockReturnValue('')
    const user = userEvent.setup()
    showFixed()
    if (couldSubmit) {
      await user.click(await screen.findByRole('button', { name: 'Duplicate project' }))
      await waitFor(() => expect(toastError).toHaveBeenCalledWith(
        expect.stringContaining('Save the open project before copying a project with the same name.'),
        expect.anything(),
      ))
    }
    expect((await screen.findByRole('alert')).textContent).toContain('Save the open project before copying')
    expect((screen.getByRole('button', { name: 'Duplicate project' }) as HTMLButtonElement).disabled).toBe(true)
    expect(projectsApi.load).not.toHaveBeenCalled()
    expect(projectsApi.save).not.toHaveBeenCalled()
    expect(useUIStore.getState().currentProject).toBe(source.name)
  },
)

it.each([
  ['another same-name ID', other.id, false, 'Discard changes & clone'],
  ['read-only source', source.id, true, 'Save & clone'],
] as const)('copies %s without writing to the open source', async (_scenario, id, readOnly, button) => {
  useUIStore.setState({ currentProject: source.name, lastProjectId: id ?? null, readOnly })
  vi.mocked(projectsApi.list).mockResolvedValue([source, other])
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 1, unsaved: true })
  vi.mocked(projectsApi.load).mockResolvedValue({} as never)
  vi.mocked(projectsApi.save).mockResolvedValue({ saved: 'Example shared name_copy' } as never)
  const user = userEvent.setup()
  showFixed()
  await user.click(await screen.findByRole('button', { name: button }))
  await waitFor(() => expect(projectsApi.save).toHaveBeenCalledExactlyOnceWith(
    'Example shared name_copy', false, true, undefined, true,
  ))
  expect(projectsApi.load).toHaveBeenCalledExactlyOnceWith(source.id)
})

it.each([['stable ID', source.id], ['legacy name', undefined]] as const)(
  'rejects the source display name as a destination and loads by %s', async (_identity, id) => {
    const fixed = { ...source, id }
    vi.mocked(projectsApi.list).mockResolvedValue([fixed])
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false })
    vi.mocked(projectsApi.load).mockResolvedValue({} as never)
    vi.mocked(projectsApi.save).mockResolvedValue({ saved: 'Example copy' } as never)
    const user = userEvent.setup()
    showFixed(fixed, [fixed])
    const name = await screen.findByRole('textbox', { name: 'New name' })
    fireEvent.change(name, { target: { value: source.name } })
    expect((screen.getByRole('button', { name: 'Overwrite & Clone' }) as HTMLButtonElement).disabled).toBe(true)
    expect(projectsApi.load).not.toHaveBeenCalled()
    fireEvent.change(name, { target: { value: 'Example copy' } })
    await user.click(screen.getByRole('button', { name: 'Duplicate project' }))
    await waitFor(() => expect(projectsApi.save).toHaveBeenCalledExactlyOnceWith(
      'Example copy', false, true, undefined, true,
    ))
    expect(projectsApi.load).toHaveBeenCalledExactlyOnceWith(id ?? source.name)
  },
)

it('keeps the active binding when the guarded source save is refused', async () => {
  useUIStore.setState({ currentProject: source.name, lastProjectId: source.id ?? null })
  vi.mocked(projectsApi.list).mockResolvedValue([source, other])
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 1, unsaved: true })
  vi.mocked(projectsApi.save).mockRejectedValueOnce({ response: { status: 409, data: {
    detail: { error_kind: 'project_binding_changed', message: 'Open binding changed' },
  } } })
  const toastError = vi.spyOn(toast, 'error').mockReturnValue('')
  const user = userEvent.setup()
  showFixed()
  await user.click(await screen.findByRole('button', { name: 'Save & clone' }))
  await waitFor(() => expect(toastError).toHaveBeenCalledWith(
    'Clone failed: Open binding changed', expect.anything(),
  ))
  expect(projectsApi.save).toHaveBeenCalledExactlyOnceWith(source.name, false, true, source.name)
  expect(projectsApi.load).not.toHaveBeenCalled()
  expect(useUIStore.getState().currentProject).toBe(source.name)
  expect(useUIStore.getState().lastProjectId).toBe(source.id)
})
