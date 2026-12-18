import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { campusApi } from '../../api/campusElectrical'
import { networkApi } from '../../api/network'
import { useUIStore } from '../../store/uiStore'
import { ConnectionLimits, resetTarget } from './ConnectionLimits'

vi.mock('../flowScope/useFlowScope', () => ({ useFlowScope: () => ({ registry: { preset_label: 'Data Center Energy Hub' } }) }))

vi.mock('../../api/network', () => ({ networkApi: { getBuses: vi.fn().mockResolvedValue([
  { name: 'grid', eh_poc: true, eh_sk_mva: 250 }, { name: 'it', eh_poc: false, eh_sk_mva: 9 }]), updateBus: vi.fn(),
  getLinks: vi.fn().mockResolvedValue([]), updateLink: vi.fn() } }))
const hub = vi.hoisted(() => ({ template: null as null | { energization: unknown[] },
  // The import links as the server selects them for the connection limit (`connection_limit.links`).
  links: ['grid_import', 'h2_import'] as string[], refusal: null as string | null, note: undefined as string | undefined,
  // A staged site's schedule per link (template-e2e 02b), as the flow's connection row reads it.
  energization: undefined as undefined | { link: string, by_period: Record<string, unknown> }[] }))
vi.mock('../../api/flow', async (orig) => ({
  ...await orig<typeof import('../../api/flow')>(),
  getProjectFlow: async () => ({ run_ready: true, notes: [],
    sections: [{ section: 'connection', connection_limit: { mw: null, refusal: hub.refusal, links: hub.links, note: hub.note },
      energization: hub.energization }] }) }))
vi.mock('../../pages/hubDesign/useHubData', async (orig) => ({
  ...await orig<typeof import('../../pages/hubDesign/useHubData')>(),
  useHubTemplate: () => ({ template: hub.template, isPending: false }) }))
vi.mock('../../api/assetSchema', async (orig) => {
  const actual = await orig<typeof import('../../api/assetSchema')>()
  return { ...actual, assetSchemaApi: { ...actual.assetSchemaApi,
    units: vi.fn(async (component: string, name: string) => ({ component, name, units: name === 'h2_import' ? { p_nom: 't/h' } : {} })) } }
})
vi.mock('../../api/campusElectrical', async (orig) => {
  const actual = await orig<typeof import('../../api/campusElectrical')>()
  return { ...actual, campusApi: { ...actual.campusApi, gridReadiness: vi.fn(), setGridLimit: vi.fn(), resetGridLimit: vi.fn() } }
})

const row = (id: string, over: Record<string, unknown> = {}) => ({
  id, requirement: 'r', limit: 5, unit: 'MW/min', source: 'the template', project_value: null, verdict: 'unknown',
  assumed: false, note: null, section: 'connection',
  target: { section: 'connection', panel: null, component: 'Link', entity: 'import', field: 'connection_ramp' }, ...over,
})

function mount() {
  useUIStore.setState({ currentProject: 'Demo' })
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <ConnectionLimits /></QueryClientProvider>)
}
afterEach(() => { cleanup(); hub.template = null; hub.energization = undefined; useUIStore.setState({ uiMode: 'expert' }) })

const setting = (item: string, over: Record<string, unknown> = {}) => ({
  item, user: null, default: { value: 5, source: 'assumed', origin: 'placeholder' }, ...over })

