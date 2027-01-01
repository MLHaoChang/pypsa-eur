// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import toast from 'react-hot-toast'
import { campusApi } from '../api/campusElectrical'
import * as flowApi from '../api/flow'
import { siteSceneApi } from '../api/siteScene'
import { AuthContext, type AuthContextValue } from '../auth/authContext'
import { STEPS } from '../frame/steps'
import { useLookedAtStore } from '../pages/guided/shell/lookedAt'
import { useUIStore, type SlidePanel } from '../store/uiStore'
import { STUDY_KIND } from '../utils/projectActions'
import { projectsApi } from '../api/projects'
import { PANEL_META } from './panelMeta'
import { openStep, useLastStep } from './openStep'

// The whole app inside the new page frame (VITE_NEW_FRAME=1). App's own
// children are not the subject, so they are stubs, as in the other App tests.

const { stub } = vi.hoisted(() => ({ stub: (testid: string) => ({ default: () => <div data-testid={testid} /> }) }))

vi.mock('../components/ChatPanel', () => stub('chat-stub'))
vi.mock('../layout/AppHeader', () => stub('app-header-stub'))
vi.mock('../layout/ProjectTabs', () => stub('project-tabs-stub'))
vi.mock('../layout/Sidebar', () => ({ default: () => <aside data-testid="sidebar-stub"><input aria-label="In the sidebar" /></aside> }))
vi.mock('../layout/PropertiesPanel', () => stub('properties-stub'))
vi.mock('../layout/BottomPanel', () => stub('bottom-panel-stub'))
vi.mock('../components/StatusBar', () => stub('status-bar-stub'))
vi.mock('../components/MapModeSwitcher', () => stub('map-mode-stub'))
vi.mock('../components/SnapshotPicker', () => stub('snapshot-picker-stub'))
vi.mock('../components/CommandPalette', () => stub('palette-stub'))
vi.mock('./NewSearch', () => ({ NewWindows: () => <div data-testid="search-stub" /> }))
vi.mock('../components/RescaleDialogHost', () => stub('rescale-host-stub'))
vi.mock('../components/CrashRecoveryBanner', () => stub('crash-banner-stub'))
vi.mock('../components/LockBanner', () => stub('lock-banner-stub'))
vi.mock('../components/ShortcutsHelp', () => ({ default: () => <div data-testid="shortcuts-stub" /> }))
vi.mock('../pages/TopologyCanvas', () => stub('topology-stub'))
vi.mock('../pages/MapCanvas', () => stub('map-canvas-stub'))
vi.mock('../pages/TimeSeriesManager', () => stub('timeseries-stub'))
vi.mock('../pages/SolverSettings', () => stub('solver-stub'))
vi.mock('../pages/ModelHorizon', () => stub('horizon-stub'))
vi.mock('../pages/CapacityBoundsEditor', () => stub('capacity-stub'))
vi.mock('../pages/Results', () => stub('results-stub'))
vi.mock('../pages/SnapshotsPanel', () => stub('snapshots-stub'))
vi.mock('../pages/IssuesPanel', () => stub('issues-stub'))
vi.mock('../pages/OverviewPanel', () => stub('overview-stub'))
vi.mock('../pages/ScenariosPanel', () => stub('scenarios-stub'))
vi.mock('../pages/WorkspacePanel', () => stub('workspace-stub'))
vi.mock('../pages/CompareView', () => stub('compare-stub'))
vi.mock('../pages/SolveQueuePanel', () => stub('solve-queue-stub'))
vi.mock('../pages/LocalSettings', () => stub('local-settings-stub'))

