import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { networkApi } from '../api/network'
import Sidebar from './Sidebar'

// Finance-2 walkthrough 04: the project card reads `unsaved`, the flag the status
// bar and the destructive guards read, so a solved project with depth 0 is not "Saved".
vi.mock('../api/network', () => ({
  networkApi: {
    getMeta: vi.fn().mockResolvedValue({ bus_count: 3 }),
    undoInfo: vi.fn().mockResolvedValue({ depth: 0 }),
  },
}))
vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }))
vi.mock('../api/io', () => ({ ioApi: {} }))
vi.mock('../api/projects', () => ({
  projectsApi: {
    list: vi.fn().mockResolvedValue([]),
    save: vi.fn().mockResolvedValue({ saved: 'Fresh' }),
    importBundle: vi.fn().mockResolvedValue({ imported: 'Bundled', summary: {} }),
  },
}))
vi.mock('../api/simulation', () => ({
  simulationApi: { preflight: vi.fn().mockResolvedValue({ errors: 0, warnings: 0 }) },
}))
vi.mock('../api/solveQueue', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/solveQueue')>()
  return { ...actual, solveQueueApi: { list: vi.fn().mockResolvedValue({ jobs: [] }) } }
})
vi.mock('../api/localSettings', () => ({
  fetchLocalSettings: vi.fn().mockResolvedValue({ api_key_hint: null, log_path: '/tmp/app.log' }),
}))
vi.mock('../pages/ImportExport', () => ({ ImportZone: () => <div /> }))
// The wizard's Blank tab calls onConfirm(name) — that is the only thing the
// Sidebar hands it, so the stub exposes exactly that.
vi.mock('./NewProjectWizard', () => ({
  default: ({ onConfirm }: { onConfirm: (name: string) => void }) => (
    <button data-testid="wizard-confirm" onClick={() => onConfirm('Fresh')}>create</button>
  ),
}))
vi.mock('../components/ProjectPicker', () => ({ default: () => <div /> }))
vi.mock('../utils/projectActions', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../utils/projectActions')>()
  return {
    ...actual,
    invalidateNetworkQueries: vi.fn(),
    saveProjectQuietly: vi.fn().mockResolvedValue(undefined),
    resetBackendNetwork: vi.fn().mockResolvedValue(undefined),
    downloadProjectBundle: vi.fn(),
    abortRunningSim: vi.fn().mockResolvedValue(true),
    switchToProject: vi.fn(),
  }
})


function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter><Sidebar /></MemoryRouter></QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({
    sidebarMode: 'expanded', currentProject: 'Alpha', projectName: 'Alpha', unsavedNetwork: null,
    activeSlidePanel: null, lastSavedByProject: {},
  })
})

describe('Sidebar project card save state', () => {
  it('reads unsaved after a solve: depth 0, unsaved', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: true })
    mount()
    await waitFor(() => expect(screen.getByText('Unsaved changes')).toBeTruthy())
    expect(screen.queryByText('Saved')).toBeNull()
  })

  it('reads unsaved with edits: depth N', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 2, unsaved: true })
    mount()
    await waitFor(() => expect(screen.getByText('Unsaved changes')).toBeTruthy())
  })

  it('reads saved when clean', async () => {
    vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false })
    mount()
    await waitFor(() => expect(screen.getByText('Saved')).toBeTruthy())
    expect(screen.queryByText('Unsaved changes')).toBeNull()
  })
})
