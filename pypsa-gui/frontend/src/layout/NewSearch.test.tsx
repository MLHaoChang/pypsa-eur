// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { networkApi } from '../api/network'
import { projectsApi } from '../api/projects'
import * as catalogueApi from '../catalogue/api'
import { useGuideStore } from '../catalogue/guideStore'
import { pickAssetFor } from '../catalogue/openParameter'
import { entry } from '../catalogue/testEntries'
import CommandPalette from '../components/CommandPalette'
import { useDecisionStore } from '../pages/decision/decisionStore'
import { useUIStore } from '../store/uiStore'
import { STUDY_KIND } from '../utils/projectActions'
import { NewSearch, NewWindows } from './NewSearch'
import { useLastStep } from './openStep'

vi.mock('../api/projects')
vi.mock('../api/localSettings', async orig => ({
  ...(await orig<typeof import('../api/localSettings')>()), fetchLocalSettings: vi.fn().mockResolvedValue(null),
}))
vi.mock('../api/llmSettings', async orig => ({
  ...(await orig<typeof import('../api/llmSettings')>()), fetchLLMSettingsOrNull: vi.fn().mockResolvedValue(null),
}))
vi.mock('react-hot-toast', () => ({ default: { loading: vi.fn(() => 't1'), success: vi.fn(), error: vi.fn() } }))

function show(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><MemoryRouter>{ui}</MemoryRouter></QueryClientProvider>)
}
const options = () => screen.queryAllByRole('option').map(o => o.textContent ?? '')
const pages = () => [...(screen.queryByRole('group', { name: 'Pages' })?.querySelectorAll('[role=option]') ?? [])].map(o => o.querySelector('.font-semibold')?.textContent)
const find = async (text: string) => {
  await userEvent.type(screen.getByRole('combobox'), text)
}

beforeEach(() => {
  vi.stubEnv('VITE_NEW_FRAME', '1')
  vi.clearAllMocks()
  vi.mocked(projectsApi.list).mockResolvedValue([{ id: 'Alpha', name: 'Alpha' }, { id: 'Beta', name: 'Beta' }] as never)
  vi.mocked(projectsApi.listSnapshots).mockResolvedValue([
    { id: 'snap-1', label: 'Before tuning', bus_count: 3, snapshot_count: 24, has_results: true, created_at: new Date().toISOString() },
  ] as never)
  vi.mocked(projectsApi.restoreSnapshot).mockResolvedValue({} as never)
  useDecisionStore.setState({ active: null })
  useLastStep.setState({ last: null })
  useUIStore.setState({ paletteMode: 'all', shortcutsOpen: false, currentProject: 'Alpha', projectName: 'Alpha', uiMode: 'guided', activeSlidePanel: null })
})
afterEach(() => vi.unstubAllEnvs())

