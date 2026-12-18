// The template tab offers the IEEE 39-bus network (increment 5, D3): it is
// gridspine's own detailed grid built by gridspine's own producer, so a
// project made from it, solved and saved, is a valid dispatch source for a
// planning → dynamics study. The card must be there and must create from the
// backend template id the router registers — nothing else about the tab is
// pinned here.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import NewProjectWizard, { type NewProjectTab } from './NewProjectWizard'
import { projectsApi } from '../api/projects'
import { OWN_SITE_TILE } from '../pages/hubDesign/cards/GenericSiteForm'
import { ioApi } from '../api/io'
import { useUIStore } from '../store/uiStore'
import { fetchLocalSettings, type LocalSettingsState } from '../api/localSettings'
import { setAuthEnabled } from '../auth/config'

vi.mock('../api/projects')
vi.mock('../api/network', () => ({ networkApi: { undoInfo: vi.fn() } }))
vi.mock('../api/gridspine', () => ({ gridspineApi: { createStudy: vi.fn() } }))
vi.mock('../api/io', () => ({ ioApi: { importNetcdf: vi.fn() } }))
vi.mock('../api/localSettings', async (orig) => ({
  ...(await orig<typeof import('../api/localSettings')>()),
  fetchLocalSettings: vi.fn().mockResolvedValue(null),
}))

function renderWizard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <NewProjectWizard existingProjects={[]} onConfirm={() => {}} onClose={() => {}} isPending={false} initialTab="template" />
    </QueryClientProvider>,
  )
}

// The desktop build (auth_enabled false) is the one that reads local settings (N15).
beforeEach(() => { vi.clearAllMocks(); setAuthEnabled(false) })

describe('NewProjectWizard — templates', () => {
  it('offers the IEEE 39-bus network and creates from its backend template id', async () => {
    vi.mocked(projectsApi.createFromTemplate).mockResolvedValue({ imported: 'IEEE 39-Bus (New England)', summary: { buses: 39 } } as never)
    renderWizard()
    const card = screen.getByRole('button', { name: /IEEE 39-Bus \(New England\)/ })
    expect(card.textContent).toContain('dispatch source')
    await userEvent.click(card)
    await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalledWith('ieee39'))
  })
})

// DC 22: a data-centre tile opens its setup form under it; Create sends dc_load.
describe('NewProjectWizard — data-centre form', () => {
  it('opens the form instead of creating, then creates with a dc_load', async () => {
    vi.mocked(projectsApi.createFromTemplate).mockResolvedValue({ imported: 'DC', summary: { buses: 3 } } as never)
    renderWizard()
    await userEvent.click(screen.getByRole('button', { name: /^Data Center Energy Hub(?! \(staged)/ }))
    expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('dc-form-create'))
    await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalled())
    const [id, , params] = vi.mocked(projectsApi.createFromTemplate).mock.calls[0]
    expect(id).toBe('eh_datacenter')
    // te 20 S2: an untouched form leaves every default to the template, so it reads as assumed.
    expect(params).toEqual({ dc_load: {} })
  })

  it('sends a helper the user turned on, and only that one (te 20 S2; DC COH 05)', async () => {
    vi.mocked(projectsApi.createFromTemplate).mockResolvedValue({ imported: 'DC', summary: { buses: 3 } } as never)
    renderWizard()
    await userEvent.click(screen.getByRole('button', { name: /^Data Center Energy Hub(?! \(staged)/ }))
    await userEvent.click(screen.getByTestId('dc-form-layout'))
    await userEvent.click(screen.getByTestId('dc-form-create'))
    await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalled())
    expect(vi.mocked(projectsApi.createFromTemplate).mock.calls[0][2]).toEqual({ dc_load: { layout: expect.any(Object) } })
  })
})

