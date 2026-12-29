// CHAT-COPY-1: overwriting a project also replaces its chat history, so the
// wizard sends `force` only after it showed the overwrite warning, and it warns
// about an empty project too, because that can still hold a conversation.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import NewProjectWizard from './NewProjectWizard'
import { projectsApi } from '../api/projects'
import { networkApi } from '../api/network'
import type { ProjectInfo } from '../api/types'

vi.mock('../api/projects')
vi.mock('../api/network', () => ({ networkApi: { undoInfo: vi.fn() } }))

const project = (name: string, bus_count: number): ProjectInfo => ({
  id: `id-${name}`, name, created_at: '2026-01-01T00:00:00',
  has_solver_config: true, bus_count, snapshot_count: 24, objective: null,
})
const PROJECTS = [
  project('source', 5), project('empty', 0), { ...project('worn', 0), details_unreadable: true },
]
const onConfirm = vi.fn()

function renderTab(initialTab: 'blank' | 'clone') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <NewProjectWizard existingProjects={PROJECTS} onConfirm={onConfirm} onClose={() => {}}
        isPending={false} initialTab={initialTab} />
    </QueryClientProvider>,
  )
}

// In one step: the Clone tab refills its suggested name as soon as the field is empty.
function typeName(name: string) {
  fireEvent.change(screen.getAllByRole('textbox').at(-1)!, { target: { value: name } })
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(projectsApi.list).mockResolvedValue(PROJECTS)
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false })
  vi.mocked(projectsApi.save).mockRejectedValue(new Error('stop here'))
})

it.each([
  ['empty', 'Overwrite & Create', true],
  ['fresh', 'Create blank project', false],
])('Blank onto "%s": %s', async (name, button, overwrite) => {
  renderTab('blank')
  typeName(name)
  expect(screen.queryByText(/including its chat history/) !== null).toBe(overwrite)
  await userEvent.click(screen.getByRole('button', { name: button }))
  expect(onConfirm).toHaveBeenCalledWith(name, overwrite)
})

it.each([
  ['empty', 'Overwrite & Clone', true],
  ['fresh', 'Duplicate project', false],
])('Duplicate onto "%s": %s', async (name, button, overwrite) => {
  renderTab('clone')
  await userEvent.click(await screen.findByRole('button', { name: /^source/ }))
  typeName(name)
  expect(screen.queryByText(/including its chat history/) !== null).toBe(overwrite)
  await userEvent.click(screen.getByRole('button', { name: button }))
  await waitFor(() => expect(projectsApi.save).toHaveBeenCalledWith(name, overwrite, true, undefined, true))
})

it.each(['blank', 'clone'] as const)('%s onto a project that cannot be read says it may hold data', async tab => {
  renderTab(tab)
  if (tab === 'clone') {
    expect((await screen.findByRole('button', { name: /^worn/ })).textContent).toBe('wornIts details cannot be read')
    await userEvent.click(screen.getByRole('button', { name: /^source/ }))
  }
  typeName('worn')
  const warning = screen.getByText(/including its chat history/).textContent
  expect(warning).toContain('A project named worn already exists. Its details cannot be read, so it may hold data.')
  expect(warning).not.toContain('0 buses')
  typeName('empty')
  expect(screen.getByText(/including its chat history/).textContent).toContain('already exists with 0 buses.')
})
