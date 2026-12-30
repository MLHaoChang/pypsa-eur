// DC chain 31 PR B (GK B (83) condition 5): a scenario-bundle future is not an
// ordinary project. The picker leaves it out; it opens from its base's
// "Three futures" node in the Scenarios tree. A study fork is unchanged.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { projectsApi } from '../api/projects'
import ProjectPicker from './ProjectPicker'

vi.mock('../api/projects')

const row = (name: string, extra: Record<string, unknown> = {}) => ({
  name, created_at: '2026-01-01T00:00:00', has_solver_config: true, bus_count: 3, snapshot_count: 24, ...extra,
})

beforeEach(() => {
  vi.mocked(projectsApi.list).mockResolvedValue([
    row('site'),
    row('site-future-1', { parent_project: 'site', bundle_owned: true, owner_bundle_id: 'b1' }),
    row('site-opt-bess_1h', { parent_project: 'site', study_owned: true, owner_study_name: 'Battery' }),
  ] as never)
})
afterEach(() => cleanup())

it('leaves a bundle future out and keeps the base and a study fork', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ProjectPicker currentProject={null} onPick={vi.fn()} /></QueryClientProvider>)
  expect(await screen.findByText('site')).toBeTruthy()
  expect(screen.getByText('site-opt-bess_1h')).toBeTruthy()
  expect(screen.queryByText('site-future-1')).toBeNull()
})

it('says so where the details of a project cannot be read, and still offers to open it', async () => {
  vi.mocked(projectsApi.list).mockResolvedValue([
    row('site'), row('worn', { bus_count: 0, details_unreadable: true }),
  ] as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><ProjectPicker currentProject={null} onPick={vi.fn()} /></QueryClientProvider>)
  const worn = (await screen.findByText('worn')).closest('button')!
  expect(worn.textContent).toContain('Its details cannot be read')
  expect(worn.textContent).not.toContain('0 buses')
  expect(worn.disabled).toBe(false)
})