// G2 (UX review note 10): the generic site is a card in this tab, not a new
// tab. te 20 (TE2E-20-EDIT-1): its form opens under the tile, as a data
// centre's does, so an Expert user creates eh_site without leaving Expert.
describe('NewProjectWizard — set up your own site', () => {
  it.each(['expert', 'guided'] as const)('opens the form under the tile in %s and creates eh_site there', async mode => {
    const formJson = (await import('../pages/hubDesign/siteFormFixture.json')).default
    vi.mocked(projectsApi.getSiteTemplateForm).mockResolvedValue(formJson as never)
    vi.mocked(projectsApi.createFromTemplate).mockResolvedValue({ imported: 'Site', summary: { buses: 3 } } as never)
    // An explicit choice: an implicit Expert user lands in Guided after any template (tested below).
    useUIStore.setState({ uiMode: mode, uiModeExplicit: true, activeSlidePanel: null })
    const onClose = vi.fn()
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <NewProjectWizard existingProjects={[]} onConfirm={() => {}} onClose={onClose} isPending={false} initialTab="template" />
      </QueryClientProvider>,
    )
    const tile = screen.getByTestId('wizard-template-own-site')
    expect(tile.textContent).toContain(OWN_SITE_TILE)
    await userEvent.click(tile)
    expect(tile.getAttribute('aria-expanded')).toBe('true')
    expect(onClose).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('site-create'))
    await waitFor(() => expect(projectsApi.createFromTemplate).toHaveBeenCalled())
    expect(vi.mocked(projectsApi.createFromTemplate).mock.calls[0][0]).toBe('eh_site')
    expect(useUIStore.getState().uiMode).toBe(mode)
    // No jump to the Guided panel: what follows is any template's own landing.
    expect(useUIStore.getState().activeSlidePanel).not.toBe('hubDesign')
  })

  it('puts a create refusal on the inline form, label first, not in a toast', async () => {
    const formJson = (await import('../pages/hubDesign/siteFormFixture.json')).default
    vi.mocked(projectsApi.getSiteTemplateForm).mockResolvedValue(formJson as never)
    vi.mocked(projectsApi.createFromTemplate).mockRejectedValue({ response: { status: 422, data: { detail: {
      code: 'site_params_invalid', field: 'connection_mw', message: 'Connection limit (MW): must be above 0' } } } })
    useUIStore.setState({ uiMode: 'expert' })
    renderWizard()
    await userEvent.click(screen.getByTestId('wizard-template-own-site'))
    await userEvent.click(await screen.findByTestId('site-create'))
    const alert = await screen.findByRole('alert')
    expect(screen.getByTestId('wizard-site-form').contains(alert)).toBe(true)
    expect(alert.textContent).toBe('Connection limit (MW): must be above 0')
  })

  it('Cancel closes the form and creates nothing', async () => {
    const formJson = (await import('../pages/hubDesign/siteFormFixture.json')).default
    vi.mocked(projectsApi.getSiteTemplateForm).mockResolvedValue(formJson as never)
    renderWizard()
    await userEvent.click(screen.getByTestId('wizard-template-own-site'))
    await screen.findByTestId('site-create')
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByTestId('wizard-site-form')).toBeNull()
    expect(projectsApi.createFromTemplate).not.toHaveBeenCalled()
  })
})