vi.mock('../auth/AuthMismatchGate', () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock('../auth/config', () => ({ authEnabled: false, getAuthEnabled: () => false, setAuthEnabled: () => {} }))

vi.mock('../api/projects', () => ({ projectsApi: { list: vi.fn().mockResolvedValue([]), load: vi.fn() } }))
vi.mock('../api/network', () => ({
  networkApi: {
    getMeta: vi.fn().mockResolvedValue({ bus_count: 1 }),
    resetNetwork: vi.fn().mockResolvedValue({}),
  },
}))
vi.mock('../api/simulation', () => ({
  simulationApi: { getStatus: vi.fn().mockResolvedValue({ running: false }) },
  createLogStream: vi.fn(() => () => {}),
}))
vi.mock('../utils/projectActions', () => ({
  STUDY_KIND: 'planning_dynamics',
  acquireProjectLock: vi.fn(),
  invalidateNetworkQueries: vi.fn(),
  stopLockHeartbeat: vi.fn(),
  switchToProject: vi.fn().mockResolvedValue(undefined),
}))

import App from '../App'

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  )
}

/** The steps wait until the kind of the project is known. */
async function renderSteps() {
  renderApp()
  await screen.findByRole('navigation', { name: 'Steps' })
}

const panel = () => useUIStore.getState().activeSlidePanel
const section = () => useUIStore.getState().activeSection
const steps = () => screen.queryByRole('navigation', { name: 'Steps' })

beforeEach(() => {
  vi.stubEnv('VITE_NEW_FRAME', '1')
  useLastStep.setState({ last: null, placeOrigin: null })
  useLookedAtStore.setState({ visits: {} })
  window.localStorage.setItem('pypsa-guide-offered:hub_design:Demo', '1')
  useUIStore.setState({ activeSlidePanel: 'hubDesign', activeSection: 'project', canvasView: 'blank', currentProject: 'Demo', lastProjectId: null, assistantDockOpen: false, readOnly: false, uiMode: 'guided' })
})
afterEach(() => { vi.unstubAllEnvs(); vi.restoreAllMocks() })

describe('steps.ts', () => {
  it('leads to every panel and every section of today, so none is lost', () => {
    const panels = STEPS.map(s => s.oldPanel).filter(Boolean).sort()
    expect(panels).toEqual(Object.keys(PANEL_META).sort())
    expect(new Set(STEPS.flatMap(s => s.oldSections ?? []))).toEqual(new Set(flowApi.FLOW_SECTIONS))
  })

  it('calls a page outside the steps by the title it has today', () => {
    for (const s of STEPS.filter(x => !x.group && !['inputs', 'library'].includes(x.id))) expect(s.name).toBe(PANEL_META[s.oldPanel as SlidePanel].title)
  })
})

