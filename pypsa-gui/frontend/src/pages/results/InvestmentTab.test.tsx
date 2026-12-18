// The Results → Investment tab shell (IC P3 WP3.5): completeness chips from the
// commercial results, a keyboard-reachable section switcher, and the bill
// summary. A missing result (204 → null) is "not established", never zero.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { commercialApi, NoCommercialConfigError, SolverInFlightError } from '../../api/commercial'
import { networkApi } from '../../api/network'
import InvestmentTab from './InvestmentTab'
import { expectAllButtonsNamed } from '../../test-utils/accessibleName'
import { returnToOrigin } from '../../layout/flowNavigation'

vi.mock('../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/commercial')>()
  return { ...actual, commercialApi: { ...actual.commercialApi,
    getBilling: vi.fn(), getValueFlowsResult: vi.fn(), getCommercial: vi.fn(), getPocState: vi.fn(),
    saveSiteConnection: vi.fn() } }
})
// The Site connection form (IC U1 follow-up b) lists the network's Links.
vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getLinks: vi.fn(),
    getBuses: vi.fn().mockResolvedValue([]), getGenerators: vi.fn().mockResolvedValue([]) } }
})
// The P4 sections (WP4.7) read the finance routes; the tab tests only switch to them.
vi.mock('../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi,
    getFinance: vi.fn().mockResolvedValue({ finance: null, digest: 'd', status: 'not_set' }),
    getInvestmentCase: vi.fn().mockResolvedValue(null), getReport: vi.fn().mockResolvedValue(null) } }
})

const BILLING = {
  summary: { _: { total: 1234.5, total_supported: 1234.5,
                  per_item: { energy: 1000.25, demand: 234.25 } } },
  flags: [], contracts: { lines: [], flags: [], retail: {} },
  gap_summary: { gates: [], periods: {} }, per_period: {}, gap: {}, provenance: {},
}
const FLOWS = { status: 'ok', conservation_ok: true, participants: [], periods: {} }

function renderTab() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><InvestmentTab /></QueryClientProvider>)
}

const ROOT = { poc_link: 'import', export_link: 'export', timezone: 'Europe/Berlin' }
const LINKS = [
  { name: 'import', bus0: 'grid', bus1: 'poc', p_min_pu: 0 },
  { name: 'export', bus0: 'poc', bus1: 'grid', p_min_pu: 0 },
]

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(commercialApi.getCommercial).mockResolvedValue(ROOT as never)
  vi.mocked(commercialApi.getPocState).mockResolvedValue({ poc_link: 'import', open: false })
  vi.mocked(networkApi.getLinks).mockResolvedValue(LINKS as never)
})
afterEach(() => { cleanup(); vi.mocked(commercialApi.getBilling).mockReset()
                  vi.mocked(commercialApi.getValueFlowsResult).mockReset() })