describe('ConnectionLimits', () => {
  it('names the starting template when its label is unavailable', () => {
    expect(resetTarget({ item: 'fault_level', user: null,
      default: { value: 25, source: 'assumed', origin: 'template' } }, 'MVA')).toBe("the starting template's 25 MVA, assumed")
  })

  it('names the PQ profile ramp a reset returns to as not scaled to the connection (DC40C-RAMP)', () => {
    expect(resetTarget({ item: 'connection_ramp', user: null,
      default: { value: 30, source: 'assumed', origin: 'pq_profile', title: 'Generic assumed limits' } }, 'MW/min'))
      .toBe('30 MW/min from the PQ profile “Generic assumed limits”: assumed, not scaled to this connection')
  })

  it('lists energization, ramp, oscillation and fault level with their source and assumed tag', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('energization_peak', { unit: 'MW', limit: null, target: { section: 'connection', panel: null, component: 'Link', entity: 'import', field: 'eh_energization_mw' } }),
      row('ramp_rate', { assumed: true }), row('oscillation', { unit: '% of connection, peak-to-peak', limit: 1 }),
      row('scr') ] } as never)
    mount()
    expect((await screen.findByTestId('connection-limit-ramp_rate')).textContent).toMatch(/5\u00A0MW\/min.*\(assumed\).*the template/)
    expect(screen.getByTestId('connection-limit-oscillation').textContent).toMatch(/Oscillation band/)
    expect(screen.getByTestId('connection-limit-energization_peak').textContent).toMatch(/not known/)
    expect(screen.queryByTestId('connection-limit-scr')).toBeNull()
    expect(screen.queryByTestId('limit-editor-fault_level')).toBeNull()
  })

  it('names excluded connection rows and their reason instead of "not tagged"', async () => {
    const reason = 'off-grid: the tie is open, so the island draws nothing through the connection'
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [], excluded: [
      { id: 'ramp_rate', requirement: 'Connection ramp rate', reason },
      { id: 'energization_peak:2030', requirement: 'Energization peak 2030', reason },
      { id: 'voltage_stability_pv', requirement: 'PV', reason: 'x' }] } as never)
    mount()
    const box = await screen.findByTestId('connection-limits-excluded')
    expect(box.textContent).toContain('Connection ramp rate')
    expect(box.textContent).toContain('Energization peak 2030')
    expect(box.textContent).toContain(reason)
    expect(box.textContent).not.toContain('PV')
    expect(screen.queryByText(/No grid connection is tagged/)).toBeNull()
  })

  it('still says none is tagged when nothing is excluded either', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [], excluded: [] } as never)
    mount()
    expect(await screen.findByText(/No grid connection is tagged/)).toBeTruthy()
  })

  it('a staged project lists every energization period, not just the first', async () => {
    const t = { section: 'connection', panel: null, component: 'Link', entity: 'import', field: 'eh_energization_mw' }
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('energization_peak:2030', { unit: 'MW', limit: 20, target: t }),
      row('energization_peak:2035', { unit: 'MW', limit: 40, target: t }),
      row('energization_peak:2040', { unit: 'MW', limit: 60, target: t })] } as never)
    mount()
    const line = (await screen.findByTestId('connection-limit-energization_peak')).textContent ?? ''
    expect(line).toMatch(/2030 20\u00A0MW · 2035 40\u00A0MW · 2040 60\u00A0MW/)
    expect(line).not.toMatch(/Energization: 20\u00A0MW\b(?! ·)/)
  })

  it('Expert offers the route to the schedule; it opens the link', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('energization_peak', { unit: 'MW', limit: 8, target: { section: 'connection', panel: null, component: 'Link', entity: 'import', field: 'eh_energization_mw' } })] } as never)
    useUIStore.setState({ uiMode: 'expert' })
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Edit the energization schedule' }))
    expect(useUIStore.getState().selectedComponent).toMatchObject({ type: 'Link', name: 'import' })
  })

  it('Guided offers the same button; it opens the field drawer and stays in Guided', async () => {
    const target = { section: 'connection', panel: null, component: 'Link', entity: 'import', field: 'eh_energization_mw' }
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('energization_peak', { unit: 'MW', limit: 8, target })] } as never)
    useUIStore.setState({ uiMode: 'guided', fieldDrawer: null })
    mount()
    fireEvent.click(await screen.findByRole('button', { name: 'Edit the energization schedule' }))
    expect(useUIStore.getState().fieldDrawer).toMatchObject({ component: 'Link', entity: 'import', field: 'eh_energization_mw' })
    expect(useUIStore.getState().uiMode).toBe('guided')
  })

  it('a failed read says so, never an empty list', async () => {
    vi.mocked(campusApi.gridReadiness).mockRejectedValue(new Error('x'))
    mount()
    expect(await screen.findByTestId('connection-limits-error')).toBeTruthy()
  })

  it('saves a ramp limit with its unit, source and note, and reloads the readiness read', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('ramp_rate', { setting: setting('connection_ramp') })] } as never)
    vi.mocked(campusApi.setGridLimit).mockResolvedValue({})
    mount()
    const input = await screen.findByLabelText('Connection ramp limit value')
    expect(screen.getByText('MW/min', { selector: 'span' })).toBeTruthy()
    fireEvent.change(input, { target: { value: '12' } })
    fireEvent.change(screen.getByLabelText('Connection ramp limit source'), { target: { value: 'code' } })
    fireEvent.change(screen.getByLabelText('Connection ramp limit note'), { target: { value: 'TSO letter' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save connection ramp limit' }))
    await waitFor(() => expect(campusApi.setGridLimit).toHaveBeenCalledWith('Demo', 'connection_ramp',
      { value: 12, source: 'code', note: 'TSO letter' }))
    await waitFor(() => expect(vi.mocked(campusApi.gridReadiness).mock.calls.length).toBeGreaterThan(1))
  })

  it('refuses an out-of-range oscillation value before sending, and shows the backend 422', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('oscillation', { setting: setting('oscillation') })] } as never)
    mount()
    const input = await screen.findByLabelText('Oscillation band value')
    fireEvent.change(input, { target: { value: '150' } })
    expect((screen.getByRole('button', { name: 'Save oscillation band' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(input, { target: { value: '2' } })
    vi.mocked(campusApi.setGridLimit).mockRejectedValue({ response: { data: { detail: { error_kind: 'x', message: 'the project is locked' } } } })
    fireEvent.click(screen.getByRole('button', { name: 'Save oscillation band' }))
    expect((await screen.findByTestId('limit-error-oscillation')).textContent).toMatch(/locked/)
  })

  it('the fault level sends a source and note only, never a value', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('scr', { setting: setting('fault_level', { default: { value: null, source: 'assumed', origin: 'placeholder' } }) })] } as never)
    vi.mocked(campusApi.setGridLimit).mockResolvedValue({})
    mount()
    fireEvent.change(await screen.findByLabelText('Fault level at the connection point source'), { target: { value: 'datasheet' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save fault level at the connection point' }))
    await waitFor(() => expect(campusApi.setGridLimit).toHaveBeenCalledWith('Demo', 'fault_level', { source: 'datasheet', note: '' }))
  })

  it('Reset names what it resets to and deletes the limit', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('ramp_rate', { setting: setting('connection_ramp', {
      user: { value: 9, source: 'code', note: '' },
      default: { value: 5, source: 'code', origin: 'template' } }) })] } as never)
    vi.mocked(campusApi.resetGridLimit).mockResolvedValue({})
    mount()
    fireEvent.click(await screen.findByRole('button', { name: "Reset to the Data Center Energy Hub's 5 MW/min, grid code" }))
    await waitFor(() => expect(campusApi.resetGridLimit).toHaveBeenCalledWith('Demo', 'connection_ramp'))
  })

  it('with no limit set there is no Reset, and an unset line offers the placeholder as its start', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('ramp_rate', { setting: setting('connection_ramp') })] } as never)
    mount()
    expect(await screen.findByLabelText('Connection ramp limit value')).toHaveProperty('value', '5')
    expect(screen.queryByRole('button', { name: /^Reset/ })).toBeNull()
  })

  it('`only` narrows the list to the line a Guided to-check item points at', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('ramp_rate', { setting: setting('connection_ramp') }),
      row('oscillation', { setting: setting('oscillation') })] } as never)
    useUIStore.setState({ currentProject: 'Demo' })
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ConnectionLimits only={['oscillation']} /></QueryClientProvider>)
    expect(await screen.findByLabelText('Oscillation band value')).toBeTruthy()
    expect(screen.queryByLabelText('Connection ramp limit value')).toBeNull()
  })

  it('the fault level shows its figure from the PoC bus and routes to that bus field; ramp says what else sets a ramp', async () => {
    const bus = { section: 'connection', panel: null, component: 'Bus', entity: 'grid', field: 'eh_sk_mva' }
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('ramp_rate', { setting: setting('connection_ramp') }),
      row('scr', { target: bus, setting: setting('fault_level') })] } as never)
    useUIStore.setState({ uiMode: 'expert' })
    mount()
    expect((await screen.findByTestId('connection-limit-scr')).textContent).toMatch(/Fault level at the connection point: 250 MVA/)
    expect(screen.getByTestId('connection-limit-ramp_rate').textContent).toMatch(/optimisation's ramp is set on the connection link/)
    // The value is edited on this line; no hop to the bus.
    expect(screen.queryByRole('button', { name: 'Edit the fault level ›' })).toBeNull()
  })

  it('the fault level value is edited beside its source and written to the PoC bus', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('scr', { setting: setting('fault_level') })] } as never)
    vi.mocked(campusApi.setGridLimit).mockResolvedValue({})
    vi.mocked(networkApi.updateBus).mockResolvedValue({ name: 'grid' } as never)
    mount()
    const input = await screen.findByLabelText('Fault level at the connection point value')
    expect(input).toHaveProperty('value', '250')
    fireEvent.change(input, { target: { value: '400' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save fault level at the connection point' }))
    await waitFor(() => expect(networkApi.updateBus).toHaveBeenCalledWith('grid', expect.objectContaining({ name: 'grid', eh_sk_mva: 400 })))
    // A first save also records the limit's source and note.
    expect(campusApi.setGridLimit).toHaveBeenCalledWith('Demo', 'fault_level', { source: 'assumed', note: '' })
  })

  it('each PoC bus has its own fault level field; a non-PoC bus has none', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('scr', { setting: setting('fault_level') })] } as never)
    vi.mocked(networkApi.getBuses).mockResolvedValue([
      { name: 'a', eh_poc: true, eh_sk_mva: 300 }, { name: 'b', eh_poc: true, eh_sk_mva: 500 },
      { name: 'it', eh_poc: false, eh_sk_mva: 9 }] as never)
    vi.mocked(networkApi.updateBus).mockClear().mockResolvedValue({ name: 'b' } as never)
    mount()
    expect(await screen.findByLabelText('Fault level at the connection point value, bus a')).toHaveProperty('value', '300')
    expect(screen.queryByLabelText(/bus it/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Fault level at the connection point value, bus b'), { target: { value: '600' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save fault level at the connection point' }))
    await waitFor(() => expect(networkApi.updateBus).toHaveBeenCalledWith('b', expect.objectContaining({ eh_sk_mva: 600 })))
    expect(networkApi.updateBus).toHaveBeenCalledTimes(1)
  })

  it('with no PoC bus the line says to tag one', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('scr', { setting: setting('fault_level') })] } as never)
    vi.mocked(networkApi.getBuses).mockResolvedValue([{ name: 'it', eh_poc: false }] as never)
    mount()
    expect(await screen.findByText(/Tag a bus as the point of connection/)).toBeTruthy()
  })

  it('a fault level of 0 or less is refused and nothing is written', async () => {
    vi.mocked(networkApi.getBuses).mockResolvedValue([{ name: 'grid', eh_poc: true, eh_sk_mva: 250 }] as never)
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [row('scr', { setting: setting('fault_level') })] } as never)
    mount()
    fireEvent.change(await screen.findByLabelText('Fault level at the connection point value'), { target: { value: '0' } })
    expect(screen.getByText(/must be above 0 MVA/)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Save fault level at the connection point' }) as HTMLButtonElement).disabled).toBe(true)
  })

  // template-e2e 02: the connection limit is the import link's capacity, set here in both modes.
  it('edits the connection limit as the import link capacity, and only the import links', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([
      { name: 'grid_import', eh_role: 'grid_import', p_nom: 40 }, { name: 'ups', eh_role: '', p_nom: 9 }] as never)
    vi.mocked(networkApi.updateLink).mockClear().mockResolvedValue({ name: 'grid_import' } as never)
    useUIStore.setState({ currentProject: 'Demo' })
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ConnectionLimits only={['connection_limit']} /></QueryClientProvider>)
    const line = await screen.findByTestId('connection-limit-connection_limit')
    expect(line.textContent).toMatch(/Connection limit: 40 MW/)
    expect(screen.queryByTestId('connection-limit-ramp_rate')).toBeNull()
    expect(screen.queryByText(/No grid connection is tagged/)).toBeNull()
    const input = screen.getByLabelText('Connection limit (MW)')
    const save = screen.getByRole('button', { name: 'Save connection limit' })
    expect(save).toHaveProperty('disabled', true)
    fireEvent.change(input, { target: { value: '0' } })
    expect(screen.getByText('Connection limit: must be above 0 MW.')).toBeTruthy()
    expect(save).toHaveProperty('disabled', true)
    fireEvent.change(input, { target: { value: '45' } })
    fireEvent.click(save)
    await waitFor(() => expect(networkApi.updateLink).toHaveBeenCalledWith('grid_import', expect.objectContaining({ p_nom: 45 })))
    expect(networkApi.updateLink).toHaveBeenCalledTimes(1)
  })

  it('shows no connection limit line without an import link', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'ups', eh_role: '', p_nom: 9 }] as never)
    mount()
    expect(await screen.findByText(/No grid connection is tagged/)).toBeTruthy()
    expect(screen.queryByTestId('connection-limit-connection_limit')).toBeNull()
  })

  it('takes the import links the server selects, not the eh_role label', async () => {
    // An untagged feeder the PoC rule selects gets a line; a link only labelled grid_import does not.
    hub.links = ['poc_feed']
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([
      { name: 'poc_feed', eh_role: '', p_nom: 30 }, { name: 'old_tag', eh_role: 'grid_import', p_nom: 9 }] as never)
    try {
      mount()
      await waitFor(() => expect(screen.getAllByTestId('connection-limit-connection_limit')).toHaveLength(1))
      expect(screen.getByTestId('connection-limit-connection_limit').textContent).toMatch(/30/)
    } finally { hub.links = ['grid_import', 'h2_import'] }
  })

  it("says the server's reason when the network fixes no limit", async () => {
    hub.refusal = 'The connection limit is 0 MW: set one or choose another site type.'
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'grid_import', eh_role: 'grid_import', p_nom: 0 }] as never)
    try {
      mount()
      expect((await screen.findByTestId('connection-limit-refusal')).textContent).toBe(hub.refusal)
    } finally { hub.refusal = null }
  })

  it('says an open tie runs the site off the grid, as a note, not a fault (template-e2e 51)', async () => {
    hub.note = 'Grid connection: none, the site runs off the grid.'
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'grid_import', eh_role: 'grid_import', p_nom: 20 }] as never)
    try {
      mount()
      expect((await screen.findByTestId('connection-limit-note')).textContent).toBe(hub.note)
      expect(screen.queryByTestId('connection-limit-refusal')).toBeNull()
      // Its p_nom is a rating the site draws nothing through, never "the most the site can draw" (UX 42).
      const line = await screen.findByTestId('connection-limit-connection_limit')
      expect(line.textContent).toMatch(/^Connection rating: 20 MW/)
      expect(line.textContent).toContain(
        "The connection's rating. This site draws nothing through it while it runs off the grid.")
      expect(line.textContent).not.toMatch(/most the site can draw/)
      expect(screen.getByRole('button', { name: 'Save connection rating' })).toBeTruthy()
    } finally { hub.note = undefined }
  })

  it('shows one line per import link, named and in its own unit', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([
      { name: 'grid_import', eh_role: 'grid_import', p_nom: 40 }, { name: 'h2_import', eh_role: 'grid_import', p_nom: 2 }] as never)
    mount()
    await waitFor(() => expect(screen.getAllByTestId('connection-limit-connection_limit')).toHaveLength(2))
    const [grid, h2] = screen.getAllByTestId('connection-limit-connection_limit')
    expect(grid.textContent).toMatch(/Connection limit · Grid import: 40 MW/)
    await waitFor(() => expect(h2.textContent).toMatch(/Connection limit · H2 import: 2 t\/h/))
    expect(screen.getByLabelText('Connection limit (t/h), H2 import')).toBeTruthy()
  })

  it('on a staged site without a schedule on its link shows the limit with its reason and no editor', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('energization_peak:2027', { unit: 'MW', limit: 25 }), row('energization_peak:2030', { unit: 'MW', limit: 35 })] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'grid_import', eh_role: 'grid_import', p_nom: 35 }] as never)
    hub.template = { energization: [{ year: 2027, available_import_mw: 25 }, { year: 2030, available_import_mw: 35 }] }
    mount()
    expect((await screen.findByTestId('connection-limit-staged')).textContent).toMatch(/Set per period by the energization schedule/)
    expect(screen.queryByTestId('limit-editor-connection_limit')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Save connection limit' })).toBeNull()
  })

  it('on a staged site edits the limit per period, with the check beside it and the sentence once', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [
      row('energization_peak:2027', { unit: 'MW', limit: 25, project_value: 20, verdict: 'pass' }),
      row('energization_peak:2035', { unit: 'MW', limit: 35, project_value: 30, verdict: 'pass' })] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'grid_import', eh_role: 'grid_import', p_nom: 35 }] as never)
    hub.links = ['grid_import']
    hub.template = { energization: [{ year: 2027, available_import_mw: 25 }, { year: 2035, available_import_mw: 35 }] }
    hub.energization = [{ link: 'grid_import', by_period: { '2027': 25, '2035': { min: 30, max: 35 } } }]
    try {
      mount()
      expect((await screen.findByLabelText('Connection limit (MW), 2027')) as HTMLInputElement).toBeTruthy()
      expect(screen.getByTestId('energization-period-2035').textContent).toMatch(/2035 · varies 30–35 MW/)
      expect(screen.getAllByTestId('energization-sentence')).toHaveLength(1)
      await waitFor(() => expect(screen.getAllByTestId(/^energization-check-/)).toHaveLength(2))
      // The Energization line would repeat the check: it gives way to the rows.
      expect(screen.queryByTestId('connection-limit-energization_peak')).toBeNull()
      expect(screen.queryByTestId('connection-limit-staged')).toBeNull()
      expect(screen.queryByRole('button', { name: 'Save connection limit' })).toBeNull()
    } finally { hub.links = ['grid_import', 'h2_import'] }
  })

  it('keeps the rejected entry and opens the refusal with the label', async () => {
    vi.mocked(campusApi.gridReadiness).mockResolvedValue({ rows: [] } as never)
    vi.mocked(networkApi.getLinks).mockResolvedValue([{ name: 'grid_import', eh_role: 'grid_import', p_nom: 40 }] as never)
    vi.mocked(networkApi.updateLink).mockClear().mockRejectedValue(new Error('refused by the server'))
    mount()
    const input = await screen.findByLabelText('Connection limit (MW)')
    fireEvent.change(input, { target: { value: '55' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save connection limit' }))
    expect((await screen.findByTestId('limit-error-connection_limit')).textContent).toMatch(/^Connection limit: /)
    expect((screen.getByLabelText('Connection limit (MW)') as HTMLInputElement).value).toBe('55')
  })
})