describe('the app in the new frame', () => {
  it('review: isolates drafts and detached notices across signed-in actors', async () => {
    useUIStore.setState({ lastProjectId: 'demo-project-id' })
    vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({
      version: 1, revision: 7, anchor: { lat: 41, lng: -112, confirmed: true, source: 'manual' },
    })
    let refuse!: (error: Error) => void
    vi.spyOn(siteSceneApi, 'putAnchor').mockImplementation(() => new Promise((_resolve, reject) => { refuse = reject }))
    const notify = vi.spyOn(toast, 'error')
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const auth = (id: string, email: string): AuthContextValue => ({
      user: { id, email, status: 'active', is_super_admin: false, org_id: 'Example', role: 'member' },
      status: 'authenticated', isAuthenticated: true, isAdmin: false,
      login: vi.fn(), logout: vi.fn(), refresh: vi.fn(),
    })
    const app = (value: AuthContextValue) => <QueryClientProvider client={client}>
      <AuthContext.Provider value={value}><App /></AuthContext.Provider>
    </QueryClientProvider>
    const rendered = render(app(auth('first', 'first@example.test')))
    await screen.findByRole('navigation', { name: 'Steps' })
    fireEvent.click(within(steps()!).getByRole('button', { name: /Place/ }))
    fireEvent.change(await screen.findByLabelText('Latitude'), { target: { value: '42' } })
    rendered.rerender(app(auth('first', 'refreshed@example.test')))
    expect(screen.getByLabelText<HTMLInputElement>('Latitude').value).toBe('42')
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(within(steps()!).getByRole('button', { name: 'Years and load' }))
    rendered.rerender(app(auth('second', 'second@example.test')))
    fireEvent.click(within(steps()!).getByRole('button', { name: /Place/ }))
    expect((await screen.findByLabelText<HTMLInputElement>('Latitude')).value).toBe('41')
    await act(async () => refuse(new Error('First actor save failed')))
    expect(notify).not.toHaveBeenCalledWith('The place was not saved.')
    expect(screen.getByLabelText<HTMLInputElement>('Latitude').value).toBe('41')
  })

  it.each([false, true])('review: keeps Place and its visit across identity enrichment and rename (provisional rename: %s)', async renameFirst => {
    useUIStore.setState({ lastProjectId: 'Demo', openTabs: [{ name: 'Demo', lastInteractedAt: 1 }] })
    vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({
      version: 1, revision: 7, anchor: { lat: 41, lng: -112, confirmed: true, source: 'manual' },
    })
    await renderSteps()
    fireEvent.click(within(steps()!).getByRole('button', { name: /Place/ }))
    const latitude = await screen.findByLabelText<HTMLInputElement>('Latitude')
    fireEvent.change(latitude, { target: { value: '42' } })
    if (renameFirst) {
      act(() => useUIStore.getState().renameProject('Demo', 'Renamed'))
      expect((await screen.findByLabelText<HTMLInputElement>('Latitude')).value).toBe('42')
    }
    act(() => useUIStore.getState().setLastProjectId('demo-project-id'))
    expect(screen.getByLabelText<HTMLInputElement>('Latitude').value).toBe('42')
    expect(useLookedAtStore.getState().visits['demo-project-id']?.place).toBeTruthy()
    expect(useLookedAtStore.getState().visits.Demo?.place).toBeUndefined()
    if (!renameFirst) act(() => useUIStore.getState().renameProject('Demo', 'Renamed'))
    expect((await screen.findByLabelText<HTMLInputElement>('Latitude')).value).toBe('42')
    expect(useLookedAtStore.getState().visits['demo-project-id']?.place).toBeTruthy()
    expect(within(steps()!).getByRole('img', { name: 'done' })).toBeTruthy()
    act(() => useUIStore.getState().setCurrentProject('Renamed', 'different-project-id'))
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
    expect(useLookedAtStore.getState().visits['different-project-id']?.place).toBeUndefined()
  })

  it('review: keeps the draft after leaving Place and reports a detached refusal', async () => {
    useUIStore.setState({ lastProjectId: 'demo-project-id' })
    vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({
      version: 1, revision: 7, anchor: { lat: 41, lng: -112, confirmed: true, source: 'manual' },
    })
    let refuse!: (error: Error) => void
    const put = vi.spyOn(siteSceneApi, 'putAnchor').mockImplementation(() => new Promise((_resolve, reject) => { refuse = reject }))
    const notify = vi.spyOn(toast, 'error')
    vi.spyOn(campusApi, 'gridCodeSetting').mockResolvedValue({
      id: 'example', title: 'Example', source: 'default', missing: false, unreadable: null, process: null, trgc: false,
    })
    vi.spyOn(campusApi, 'gridCodes').mockResolvedValue({
      shipped: { example: 'Example', other: 'Other' }, published: [], drafts: [], documents: [], extraction_available: false,
    })
    await renderSteps()
    const open = (name: string | RegExp) => fireEvent.click(within(steps()!).getByRole('button', { name }))
    open(/Place/)
    fireEvent.change(await screen.findByLabelText('Latitude'), { target: { value: '42' } })
    fireEvent.change(screen.getByLabelText('Longitude'), { target: { value: '-111' } })
    fireEvent.click(screen.getByRole('button', { name: /climate and grid rules/i }))
    await screen.findByRole('option', { name: 'Other' })
    fireEvent.change(screen.getByLabelText('Grid code'), { target: { value: 'other' } })
    open('Years and load')
    open(/Place/)
    expect((await screen.findByLabelText<HTMLInputElement>('Latitude')).value).toBe('42')
    expect(screen.getByLabelText<HTMLInputElement>('Longitude').value).toBe('-111')
    fireEvent.click(screen.getByRole('button', { name: /climate and grid rules/i }))
    expect(screen.getByLabelText<HTMLSelectElement>('Grid code').value).toBe('other')
    expect(put).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    open('Years and load')
    await act(async () => refuse(new Error('Example connection failed')))
    expect(notify).toHaveBeenCalledWith('The place was not saved.')
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
    open(/Place/)
    expect((await screen.findByLabelText<HTMLInputElement>('Latitude')).value).toBe('42')
    expect(put).toHaveBeenCalledTimes(1)
  })

  it('review: a readable template or missing anchor does not complete Place', async () => {
    const read = vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({
      version: 1, revision: 7, anchor: { lat: 41, lng: -112, confirmed: true, source: 'example' },
    })
    await renderSteps()
    const place = () => within(steps()!).getByRole('button', { name: /Place/ })
    fireEvent.click(place())
    await screen.findByLabelText('Latitude')
    expect(within(place()).queryByRole('img', { name: 'done' })).toBeNull()
    expect(within(place()).getByText(/assumed/i)).toBeTruthy()
    read.mockResolvedValue({ version: 1, revision: 0, anchor: null })
    act(() => useUIStore.getState().setCurrentProject('Other', 'different-project-id'))
    act(() => openStep('place', 'guided'))
    expect(await screen.findByText('No place is set yet.')).toBeTruthy()
    expect(within(place()).queryByRole('img', { name: 'done' })).toBeNull()
  })

  it('opens the rebuilt Place through Steps and keeps the draft across modes', async () => {
    useUIStore.setState({ lastProjectId: 'demo-scenario' })
    const anchor = vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({
      version: 1, revision: 7, anchor: { lat: 41, lng: -112, confirmed: true, source: 'example' },
    })
    vi.spyOn(flowApi, 'getProjectFlow').mockResolvedValue({
      sections: [{ section: 'results', freshness: 'stale', label: 'Results', state: null, required: false, items: [], summary: null }],
      deferred: false, deferred_reason: null, run_ready: true, run_blocker: null,
      run_request: { optimisation: true, study: false },
      verdicts: { optimisation: { ready: true, blocker: null }, study: null }, notes: [],
      scope: {
        version: 1, groups: [], source: 'preset', preset_id: 'Example',
        options: { capacity: [], grid: [], control: [], reliability: [], commercial: [], handoff: [] },
      },
    })
    const put = vi.spyOn(siteSceneApi, 'putAnchor')
    await renderSteps()
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
    expect(useLookedAtStore.getState().visits['demo-scenario']).toBeUndefined()
    const place = () => within(steps()!).getByRole('button', { name: /Place/ })
    fireEvent.click(place())
    const heading = await screen.findByRole('heading', { level: 1, name: 'Where is it?' })
    expect(heading.closest('[data-size]')?.getAttribute('data-size')).toBe('guided')
    expect(screen.getAllByRole('main')).toHaveLength(1)
    const latitude = await screen.findByLabelText<HTMLInputElement>('Latitude')
    expect(latitude.value).toBe('41')
    expect(anchor).toHaveBeenCalledWith('Demo')
    expect(await screen.findByText('Result out of date')).toBeTruthy()
    expect(place().getAttribute('aria-current')).toBe('step')
    expect(within(place()).queryByRole('img', { name: 'done' })).toBeNull()
    expect(useLookedAtStore.getState().visits['demo-scenario']?.place).toBeTruthy()
    expect(screen.getByText('Map: not known yet.')).toBeTruthy()
    expect(screen.getByText('Template country: not known yet.')).toBeTruthy()
    fireEvent.mouseDown(latitude)
    fireEvent.change(latitude, { target: { value: '42' } })
    act(() => useUIStore.getState().setUiMode('expert'))
    expect(heading.closest('[data-size]')?.getAttribute('data-size')).toBe('expert')
    expect(screen.getByLabelText<HTMLInputElement>('Latitude').value).toBe('42')
    act(() => useUIStore.getState().setUiMode('guided'))
    expect(screen.getByLabelText<HTMLInputElement>('Latitude').value).toBe('42')
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
    expect([panel(), section()]).toEqual(['hubDesign', 'project'])
    expect(put).not.toHaveBeenCalled()
  })

  it('opens the next step without a write and leaves direct legacy panel navigation intact', async () => {
    useUIStore.setState({ lastProjectId: 'demo-scenario' })
    vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({ version: 1, revision: 0, anchor: null })
    const put = vi.spyOn(siteSceneApi, 'putAnchor')
    await renderSteps()
    fireEvent.click(within(steps()!).getByRole('button', { name: /Place/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Use the defaults and go on' }))
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
    expect(within(steps()!).getByRole('button', { name: 'Years and load' }).getAttribute('aria-current')).toBe('step')
    expect([panel(), section()]).toEqual(['hubDesign', 'loads'])
    expect(put).not.toHaveBeenCalled()
    act(() => {
      useUIStore.getState().setUiMode('expert')
      openStep('place', 'expert')
    })
    expect(await screen.findByRole('heading', { name: 'Where is it?' })).toBeTruthy()
    act(() => useUIStore.getState().setSlidePanel('library'))
    act(() => useUIStore.getState().setSlidePanel('horizon'))
    expect(await screen.findByTestId('horizon-stub')).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
  })

  it('keeps the legacy Place route with the default-off switch', async () => {
    vi.stubEnv('VITE_NEW_FRAME', '')
    useUIStore.setState({ uiMode: 'expert' })
    renderApp()
    act(() => openStep('place', 'expert'))
    expect(await screen.findByTestId('horizon-stub')).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Where is it?' })).toBeNull()
  })

  it('is not used while the switch is off', () => {
    vi.stubEnv('VITE_NEW_FRAME', '')
    renderApp()
    expect(steps()).toBeNull()
    expect(document.querySelector('[data-size]')).toBeNull()
    expect(screen.getByTestId('skip-to-main')).toBeTruthy()
  })

  it('Guided: opens each step in the panel of today and marks it', async () => {
    await renderSteps()
    const user = userEvent.setup()
    expect(screen.getAllByRole('main')).toHaveLength(1)
    for (const step of STEPS.filter(s => s.group)) {
      if (!within(steps()!).queryByRole('button', { name: step.name })) {
        await user.click(within(steps()!).getByRole('button', { name: step.group === 'goals' ? /^Your goals/ : /^Calculate/ }))
      }
      await user.click(within(steps()!).getByRole('button', { name: step.name }))
      expect([panel(), section()]).toEqual(['hubDesign', step.oldSections![0]])
      expect(steps()!.querySelector('[aria-current="step"]')?.textContent?.trim()).toBe(step.name)
    }
  })

  it('a group closed by hand stays closed until another step comes into view', async () => {
    await renderSteps()
    await userEvent.click(within(steps()!).getByRole('button', { name: 'Your site' }))
    expect(within(steps()!).queryByRole('button', { name: 'Place' })).toBeNull()
    act(() => useUIStore.getState().setActiveSection('loads'))
    expect(within(steps()!).getByRole('button', { name: 'Years and load' }).getAttribute('aria-current')).toBe('step')
  })

  it.each(['library', 'settings', 'results'] as const)('%s marks no step and folds the list to "All steps"', async page => {
    await renderSteps()
    act(() => useUIStore.getState().setSlidePanel(page))
    expect(steps()).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'All steps' }))
    expect(steps()!.querySelector('[aria-current]')).toBeNull()
    await userEvent.click(within(steps()!).getByRole('button', { name: 'Place' }))
    expect(panel()).toBe('hubDesign')
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })

  it('narrow window: the list is one button with the name of the current step', async () => {
    vi.spyOn(window, 'matchMedia').mockImplementation(query => ({ matches: query.includes('max-width: 1100px'), media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList)
    renderApp()
    expect(await screen.findByRole('button', { name: 'Place', expanded: false })).toBeTruthy()
    expect(steps()).toBeNull()
  })

  it('an open assistant folds the list, and an open menu does not come back later', async () => {
    await renderSteps()
    const dock = (open: boolean) => act(() => useUIStore.setState({ assistantDockOpen: open }))
    dock(true)
    await userEvent.click(screen.getByRole('button', { name: 'Place', expanded: false }))
    dock(false)
    expect(screen.queryByRole('button', { name: 'Place', expanded: true })).toBeNull()
    dock(true)
    expect(screen.getByRole('button', { name: 'Place', expanded: false })).toBeTruthy()
  })

  it('view only folds the list', async () => {
    await renderSteps()
    act(() => useUIStore.setState({ readOnly: true }))
    expect(steps()).toBeNull()
    expect(screen.getByRole('button', { name: 'Place', expanded: false })).toBeTruthy()
  })

  it('the panel that holds the content of a step marks that step', async () => {
    await renderSteps()
    act(() => useUIStore.getState().setSlidePanel('issues'))
    expect(within(steps()!).getByRole('button', { name: 'Check' }).getAttribute('aria-current')).toBe('step')
  })

  it.each([['Escape', {}, { activeSlidePanel: null }], ['?', {}, { shortcutsOpen: true }], ['k', { ctrlKey: true }, { paletteMode: 'all' }], ['p', { metaKey: true }, { paletteMode: 'projects' }]])('%s works on the page and not while typing', async (key, more, then) => {
    useUIStore.setState({ paletteMode: null, shortcutsOpen: false })
    await renderSteps()
    const before = useUIStore.getState()
    const field = document.body.appendChild(document.createElement('input'))
    // false: the browser's own action was stopped.
    expect(fireEvent.keyDown(field, { key, ...more })).toBe(!('ctrlKey' in more || 'metaKey' in more))
    expect(useUIStore.getState()).toMatchObject(Object.fromEntries(Object.keys(then).map(k => [k, before[k as keyof typeof before]])))
    field.remove()
    fireEvent.keyDown(document.body, { key, ...more })
    expect(useUIStore.getState()).toMatchObject(then)
  })

  it('has the new search in place of the palette', async () => {
    await renderSteps()
    expect(screen.getByTestId('search-stub')).toBeTruthy()
    expect(screen.queryByTestId('palette-stub')).toBeNull()
  })

  it('a planning → dynamics study keeps the sidebar with its own steps', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue([{ id: 'Demo', name: 'Demo', project_kind: STUDY_KIND }] as never)
    renderApp()
    const around = () => screen.getByTestId('sidebar-stub').parentElement!.className
    await waitFor(() => expect(around()).toBe('contents'))
    expect(steps()).toBeNull()
    expect(screen.queryByRole('button', { name: 'All steps' })).toBeNull()
  })

  it('without an open project there are no steps', async () => {
    act(() => useUIStore.setState({ currentProject: null }))
    renderApp()
    await act(async () => {})
    expect(steps()).toBeNull()
    expect(screen.queryByRole('button', { name: /Place|All steps/ })).toBeNull()
  })

  it('a mode switch keeps the sidebar mounted; Expert shows it with the status bar and no step list', async () => {
    renderApp()
    expect(screen.queryByTestId('status-bar-stub')).toBeNull()
    const field = screen.getByLabelText('In the sidebar')
    await userEvent.type(field, 'kept')
    act(() => useUIStore.getState().setUiMode('expert'))
    expect(screen.getByLabelText('In the sidebar')).toBe(field)
    expect((field as HTMLInputElement).value).toBe('kept')
    expect(screen.getByTestId('status-bar-stub')).toBeTruthy()
    expect(steps()).toBeNull()
  })
})