describe('InvestmentTab', () => {
  it('shows the completeness of the bill, the participants and conservation', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(BILLING as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('data-status')).toBe('ok'))
    await waitFor(() => expect(screen.getByTestId('ic-section-participants').getAttribute('data-status')).toBe('ok'))
    await waitFor(() => expect(screen.getByTestId('ic-section-conservation').getAttribute('data-status')).toBe('ok'))
  })

  it('reads a missing result as not established, never as zero', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(
      { status: 'not_established', reason: 'no participants' } as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('data-status')).toBe('not_established'))
    await waitFor(() => expect(screen.getByTestId('ic-section-participants').getAttribute('data-status')).toBe('not_established'))
    // Plain labels and plain status words, never the raw ids (UX assessment Q7).
    expect(screen.getByTestId('ic-section-bill').textContent).toBe('Bill: not established')
    expect(screen.getByTestId('ic-section-participants').textContent).toBe('Participants: not established')
    expect(screen.getByTestId('ic-section-conservation').textContent).toBe('Value-flow balance: not established')
  })

  it('shows unknown bill amounts as not established, never 0', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue({ ...BILLING,
      summary: { _: { total: null, total_supported: null, per_item: { energy: null } },
                 '2040': null } } as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('data-status')).toBe('not_established'))
    fireEvent.click(await screen.findByRole('tab', { name: 'Bill' }))
    const table = await screen.findByTestId('ic-bill-table')
    expect(within(table).getAllByText('not established')).toHaveLength(3)
    expect(table.textContent).not.toMatch(/€|\b0\.00\b/)
  })

  it('a bill missing one period is not ok', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue({ ...BILLING,
      summary: { '2030': BILLING.summary._, '2040': null } } as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('title')).toMatch(/2040/))
    expect(screen.getByTestId('ic-section-bill').getAttribute('data-status')).toBe('not_established')
  })

  it('shows the participants read only, with one link to edit them in section 7e (K1)', async () => {
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    useUIStore.setState({ uiMode: 'expert', economicsTabRequest: null })
    renderTab()
    const panel = await screen.findByRole('tabpanel')
    const link = await within(panel).findByTestId('ic-participants-edit-link')
    expect(link.textContent).toBe('Edit in section 7 ›')
    expect(within(panel).queryAllByRole('textbox')).toEqual([])
    expect(within(panel).queryAllByRole('spinbutton')).toEqual([])
    expect(within(panel).queryAllByRole('combobox')).toEqual([])
    fireEvent.click(link)
    expect(useUIStore.getState().economicsTabRequest).toBe('parties')
    expect(useUIStore.getState().activeSection).toBe('commercial')
    expect(useUIStore.getState().flowReturn?.label).toBe('Participants')
  })

  it('in Guided, "Edit in section 7 ›" opens section 7 in place, with Back to Participants', async () => {
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    useUIStore.setState({ uiMode: 'guided', economicsTabRequest: null, flowReturn: null })
    renderTab()
    fireEvent.click(await screen.findByTestId('ic-participants-edit-link'))
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('guided')
    expect(ui.activeSlidePanel).toBe('hubDesign')
    expect(ui.activeSection).toBe('commercial')
    expect(ui.flowReturn?.label).toBe('Participants')
    // Back shows Investment case › Participants again, not Results' first tab.
    expect(ui.flowReturn?.resultsBack).toEqual({ tab: 'investment', section: 'participants' })
  })

  it('in Guided, Back from section 7 shows Results › Investment case › Participants again', async () => {
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'results', activeSection: 'results',
                          economicsTabRequest: null, flowReturn: null, resultsTabRequest: null })
    renderTab()
    fireEvent.click(await screen.findByTestId('ic-participants-edit-link'))
    returnToOrigin()
    const ui = useUIStore.getState()
    expect(ui.activeSlidePanel).toBe('results')
    expect(ui.resultsTabRequest).toBe('investment')
    expect(ui.resultsSectionRequest).toBe('participants')
  })

  it('says when there is no result, when it failed, and when the config is invalid', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(null)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-participants-state').textContent).toMatch(/solve/))
    cleanup()
    vi.mocked(commercialApi.getValueFlowsResult).mockRejectedValue(new Error('boom'))
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-participants-state').textContent).toMatch(/could not be loaded/i))
    cleanup()
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(
      { status: 'value_flows_invalid', reason: 'participants: not a list' } as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-participants').getAttribute('data-status')).toBe('failed'))
    expect(screen.getByTestId('ic-participants-state').textContent).toMatch(/do not validate/)
  })

  it('names a failed conservation check', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(BILLING as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(
      { ...FLOWS, conservation_ok: false } as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-conservation').getAttribute('data-status')).toBe('failed'))
  })

  it('lists the bill per item on the Bill section', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(BILLING as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    fireEvent.click(await screen.findByRole('tab', { name: 'Bill' }))
    const table = await screen.findByTestId('ic-bill-table')
    expect(within(table).getByText('energy')).toBeTruthy()
    expect(within(table).getByText('demand')).toBeTruthy()
  })

  it('switches sections with the arrow keys and names every button', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(BILLING as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    const { container } = renderTab()
    const first = await screen.findByRole('tab', { name: 'Participants' })
    expect(first.getAttribute('aria-selected')).toBe('true')
    fireEvent.keyDown(first, { key: 'ArrowRight' })
    expect(screen.getByRole('tab', { name: 'Bill' }).getAttribute('aria-selected')).toBe('true')
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Bill' }), { key: 'End' })
    expect(screen.getByRole('tab', { name: 'Business case' }).getAttribute('aria-selected')).toBe('true')
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Business case' }), { key: 'Home' })
    expect(first.getAttribute('aria-selected')).toBe('true')
    // aria-controls only on the selected tab: it must point at a panel in the DOM.
    for (const tab of screen.getAllByRole('tab')) {
      const id = tab.getAttribute('aria-controls')
      if (id) expect(document.getElementById(id)).not.toBeNull()
    }
    expectAllButtonsNamed(container)
  })
})


