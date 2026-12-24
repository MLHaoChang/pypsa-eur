// Q10 (UX assessment 2026-10-05) moved Settings from the sidebar's SIMULATION
// group to a header button (SettingsButton.tsx); these tests moved with it, and
// a last block pins that the sidebar no longer carries the row.
//
// Fix round 1, item (3) — Task 15's Settings nav row gates on
// `useLocalSettingsAvailable() || useLLMSettingsAvailable()`,
// but no test ever exercised the llm-reachable-only branch: every existing
// mock left `fetchLLMSettingsOrNull` unmocked (→ a real, failing network
// call → unreachable), so the OR always happened to resolve via
// local-settings alone. That leaves the entire point of the OR — a web
// deployment where local-settings 404s but a super-admin can still reach
// AssistantModelSettings — uncovered. This file pins that branch, plus the
// existing local-only and both-unavailable branches for a complete matrix.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { fetchLocalSettings, type LocalSettingsState } from '../api/localSettings'
import { fetchLLMSettingsOrNull, type LLMSettingsPayload } from '../api/llmSettings'
import Sidebar from './Sidebar'
import SettingsButton from './SettingsButton'
import { setAuthEnabled } from '../auth/config'

vi.mock('../api/network', () => ({
  networkApi: { getMeta: vi.fn().mockResolvedValue({ bus_count: 3 }) },
}))
vi.mock('../api/io', () => ({ ioApi: {} }))
vi.mock('../api/projects', () => ({
  projectsApi: { list: vi.fn().mockResolvedValue([]), save: vi.fn() },
}))
vi.mock('../api/simulation', () => ({
  simulationApi: { preflight: vi.fn().mockResolvedValue({ ok: true, errors: 0, warnings: 0, issues: [] }) },
}))
vi.mock('../api/solveQueue', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/solveQueue')>()
  return { ...actual, solveQueueApi: { list: vi.fn().mockResolvedValue({ jobs: [] }) } }
})
vi.mock('../api/localSettings', async (orig) => ({
  ...(await orig<typeof import('../api/localSettings')>()),
  fetchLocalSettings: vi.fn(),
}))
vi.mock('../api/llmSettings', async (orig) => ({
  ...(await orig<typeof import('../api/llmSettings')>()),
  fetchLLMSettingsOrNull: vi.fn(),
}))
vi.mock('../pages/ImportExport', () => ({ ImportZone: () => <div /> }))
vi.mock('./NewProjectWizard', () => ({ default: () => <div /> }))
vi.mock('../components/ProjectPicker', () => ({ default: () => <div /> }))
vi.mock('../utils/projectActions', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../utils/projectActions')>()
  return {
    ...actual,
    invalidateNetworkQueries: vi.fn(),
    saveProjectQuietly: vi.fn(),
    resetBackendNetwork: vi.fn(),
    downloadProjectBundle: vi.fn(),
    abortRunningSim: vi.fn(),
    switchToProject: vi.fn(),
  }
})

const LOCAL_STATE: LocalSettingsState = { key_set: false, key_hint: null, key_redactable: null, log_path: '/tmp/app.log', projects_root: '/tmp/projects' }
const LLM_PAYLOAD: LLMSettingsPayload = {
  active_profile_id: 'anthropic-sonnet',
  profiles: [],
  presets: [],
}

function renderSidebar() {
  // `retryDelay: 0` matters: `useLLMSettings` sets its OWN `retry: 2`, which
  // overrides the client's `retry: false`, but it sets no `retryDelay` — so
  // without this an error case spends ~3s in exponential backoff and the
  // assertion runs before `isError` settles. The retry COUNT is the hook's
  // deliberate choice; the wall-clock delay is not what these tests are about.
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, retryDelay: 0 } },
  })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Sidebar />
        <SettingsButton />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

// The desktop build (auth_enabled false) is the one that reads local settings (N15).
beforeEach(() => {
  setAuthEnabled(false)
  cleanup()
  vi.clearAllMocks()
  useUIStore.setState({
    sidebarMode: 'expanded',
    currentProject: 'Demo',
    projectName: 'Demo',
    activeSlidePanel: null,
    assistantDockOpen: false,
  })
})

