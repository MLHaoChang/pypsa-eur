// ux-general walkthrough 02: the sidebar is a named landmark in both its
// expanded and icon forms, so a screen-reader landmark list does not show an
// unnamed "complementary" region.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Sidebar from './Sidebar'
import { useUIStore } from '../store/uiStore'

vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false } }),
}))
vi.mock('../hooks/useLocalSettings', () => ({ useLocalSettingsAvailable: () => false }))
vi.mock('../api/projects')

function renderSidebar() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><Sidebar /></MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(cleanup)

describe('Sidebar landmark', () => {
  it.each(['expanded', 'icon'] as const)('is named when %s', (mode) => {
    useUIStore.setState({ sidebarMode: mode })
    renderSidebar()
    expect(screen.getByRole('complementary', { name: 'Project sidebar' })).toBeTruthy()
  })
})