describe('InvestmentTab billing failures', () => {
  it('a failed bill is failed, never "solve first"', async () => {
    vi.mocked(commercialApi.getBilling).mockRejectedValue(new Error('500'))
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('data-status')).toBe('failed'))
    fireEvent.click(await screen.findByRole('tab', { name: 'Bill' }))
    expect((await screen.findByTestId('ic-bill-error')).textContent).toMatch(/could not be loaded/i)
  })

  it('a solve in flight says so', async () => {
    vi.mocked(commercialApi.getBilling).mockRejectedValue(new SolverInFlightError('busy'))
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('title')).toMatch(/solve is running/))
  })
})


describe('InvestmentTab site connection (audit #13: one editor, in Connection & grid)', () => {
  it('a project with no commercial config gets a line that opens Connection & grid, not a form', async () => {
    vi.mocked(commercialApi.getCommercial).mockResolvedValue(null)
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(null)
    useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'results' })
    const { container } = renderTab()
    const line = await screen.findByTestId('ic-site-connection-needed')
    expect(line.textContent).toMatch(/needs the site connection\./)
    expect(screen.queryByTestId('site-connection-form')).toBeNull()
    expectAllButtonsNamed(container)
    fireEvent.click(within(line).getByRole('button', { name: /Set it in Connection & grid/ }))
    expect(useUIStore.getState().activeSection).toBe('connection')
    expect(useUIStore.getState().activeSlidePanel).toBe('campusElectrical')
  })

  it('a result that says there is no commercial config shows the same line', async () => {
    vi.mocked(commercialApi.getBilling).mockRejectedValue(new NoCommercialConfigError('set it up'))
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    expect(await screen.findByTestId('ic-site-connection-needed')).toBeTruthy()
    expect(screen.queryByTestId('site-connection-form')).toBeNull()
    await waitFor(() => expect(screen.getByTestId('ic-section-bill').getAttribute('title'))
      .toMatch(/site connection/i))
  })

  it('Guided: the line opens the panel in place, over the card', async () => {
    vi.mocked(commercialApi.getCommercial).mockResolvedValue(null)
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(null)
    useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'results' })
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: /Connection & grid/ }))
    expect(useUIStore.getState().uiMode).toBe('guided')
    expect(useUIStore.getState().fieldDrawer?.panel).toBe('campusElectrical')
  })

  it('a set connection is a read-only summary with a link, and no form', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(BILLING as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    renderTab()
    const summary = await screen.findByTestId('site-connection-summary')
    expect(summary.textContent).toMatch(/import/)
    expect(summary.textContent).toMatch(/export/)
    expect(summary.textContent).toMatch(/Europe\/Berlin/)
    expect(screen.queryByTestId('site-connection-form')).toBeNull()
    expect(screen.getByRole('button', { name: /Edit in Connection & grid/ })).toBeTruthy()
  })
})

