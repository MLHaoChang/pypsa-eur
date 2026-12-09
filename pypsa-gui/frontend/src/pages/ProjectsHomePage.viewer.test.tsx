// A viewer's card says so before the project is opened (project-viewer-role),
// and offers no edit menu. Both come from the row's `my_access`, the field the
// backend sends; an editor's row (or one with no access field) shows neither.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ProjectInfo } from '../api/types'
import ProjectsHomePage from './ProjectsHomePage'
import { localAdminUser } from '../auth/localMode'

const authState = { user: localAdminUser(), logout: vi.fn() }
const authMode = { authEnabled: false }
const rows = vi.hoisted(() => ({ list: [] as unknown[] }))

vi.mock('../auth/AuthProvider', () => ({ useAuth: () => authState, useIsSuperAdmin: () => true }))
vi.mock('../auth/AuthModeProvider', () => ({ useAuthMode: () => authMode }))
vi.mock('../api/projects', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/projects')>()
  return {
    ...actual,
    projectsApi: {
      ...actual.projectsApi,
      list: vi.fn(async () => rows.list),
      listUnclaimed: vi.fn(async () => []),
    },
  }
})

const base: ProjectInfo = {
  id: '1', name: 'x', created_at: '2026-09-01T00:00:00Z', has_solver_config: false,
  bus_count: 0, snapshot_count: 0, objective: null, parent_project: null,
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ProjectsHomePage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => cleanup())

describe('a viewer\'s card', () => {
  it('shows a View only badge and no menu, and an editor\'s card neither', async () => {
    rows.list = [
      { ...base, id: '1', name: 'Shared with me', my_access: 'view', owner_email: 'owner@example.com' },
      { ...base, id: '2', name: 'Mine', my_access: 'edit' },
      { ...base, id: '3', name: 'Old row' },
    ]
    renderPage()
    const shared = (await screen.findByText('Shared with me')).closest('article')!
    const badge = within(shared).getByText('View only')
    expect(badge.getAttribute('title')).toContain('owner@example.com')
    expect(within(shared).queryByRole('button', { name: /menu|actions|more/i })).toBeNull()
    for (const name of ['Mine', 'Old row']) {
      const card = screen.getByText(name).closest('article')!
      expect(within(card).queryByText('View only')).toBeNull()
      expect(within(card).getByRole('button', { name: /menu|actions|more/i })).toBeTruthy()
    }
  })
})