describe('Settings button — gates on EITHER surface (Task 15)', () => {
  it('is absent when neither local-settings nor llm-settings is reachable', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(null)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
    renderSidebar()

    // Confirms the sidebar actually rendered before asserting absence.
    await screen.findByText('Solver settings')
    expect(screen.queryByRole('button', { name: 'Settings' })).toBeNull()
  })

  it('is present when ONLY local-settings is reachable (desktop app, pre-existing branch)', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(LOCAL_STATE)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
    renderSidebar()

    expect(await screen.findByRole('button', { name: 'Settings' })).toBeTruthy()
  })

  it('is present when ONLY llm-settings is reachable — a web super-admin, local-settings 404s', async () => {
    // The branch nothing previously covered: every other test in this suite
    // left fetchLLMSettingsOrNull unmocked, so it always resolved false and
    // this leg of the OR was never actually exercised.
    vi.mocked(fetchLocalSettings).mockResolvedValue(null)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(LLM_PAYLOAD)
    renderSidebar()

    expect(await screen.findByRole('button', { name: 'Settings' })).toBeTruthy()
  })
})

// C-11 — the two-layer outage state was unreachable on exactly the
// deployment it was written for.
//
// `useLLMSettingsAvailable` was `data != null`, and `data` is null on BOTH
// "not for you" (403/404, which `fetchLLMSettingsOrNull` maps to null) and a
// genuine outage (5xx/network, which surfaces as `isError`). Only the first
// should hide the door. On a web deployment — local-settings 404s, so this is
// the only gate — an llm-settings 500 hid the Settings row entirely, and with
// `staleTime: Infinity` and no refetch-on-focus it stayed hidden for the rest
// of the session. The outage copy built inside AssistantModelSettings could
// never be seen by the person it was written for.
describe('Settings button — an OUTAGE must not hide the door (C-11)', () => {
  it('is present when llm-settings ERRORS on a web deployment', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(null)
    vi.mocked(fetchLLMSettingsOrNull).mockRejectedValue(new Error('500'))
    renderSidebar()

    await screen.findByText('Solver settings')
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Settings' })).not.toBeNull()
    })
  })

  it('stays absent for a member the route simply is not for', async () => {
    // DISCRIMINATION — a 403 maps to a RESOLVED null, not an error. That is
    // "not for you", and the row must stay hidden; widening the gate must not
    // start showing an empty pane to every ordinary member.
    vi.mocked(fetchLocalSettings).mockResolvedValue(null)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
    renderSidebar()

    await screen.findByText('Solver settings')
    expect(screen.queryByRole('button', { name: 'Settings' })).toBeNull()
  })
})

describe('Settings button — keeps its place while loading', () => {
  it.each([
    ['desktop', () => vi.mocked(fetchLocalSettings), LOCAL_STATE],
    ['web super-admin', () => vi.mocked(fetchLLMSettingsOrNull), LLM_PAYLOAD],
  ])('%s: the same button is there unseen, then shown', async (_who, route, answer) => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(null)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
    let reply: (value: never) => void = () => {}
    route().mockReturnValue(new Promise(resolve => { reply = resolve }) as never)
    renderSidebar()
    await screen.findByText('Solver settings')
    const place = screen.getByTestId('header-settings')
    expect(screen.queryByRole('button', { name: 'Settings' })).toBeNull()
    reply(answer as never)
    expect(await screen.findByRole('button', { name: 'Settings' })).toBe(place)
  })
})

describe('Q10 — Settings is a header control, not a SIMULATION row', () => {
  it('the sidebar carries no Settings row even when settings are reachable', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(LOCAL_STATE)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(LLM_PAYLOAD)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter><Sidebar /></MemoryRouter>
      </QueryClientProvider>,
    )
    await screen.findByText('Solver settings')
    expect(screen.queryByText(/^Settings$/)).toBeNull()
  })

  it('opens and closes the Settings pane', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(LOCAL_STATE)
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
    renderSidebar()
    const btn = await screen.findByRole('button', { name: 'Settings' })
    btn.click()
    await waitFor(() => expect(useUIStore.getState().activeSlidePanel).toBe('settings'))
    btn.click()
    await waitFor(() => expect(useUIStore.getState().activeSlidePanel).toBeNull())
  })
})

// Issue 49: the shared key and model settings are only asked for by a super-admin.
vi.mock('../auth/AuthProvider', async (orig) => ({
  ...(await orig<typeof import('../auth/AuthProvider')>()),
  useIsSuperAdmin: () => true,
}))