// Obstacle 2 (guided-mode spec §2.6): creating a project from /projects left
// the user on /projects — the success handlers set the current project but
// neither added a tab nor opened the workbench. Template, From-file and Clone
// now `addTab` (parity with Sidebar.newProjectMut) and, off /app, navigate to
// `/app?project=<name>`.
describe('NewProjectWizard — a created project opens the workbench', () => {
  let where = ''
  function Where() {
    const loc = useLocation()
    where = loc.pathname + loc.search
    return null
  }
  function renderAt(path: string, tab: NewProjectTab, existing: { name: string }[] = []) {
    window.history.pushState({}, '', path)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="*" element={<>
              <Where />
              <NewProjectWizard existingProjects={existing as never} onConfirm={() => {}}
                onClose={() => {}} isPending={false} initialTab={tab} />
            </>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  // setCurrentProject also appends a tab, so the call itself is what is
  // pinned (parity with Sidebar.newProjectMut), not the resulting list.
  const realAddTab = useUIStore.getState().addTab
  const addTab = vi.fn((name: string) => realAddTab(name))
  beforeEach(() => {
    addTab.mockClear()
    useUIStore.setState({ openTabs: [], addTab })
    vi.mocked(projectsApi.createFromTemplate).mockResolvedValue(
      { imported: 'IEEE 39-Bus (New England)', summary: { buses: 39 } } as never)
  })
  afterEach(() => {
    window.history.pushState({}, '', '/')
    useUIStore.setState({ addTab: realAddTab })
  })

  it('template, from /projects: adds a tab and navigates to /app?project=<name>', async () => {
    renderAt('/projects', 'template')
    await userEvent.click(screen.getByRole('button', { name: /IEEE 39-Bus \(New England\)/ }))
    await waitFor(() => expect(where).toBe('/app?project=IEEE%2039-Bus%20(New%20England)'))
    expect(addTab).toHaveBeenCalledWith('IEEE 39-Bus (New England)')
  })

  it('template, from /app: adds a tab and does not navigate', async () => {
    renderAt('/app', 'template')
    await userEvent.click(screen.getByRole('button', { name: /IEEE 39-Bus \(New England\)/ }))
    await waitFor(() => expect(addTab).toHaveBeenCalledWith('IEEE 39-Bus (New England)'))
    expect(where).toBe('/app')
  })

  it('from file (.nc), from /projects: adds a tab and navigates', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue([])
    vi.mocked(ioApi.importNetcdf).mockResolvedValue({ buses: 3 } as never)
    vi.mocked(projectsApi.save).mockResolvedValue({ saved: 'grid' } as never)
    renderAt('/projects', 'file')
    const input = document.querySelector('input[type=file]') as HTMLInputElement
    await userEvent.upload(input, new File(['x'], 'grid.nc'))
    await waitFor(() => expect(where).toBe('/app?project=grid'))
    expect(addTab).toHaveBeenCalledWith('grid')
  })

  it('clone, from /projects: adds a tab and navigates', async () => {
    const src = { id: 'id-src', name: 'src', created_at: '2026-01-01T00:00:00',
      has_solver_config: true, bus_count: 5, snapshot_count: 24, objective: null }
    vi.mocked(projectsApi.list).mockResolvedValue([src] as never)
    vi.mocked(projectsApi.load).mockResolvedValue({} as never)
    vi.mocked(projectsApi.save).mockResolvedValue({ saved: 'src_copy' } as never)
    renderAt('/projects', 'clone', [src])
    await userEvent.click(await screen.findByRole('button', { name: /^src/ }))
    await userEvent.click(await screen.findByRole('button', { name: 'Duplicate project' }))
    await waitFor(() => expect(where).toBe('/app?project=src_copy'))
    expect(addTab).toHaveBeenCalledWith('src_copy')
  })
})

// P30 (B6): the Blank tab's "Saved to" line shows the directory the backend
// actually saves into (`GET /local-settings` → `projects_root`, local mode
// only). A hosted deployment answers 404 (mapped to null by
// `fetchLocalSettings`) and a failed read shows nothing: no line, rather
// than a path that is not true.
describe('NewProjectWizard — where a blank project is saved (P30 B6)', () => {
  function renderBlank(existing: { name: string; bus_count: number }[] = []) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <NewProjectWizard existingProjects={existing as never} onConfirm={() => {}} onClose={() => {}}
          isPending={false} initialTab="blank" />
      </QueryClientProvider>,
    )
  }
  const STATE: LocalSettingsState = { key_set: false, key_hint: null, key_redactable: null,
    log_path: '/data/pypsa-gui.log', projects_root: '/home/me/Documents/PyPSA Studio/Projects' }

  it("shows the backend's root", async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(STATE)
    renderBlank()
    const line = await screen.findByTestId('new-project-saved-to')
    expect(line.textContent).toBe(
      'Saved in a folder named after the project, under /home/me/Documents/PyPSA Studio/Projects/')
    expect(screen.queryByText(/pypsa-gui\/backend\/projects/)).toBeNull()
  })

  // P30 gate B6-1: the backend's allocator (`safe_names.unique_dir_name`)
  // changes some names — `Grid` beside `grid` is saved in `Grid (2)`,
  // `Study.` in `Study`, `CON` in `CON_` — so the line never names the folder.
  it('never names a folder the allocator may change (Grid beside grid)', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(STATE)
    renderBlank([{ name: 'grid', bus_count: 0 }])
    const input = screen.getByPlaceholderText('my_project')
    await userEvent.clear(input)
    await userEvent.type(input, 'Grid')
    const line = await screen.findByTestId('new-project-saved-to')
    expect(line.textContent).not.toMatch(/\/Grid\/?$/)
    expect(line.textContent).not.toContain('Projects/Grid')
    expect(line.textContent).toBe(
      'Saved in a folder named after the project, under /home/me/Documents/PyPSA Studio/Projects/')
  })

  it('no line in hosted mode (the route 404s → null)', async () => {
    vi.mocked(fetchLocalSettings).mockResolvedValue(null)
    renderBlank()
    await waitFor(() => expect(fetchLocalSettings).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByTestId('new-project-saved-to')).toBeNull()
    expect(screen.queryByText(/Saved to/)).toBeNull()
  })

  it('no line when the query fails', async () => {
    vi.mocked(fetchLocalSettings).mockRejectedValue(new Error('Network Error'))
    renderBlank()
    await waitFor(() => expect(fetchLocalSettings).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByTestId('new-project-saved-to')).toBeNull()
    expect(screen.queryByText(/Saved to/)).toBeNull()
  })
})

// UX overhaul S7 (findings P2, P3): one vocabulary for creating a project, and
// template cards in plain words.
describe('NewProjectWizard — entry copy (UX S7)', () => {
  it('names its tabs with the same words as the projects page cards', async () => {
    const { CREATE_LABEL } = await import('./newProjectVocabulary')
    renderWizard()
    for (const kind of ['blank', 'template', 'file', 'clone', 'study', 'decision'] as const) {
      expect(screen.getByRole('button', { name: new RegExp(`^${CREATE_LABEL[kind]}$`) })).toBeTruthy()
    }
  })

  it('shows no developer path and no internal pack id on the template cards', () => {
    renderWizard()
    const body = document.body.textContent ?? ''
    expect(body).not.toMatch(/project_templates/)
    expect(body).not.toMatch(/weak_flexible|strong_grid/)
  })

  it('does not call the Belgian grid both 5 nodes and 10 buses', () => {
    renderWizard()
    const card = screen.getByRole('button', { name: /Belgium Grid/ })
    expect(card.textContent).not.toMatch(/5 nodes/)
  })
})