describe('NewSearch', () => {
  it('offers everything the palette of today offers', async () => {
    const old = show(<CommandPalette />)
    await screen.findByText('Before tuning')
    await waitFor(() => expect(options().some(o => o.includes('Beta'))).toBe(true))
    const titles = screen.getAllByRole('option').map(o => o.querySelector('.block')?.textContent?.trim()).filter(Boolean) as string[]
    expect(titles.length).toBeGreaterThan(10)
    old.unmount()
    show(<NewSearch />)
    await screen.findByText('Before tuning')
    await waitFor(() => expect(options().some(o => o.includes('Beta'))).toBe(true))
    for (const title of titles) expect(options().some(o => o.includes(title)), title).toBe(true)
  })

  it('opens a step where today keeps it, in Guided and in Expert, and remembers which', async () => {
    const { unmount } = show(<><main id="main-content" tabIndex={-1} /><NewSearch /></>)
    await find('Outages and maintenance')
    await userEvent.keyboard('{Enter}')
    expect(useUIStore.getState()).toMatchObject({ activeSlidePanel: 'hubDesign', activeSection: 'scenarios', paletteMode: null })
    expect(useLastStep.getState().last).toBe('outages')
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('main')))
    unmount()

    useUIStore.setState({ paletteMode: 'all', uiMode: 'expert' })
    show(<NewSearch />)
    await find('Prices and contracts')
    await userEvent.keyboard('{Enter}')
    expect(useUIStore.getState().activeSlidePanel).toBe('economics')
  })

  it('opens with the text it was asked for, once', () => {
    pickAssetFor({ plain_name: 'Emission limit' })
    const { unmount } = show(<NewSearch />)
    expect(screen.getByRole('combobox')).toHaveProperty('value', 'Emission limit')
    unmount()
    show(<NewSearch />)
    expect(screen.getByRole('combobox')).toHaveProperty('value', '')
  })

  const manyProjects = (length: number) =>
    vi.mocked(projectsApi.list).mockResolvedValue(Array.from({ length }, (_, i) => ({ id: `outages ${i}`, name: `outages ${i}` })) as never)

  it('does not speak of more when exactly as many hits fit as it keeps', async () => {
    manyProjects(50)
    useUIStore.setState({ paletteMode: 'projects' })
    show(<NewSearch />)
    await screen.findByText('outages 49')
    await find('outages')
    expect(screen.getByRole('status').textContent).toBe('50 shown')
  })

  it('keeps the pages when the other hits are cut, and says that there are more', async () => {
    manyProjects(60)
    show(<NewSearch />)
    await screen.findByText('outages 59')
    await find('outages')
    expect(pages()).toContain('Outages and maintenance')
    const projects = screen.getByRole('group', { name: 'Projects' }).querySelectorAll('[role=option]')
    expect(projects).toHaveLength(50)
    expect(screen.getByRole('status').textContent).toBe(`The best ${options().length} are shown. Type more to narrow it down.`)
  })

  it('a page that is no step does not count as the step opened last', async () => {
    useLastStep.setState({ last: 'outages' })
    show(<NewSearch />)
    await find('All inputs')
    await userEvent.keyboard('{Enter}')
    expect(useUIStore.getState().paletteMode).toBeNull()
    expect(useLastStep.getState().last).toBe('outages')
  })

  it('keeps the explanation of a value that the project has none of, and names one way where there is one', async () => {
    vi.spyOn(networkApi, 'getGenerators').mockResolvedValue([])
    vi.spyOn(catalogueApi, 'fetchCatalogue').mockResolvedValue({ version: 'v', functions: [], asset_types: [], groups: [], entries: [
      entry({ id: 'generator.p_nom', plain_name: 'Capacity' }),
      entry({ id: 'globalconstraint.constant', plain_name: 'Emission limit', scope: 'GlobalConstraint' }),
    ] })
    const { unmount } = show(<NewSearch />)
    await find('capacity')
    await screen.findByText('None in this project', { exact: false })
    await userEvent.keyboard('{Shift>}{Enter}{/Shift}')
    expect(useGuideStore.getState().view).toEqual({ kind: 'entry', id: 'generator.p_nom' })
    unmount()

    useUIStore.setState({ paletteMode: 'all' })
    show(<NewSearch />)
    await find('emission limit')
    await screen.findByText('Emission limit')
    expect(screen.queryByText(/for its explanation/)).toBeNull()
    await userEvent.keyboard('{Enter}')
    expect(useGuideStore.getState().view).toEqual({ kind: 'entry', id: 'globalconstraint.constant' })
  })

  it('offers no step without a project, and only the pages that fit a study', async () => {
    useUIStore.setState({ currentProject: null })
    const { unmount } = show(<NewSearch />)
    expect(pages()).toEqual(['Library'])
    unmount()

    vi.mocked(projectsApi.list).mockResolvedValue([{ id: 'Alpha', name: 'Alpha', project_kind: STUDY_KIND }] as never)
    useUIStore.setState({ currentProject: 'Alpha' })
    show(<NewSearch />)
    await waitFor(() => expect(pages()).toEqual(['Library', 'Planning → dynamics']))
  })

  it('offers the decision study only in the project that it belongs to', async () => {
    show(<NewSearch />)
    await waitFor(() => expect(pages()).not.toContain('Planning → dynamics'))
    expect(pages()).not.toContain('Decision study')
    useDecisionStore.setState({ active: { project: 'Alpha' } as never })
    await waitFor(() => expect(pages()).toContain('Decision study'))
  })

  it('Ctrl P: projects only', async () => {
    useUIStore.setState({ paletteMode: 'projects' })
    show(<NewSearch />)
    expect(screen.getByRole('dialog', { name: 'Switch project' })).toBeTruthy()
    await screen.findByRole('option', { name: /Beta/ })
    expect(screen.getAllByRole('group').map(g => g.getAttribute('aria-label'))).toEqual(['Projects'])
  })

  it('asks before a saved version replaces the network', async () => {
    show(<NewSearch />)
    await userEvent.click(await screen.findByText('Before tuning'))
    expect(projectsApi.restoreSnapshot).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog').textContent).toMatch(/replace|overwrit|unsaved/i)
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(projectsApi.restoreSnapshot).not.toHaveBeenCalled()

    useUIStore.setState({ paletteMode: 'all' })
    await userEvent.click(await screen.findByText('Before tuning'))
    await userEvent.click(screen.getByRole('button', { name: /restore/i }))
    await waitFor(() => expect(projectsApi.restoreSnapshot).toHaveBeenCalledExactlyOnceWith('Alpha', 'snap-1'))
  })
})

describe('NewWindows', () => {
  it('shows the list when asked and closes it', async () => {
    useUIStore.setState({ shortcutsOpen: true, paletteMode: null })
    show(<NewWindows />)
    expect(screen.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeTruthy()
    // Guided has no sidebar to fold, and the window has the size of the mode.
    expect(screen.queryByText('Fold or unfold the sidebar')).toBeNull()
    act(() => useUIStore.setState({ uiMode: 'expert' }))
    expect(screen.getByText('Fold or unfold the sidebar').closest('[data-size]')?.getAttribute('data-size')).toBe('expert')
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(useUIStore.getState().shortcutsOpen).toBe(false)
  })
})