// E3 (Economics in Expert): the inputs are also edited under Expert → Economics;
// the tab says so on its input sections and opens that panel. Guided has no
// Economics step, so it never shows the link.
describe('InvestmentTab → Economics', () => {
  beforeEach(() => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(BILLING as never)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
  })
  afterEach(() => useUIStore.setState({ uiMode: 'expert', activeSlidePanel: null }))

  it('holds no model-input editors: the sections are results and the business case, with one link to Commercial & parties', async () => {
    useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'results' })
    renderTab()
    const names = screen.getAllByRole('tab').map(t => t.textContent)
    // The business case's lines are its own inputs, not solve inputs (UX ruling, DCBC Q3).
    expect(names).toEqual(['Participants', 'Bill', 'Investment case', 'Business case'])
    expect((await screen.findByTestId('ic-edit-in-economics')).textContent)
      .toMatch(/set in Commercial & parties/)
    expect(screen.queryByRole('button', { name: /Define participants/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Open Commercial & parties' }))
    expect(useUIStore.getState().activeSlidePanel).toBe('economics')
    expect(useUIStore.getState().activeSection).toBe('commercial')
  })

  it('Guided: the link goes to the Guided section-7 card, not to Expert', async () => {
    useUIStore.setState({ uiMode: 'guided', activeSlidePanel: 'results' })
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: 'Open Commercial & parties' }))
    expect(useUIStore.getState().uiMode).toBe('guided')
    expect(useUIStore.getState().activeSection).toBe('commercial')
    expect(useUIStore.getState().activeSlidePanel).toBe('hubDesign')
  })

  it('shows an island with an open PoC: no connection, tariff or export to set (H4)', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    vi.mocked(commercialApi.getPocState).mockResolvedValue({ poc_link: 'subsea_tie', open: true })
    renderTab()
    expect((await screen.findByTestId('ic-island')).textContent).toMatch(
      /^Island: no grid in operation; compared with the island as it stands today\. The tie subsea_tie is open/)
    expect(screen.queryByTestId('site-connection-summary')).toBeNull()
    expect(screen.queryByTestId('ic-site-connection-needed')).toBeNull()
  })

  it('keeps the editors while the PoC state is unknown (a solve holds the network)', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(FLOWS as never)
    vi.mocked(commercialApi.getPocState).mockResolvedValue(
      { poc_link: 'subsea_tie', open: null, reason: 'network_busy' })
    renderTab()
    expect(await screen.findByTestId('site-connection-summary')).toBeTruthy()
    expect(screen.queryByTestId('ic-island')).toBeNull()
  })

  // IPP ticket 05: `requestResultsTab('investment', 'case')` opens a section.
  it('opens on a requested section once, and clears the request', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(null)
    useUIStore.getState().requestResultsTab('investment', 'case')
    renderTab()
    expect(screen.getByRole('tab', { name: 'Investment case' }).getAttribute('aria-selected')).toBe('true')
    await waitFor(() => expect(useUIStore.getState().resultsSectionRequest).toBeNull())
    fireEvent.click(screen.getByRole('tab', { name: 'Bill' }))
    expect(screen.getByRole('tab', { name: 'Bill' }).getAttribute('aria-selected')).toBe('true')
    useUIStore.getState().clearResultsTabRequest()
  })

  it('a section requested while mounted switches to it', async () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(null)
    renderTab()
    useUIStore.getState().requestResultsTab('investment', 'case')
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Investment case' })
      .getAttribute('aria-selected')).toBe('true'))
    expect(useUIStore.getState().resultsSectionRequest).toBeNull()
    useUIStore.getState().clearResultsTabRequest()
  })

  it('no section: opens on Participants as before', () => {
    vi.mocked(commercialApi.getBilling).mockResolvedValue(null)
    vi.mocked(commercialApi.getValueFlowsResult).mockResolvedValue(null)
    useUIStore.getState().requestResultsTab('investment')
    expect(useUIStore.getState().resultsSectionRequest).toBeNull()
    renderTab()
    expect(screen.getByRole('tab', { name: 'Participants' }).getAttribute('aria-selected')).toBe('true')
    useUIStore.getState().clearResultsTabRequest()
  })
})
