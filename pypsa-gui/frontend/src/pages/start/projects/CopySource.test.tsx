// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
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
  render(<MemoryRouter><QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <ProjectsPage onNew={() => {}} />
  </QueryClientProvider></MemoryRouter>)
  await user.click(await screen.findByRole('button', { name: /more for Example shared name/i }))
  await user.click(screen.getByRole('menuitem', { name: 'Copy' }))
  const field = await screen.findByRole('textbox', { name: 'New name' }) as HTMLInputElement
  await waitFor(() => expect(field.value).toBe('Example shared name_copy'))
  await user.click(await screen.findByRole('button', { name: 'Save & clone' }))
  await waitFor(() => expect(calls).toEqual([
    'save Example shared name', 'load example-source-id', 'save Example shared name_copy',
  ]))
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
