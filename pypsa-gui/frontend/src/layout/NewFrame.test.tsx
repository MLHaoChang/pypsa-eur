// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FLOW_SECTIONS } from '../api/flow'
import { STEPS } from '../frame/steps'
import { useUIStore, type SlidePanel } from '../store/uiStore'
import { STUDY_KIND } from '../utils/projectActions'
import { projectsApi } from '../api/projects'
import { PANEL_META } from './panelMeta'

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
vi.mock('./NewSearch', () => ({ NewSearch: () => <div data-testid="search-stub" />, OpenShortcuts: () => null }))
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
  window.localStorage.setItem('pypsa-guide-offered:hub_design:Demo', '1')
  useUIStore.setState({ activeSlidePanel: 'hubDesign', activeSection: 'project', canvasView: 'blank', currentProject: 'Demo', assistantDockOpen: false, readOnly: false, uiMode: 'guided' })
})
afterEach(() => { vi.unstubAllEnvs(); vi.restoreAllMocks() })

describe('steps.ts', () => {
  it('leads to every panel and every section of today, so none is lost', () => {
    const panels = STEPS.map(s => s.oldPanel).filter(Boolean).sort()
    expect(panels).toEqual(Object.keys(PANEL_META).sort())
    expect(new Set(STEPS.flatMap(s => s.oldSections ?? []))).toEqual(new Set(FLOW_SECTIONS))
  })

  it('calls a page outside the steps by the title it has today', () => {
    for (const s of STEPS.filter(x => !x.group && !['inputs', 'library'].includes(x.id))) expect(s.name).toBe(PANEL_META[s.oldPanel as SlidePanel].title)
  })
})

describe('the app in the new frame', () => {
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
