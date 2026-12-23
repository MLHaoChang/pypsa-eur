// The grid-code section of the campus electrical panel (plan C10). It holds
// the panel to the backend's contract:
// - the upload sends the file as multipart field `file`, and a refusal shows inline;
// - extraction is offered only when the backend has a key, and its refusals show inline;
// - each limit is shown with its clause, tag, page and quote, and the two
//   warnings (quote not found, value not stated) appear on the right rows;
// - Confirm, Save and Publish send what the backend expects;
// - a delete asks first, and a publish or delete refreshes the study's profile picker.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { CampusState, GridCodeDraft, GridCodeList } from '../api/campusElectrical'
import CampusElectricalPanel from './campusTestParts'

const store = vi.hoisted(() => ({ currentProject: 'Hub A' as string | null }))
vi.mock('../store/uiStore', () => ({
  // improvePrefill subscribes to the store at import (#1757).
  useUIStore: Object.assign((sel: (s: { currentProject: string | null }) => unknown) => sel({ currentProject: store.currentProject }), { subscribe: () => () => {} }),
}))

const api = vi.hoisted(() => ({
  state: vi.fn(), draft: vi.fn(), save: vi.fn(), run: vi.fn(),
  gridCodes: vi.fn(), uploadGridCodeDocument: vi.fn(), deleteGridCodeDocument: vi.fn(),
  gridCodeSetting: vi.fn(), setGridCodeSetting: vi.fn(),
  extractGridCode: vi.fn(), newGridCodeDraft: vi.fn(), getGridCodeDraft: vi.fn(),
  saveGridCodeDraft: vi.fn(), deleteGridCodeDraft: vi.fn(), confirmGridCodeLimit: vi.fn(),
  publishGridCode: vi.fn(), getPublishedGridCode: vi.fn(), deletePublishedGridCode: vi.fn(),
  library: vi.fn(), saveLibrary: vi.fn(), resetLibrary: vi.fn(),
}))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const DOC_ID = 'a'.repeat(64)
const DOC = { id: DOC_ID, sha256: DOC_ID, filename: 'vde-ar-n-4110.pdf', size: 1234567, uploaded_at: '2026-10-05T08:00:00+00:00', pages: 12 }
const YAML = 'campus:\n  pcc: {bus: GRID}\n'
const DRAFT_YAML = 'title: VDE\nvoltage_bands: []\n'

const state: CampusState = {
  campus_yaml: YAML, skipped: [],
  profiles: { eu_rfg_dcc_ce: 'EU RfG', vde_4110: 'VDE-AR-N 4110 (draft)' },
  settings: null, results: null, stale: false, hub_cost: null, hub_cost_reason: null,
}

const list = (over: Partial<GridCodeList> = {}): GridCodeList => ({
  shipped: { eu_rfg_dcc_ce: 'EU RfG' },
  published: [], drafts: [], documents: [DOC], extraction_available: true,
  ...over,
})

const draft = (over: Partial<GridCodeDraft> = {}): GridCodeDraft => ({
  id: 'vde_4110',
  yaml: DRAFT_YAML,
  profile: {
    title: 'VDE-AR-N 4110',
    voltage_bands: [{
      kv_min: 0, kv_max: 110, v_min: 0.9, v_max: 1.1, clause: 'Section 5.2.1', source: 'extracted',
      page: 14, quote: 'The voltage at the connection point shall stay between 90 % and 110 %',
    }],
    q_range_demand: {
      value: 0.33, clause: 'Section 5.7.3', source: 'extracted', page: 20,
      quote: 'a power factor between 0,95 inductive and 0,95 capacitive',
    },
    rvc_limit_pct: { value: 3, clause: 'not stated in the document; generic assumption', source: 'assumed' },
  },
  review: {
    document: DOC_ID, model: 'claude-x', extracted_at: '2026-10-05T09:00:00+00:00',
    filled_from_template: ['rvc_limit_pct'],
    limits: {
      'voltage_bands[0]': { quote_found: true, found_on_page: 14 },
      q_range_demand: { quote_found: false, found_on_page: null },
    },
  },
  unconfirmed: ['voltage_bands[0]', 'q_range_demand'],
  document: DOC,
  ...over,
})

const summary = (id: string, unconfirmed: string[] = []) => ({ id, title: `Title of ${id}`, unconfirmed, document: DOC_ID })

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><CampusElectricalPanel /></QueryClientProvider>)
}

const pdf = () => new File(['%PDF-1.7 test'], 'vde.pdf', { type: 'application/pdf' })
const refuse = (status: number, detail: unknown) => ({ response: { status, data: { detail } } })

async function openDraftFromList() {
  api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110', ['voltage_bands[0]', 'q_range_demand'])] }))
  api.getGridCodeDraft.mockResolvedValue(draft())
  renderPanel()
  await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
  return await screen.findByTestId('limit-voltage_bands[0]')
}

beforeEach(() => {
  store.currentProject = 'Hub A'
  vi.clearAllMocks()
  api.state.mockResolvedValue(state)
  api.gridCodes.mockResolvedValue(list())
  api.gridCodeSetting.mockResolvedValue({ id: 'eu_rfg_dcc_ce', title: 'EU RfG', source: 'default', missing: false, unreadable: null, process: null, trgc: false })
  api.library.mockResolvedValue({ yaml: 'x: 1', is_default: true })
})
afterEach(() => cleanup())

describe('grid codes: the copy', () => {
  it('says the document never enters the repository, and that a person confirms each limit', async () => {
    renderPanel()
    const section = await screen.findByTestId('grid-codes')
    expect(section.textContent).toMatch(/stays in this project and is never added to the repository/i)
    expect(section.textContent).toMatch(/a person must confirm each one before it counts as the code/i)
  })
})

describe('grid codes: upload', () => {
  it('sends the file to the upload thunk', async () => {
    api.uploadGridCodeDocument.mockResolvedValue(DOC)
    renderPanel()
    const file = pdf()
    await userEvent.upload(await screen.findByLabelText('Grid-code document'), file)
    await waitFor(() => expect(api.uploadGridCodeDocument).toHaveBeenCalled())
    expect(api.uploadGridCodeDocument.mock.calls[0][0]).toBe('Hub A')
    expect(api.uploadGridCodeDocument.mock.calls[0][1]).toBe(file)
  })

  it('sends the selected pages with the file', async () => {
    api.uploadGridCodeDocument.mockResolvedValue(DOC)
    renderPanel()
    await userEvent.type(await screen.findByLabelText('Pages (optional)'), '1-40, 120-180')
    const file = pdf()
    await userEvent.upload(screen.getByLabelText('Grid-code document'), file)
    await waitFor(() => expect(api.uploadGridCodeDocument).toHaveBeenCalledWith('Hub A', file, '1-40, 120-180'))
  })

  it('takes the same file again after a refusal, now with pages selected', async () => {
    api.uploadGridCodeDocument.mockRejectedValueOnce(refuse(422, 'the PDF has 292 pages; the extraction reads at most 100. '
      + 'Select the pages with the connection requirements as a page range, such as 1-40, 120-180'))
    api.uploadGridCodeDocument.mockResolvedValueOnce(DOC)
    renderPanel()
    const input = await screen.findByLabelText('Grid-code document')
    const file = pdf()
    await userEvent.upload(input, file)
    expect(await screen.findByText(/^The PDF has 292 pages;.*such as 1-40, 120-180$/)).toBeTruthy()
    await userEvent.type(screen.getByLabelText('Pages (optional)'), '1-40')
    await userEvent.upload(input, file)
    await waitFor(() => expect(api.uploadGridCodeDocument).toHaveBeenCalledTimes(2))
    expect(api.uploadGridCodeDocument.mock.calls[1]).toEqual(['Hub A', file, '1-40'])
  })

  it('names the selected pages of a document read in part', async () => {
    api.gridCodes.mockResolvedValue(list({ documents: [{ ...DOC, pages: 292, page_ranges: '1-40, 120-180' }] }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    expect(row.textContent).toContain('pages 1–40, 120–180 of 292 · ')
  })

  it('refreshes the lists after an upload', async () => {
    api.uploadGridCodeDocument.mockResolvedValue(DOC)
    renderPanel()
    await userEvent.upload(await screen.findByLabelText('Grid-code document'), pdf())
    await waitFor(() => expect(api.gridCodes.mock.calls.length).toBeGreaterThan(1))
  })

  it('shows the backend refusal inline', async () => {
    api.uploadGridCodeDocument.mockRejectedValue(refuse(415, 'the file is not a PDF (it does not start with %PDF-)'))
    renderPanel()
    await userEvent.upload(await screen.findByLabelText('Grid-code document'), pdf())
    expect(await screen.findByText(/does not start with %PDF-/)).toBeTruthy()
  })

  it('lists the uploaded documents with their size and pages', async () => {
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    expect(row.textContent).toContain('vde-ar-n-4110.pdf')
    expect(row.textContent).toContain('12 pages')
    expect(row.textContent).toContain('1.2 MB')
  })
})

describe('grid codes: extract', () => {
  it('is disabled without a key, says why, and offers the manual path', async () => {
    api.gridCodes.mockResolvedValue(list({ extraction_available: false }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    expect((within(row).getByRole('button', { name: 'Extract limits' }) as HTMLButtonElement).disabled).toBe(true)
    const section = screen.getByTestId('grid-codes')
    expect(section.textContent).toMatch(/needs an Anthropic API key/i)
    expect(section.textContent).toMatch(/new blank grid code/i)
    expect(screen.getByRole('button', { name: 'New blank grid code' })).toBeTruthy()
    expect(section.textContent).not.toContain('is sent to')
  })

  it('says where the document goes only when it can be sent', async () => {
    const says = 'When you extract limits, the document is sent to Anthropic.'
    const { unmount } = renderPanel()
    expect(await screen.findByText(says)).toBeTruthy()
    unmount()
    api.gridCodes.mockResolvedValue(list({
      documents: [], drafts: [{ id: 'd1', title: 'A typed code', unconfirmed: [], document: null }],
    }))
    renderPanel()
    await screen.findByText(/A typed code/)
    expect(screen.queryByText(says)).toBeNull()
  })

  it('sends the document and the profile id, and shows the review rows', async () => {
    api.extractGridCode.mockResolvedValue(draft())
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.type(within(row).getByLabelText('Profile id'), 'vde_4110')
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    await waitFor(() => expect(api.extractGridCode).toHaveBeenCalledWith('Hub A', DOC_ID, { profile_id: 'vde_4110', overwrite: false }))
    const band = await screen.findByTestId('limit-voltage_bands[0]')
    expect(band.textContent).toContain('Section 5.2.1')
    expect(band.textContent).toContain('extracted')
    expect(screen.getByTestId('limit-q_range_demand')).toBeTruthy()
    expect(screen.getByTestId('limit-rvc_limit_pct')).toBeTruthy()
  })

  it('shows the SAGC-type limits a profile sets, and none it does not', async () => {
    const lim = (value: number) => ({ value, clause: 'generic clause', source: 'code' as const })
    const base = draft()
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      rvc_limit_infrequent_pct: lim(3), pf_min_lagging: lim(0.9), pf_min_leading: lim(0.95),
      q_capability_pq: { clause: 'generic clause', source: 'code', points: [[0, -0.1, 0.1], [1, -0.3, 0.3]] } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    expect((await screen.findByTestId('limit-rvc_limit_infrequent_pct')).textContent).toContain('Rapid voltage change, infrequent')
    expect(screen.getByTestId('limit-rvc_limit_infrequent_pct').textContent).toContain('3 %')
    const band = screen.getByTestId('limit-q_capability_pq').textContent
    expect(band).toContain('Reactive power band against active power at the PCC')
    expect(band).toContain('P 0 pu: Q −0.1 to 0.1 pu · P 1 pu: Q −0.3 to 0.3 pu')
    expect(band).not.toContain('…')
    expect(screen.getByTestId('limit-pf_min_lagging').textContent).toContain('Minimum power factor, lagging')
    expect(screen.getByTestId('limit-pf_min_leading').textContent).toContain('0.95')
  })

  it('shows the harmonic limits a profile sets, orders in ascending order', async () => {
    const base = draft()
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      thd_limit_pct: { value: 3, clause: 'generic clause', source: 'code' as const },
      harmonic_limits_pct: { clause: 'generic clause', source: 'code' as const, orders: { 11: 1.5, 5: 2, 7: 2 } } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    const thd = (await screen.findByTestId('limit-thd_limit_pct')).textContent
    expect(thd).toContain('Total harmonic distortion at the PCC')
    expect(thd).toContain('3 %')
    const orders = screen.getByTestId('limit-harmonic_limits_pct').textContent
    expect(orders).toContain('Harmonic voltage by order at the PCC')
    expect(orders).toContain('h5\u00A02\u00A0% · h7\u00A02\u00A0% · h11\u00A01.5\u00A0%')
    // The by-order list wraps rather than widening the whole table; a single value stays on one line.
    const cells = screen.getByTestId('limit-harmonic_limits_pct').querySelectorAll('td')
    expect(cells[1].className).not.toContain('whitespace-nowrap')
    expect(screen.getByTestId('limit-thd_limit_pct').querySelectorAll('td')[1].className).toContain('whitespace-nowrap')
  })

  it('shows no SAGC-type row for a profile without those limits', async () => {
    api.extractGridCode.mockResolvedValue(draft())
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    await screen.findByTestId('limit-rvc_limit_pct')
    for (const path of ['rvc_limit_infrequent_pct', 'q_capability_pq', 'pf_min_lagging', 'pf_min_leading',
      'thd_limit_pct', 'harmonic_limits_pct', 'harmonic_resonance_clearance_h', 'pst_limit', 'plt_limit',
      'unbalance_limit_pct', 'current_tdd_standard', 'q_capability_unit', 'voltage_deadband_pct',
      'angle_limit_deg', 'pv_margin_min_pct', 'qv_margin_min_mvar']) {
      expect(screen.queryByTestId(`limit-${path}`)).toBeNull()
    }
  })

  it('shows the flicker limits a profile sets', async () => {
    const base = draft()
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      pst_limit: { value: 0.8, clause: 'generic clause', source: 'code' as const },
      plt_limit: { value: 0.6, clause: 'generic clause', source: 'code' as const } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    const pst = (await screen.findByTestId('limit-pst_limit')).textContent
    expect(pst).toContain('Flicker severity Pst at the PCC')
    expect(pst).toContain('0.8')
    const plt = screen.getByTestId('limit-plt_limit').textContent
    expect(plt).toContain('Flicker severity Plt at the PCC')
    expect(plt).toContain('0.6')
  })

  it('shows the power-quality limits of DC 12: unbalance, resonance clearance and the TDD standard', async () => {
    const base = draft()
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      unbalance_limit_pct: { value: 2, clause: 'generic clause', source: 'code' as const },
      harmonic_resonance_clearance_h: { value: 0.5, clause: 'generic clause', source: 'code' as const },
      current_tdd_standard: { value: 'ieee519-2014', clause: 'generic clause', source: 'code' as const } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    const ub = (await screen.findByTestId('limit-unbalance_limit_pct')).textContent
    expect(ub).toContain('Voltage unbalance at the PCC')
    // Non-breaking spaces: the unit wraps as a whole.
    expect(ub).toContain('2\u00A0%\u00A0of\u00A0positive\u00A0sequence')
    const rc = screen.getByTestId('limit-harmonic_resonance_clearance_h').textContent
    expect(rc).toContain('Harmonic resonance clearance from characteristic and injected orders')
    expect(rc).toContain('±0.5\u00A0h')
    const tdd = screen.getByTestId('limit-current_tdd_standard').textContent
    expect(tdd).toContain('Current distortion (TDD) limits at the PCC')
    expect(tdd).toContain('IEEE 519-2014')
    expect(tdd).not.toContain('ieee519')
    // Backend order: resonance after the harmonic orders, unbalance and TDD after the flicker limits.
    const ids = screen.getAllByTestId(/^limit-/).map(e => e.dataset.testid)
    expect(ids.indexOf('limit-harmonic_resonance_clearance_h')).toBeLessThan(ids.indexOf('limit-unbalance_limit_pct'))
    expect(ids.indexOf('limit-unbalance_limit_pct')).toBeLessThan(ids.indexOf('limit-current_tdd_standard'))
  })

  it('shows the per-unit capability curve apart from the PCC band, and the deadband', async () => {
    const base = draft()
    const points: [number, number, number][] = [[0, -0.1, 0.1], [1, -0.3, 0.3]]
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      q_capability_pq: { clause: 'generic clause', source: 'code', points },
      q_capability_unit: { clause: 'generic clause', source: 'code', points },
      voltage_deadband_pct: { value: 0.5, clause: 'generic clause', source: 'code' as const } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    const unit = (await screen.findByTestId('limit-q_capability_unit')).textContent
    expect(unit).toContain('Reactive capability per generating unit')
    expect(unit).toContain("pu of the unit's rated P")
    expect(unit).toContain('positive = the unit exports reactive power')
    expect(unit).not.toContain('PCC')
    // The same text as the PCC band: one formatter for both.
    expect(unit).toContain('P 0 pu: Q −0.1 to 0.1 pu · P 1 pu: Q −0.3 to 0.3 pu')
    expect(screen.getByTestId('limit-q_capability_pq').textContent).toContain('at the PCC')
    const db = screen.getByTestId('limit-voltage_deadband_pct').textContent
    expect(db).toContain('Voltage-control deadband')
    expect(db).toContain('not checked')
    expect(db).toContain('±0.5\u00A0%')
  })

  it('shows the voltage-angle limit (DC 18) in degrees', async () => {
    const base = draft()
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      angle_limit_deg: { value: 30, clause: 'generic clause', source: 'code' as const } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    const angle = (await screen.findByTestId('limit-angle_limit_deg')).textContent
    expect(angle).toContain('Voltage-angle difference across a branch')
    expect(angle).toContain('30°')
  })

  it('shows the P–V and Q–V least margins (study harness 18) a profile sets', async () => {
    const base = draft()
    api.extractGridCode.mockResolvedValue(draft({ profile: { ...base.profile,
      pv_margin_min_pct: { value: 5, clause: 'generic clause', source: 'code' as const },
      qv_margin_min_mvar: { value: 0, clause: 'generic clause', source: 'code' as const } } }))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    const pv = (await screen.findByTestId('limit-pv_margin_min_pct')).textContent
    expect(pv).toContain('P–V real-power margin at the PCC (screening)')
    expect(pv).toContain('≥\u00A05\u00A0% of the planned import')
    expect((await screen.findByTestId('limit-qv_margin_min_mvar')).textContent).toContain('≥\u00A00\u00A0Mvar')
  })

  it('confirms the per-unit curve and the deadband by their own paths', async () => {
    const d = draft({ unconfirmed: ['q_capability_unit', 'voltage_deadband_pct'] })
    const doc = { source: 'extracted' as const, page: 31, quote: 'generic quote' }
    d.profile.q_capability_unit = { clause: 'generic clause', ...doc, points: [[0, -0.1, 0.1], [1, -0.3, 0.3]] }
    d.profile.voltage_deadband_pct = { value: 0.5, clause: 'generic clause', ...doc }
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110', d.unconfirmed)] }))
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    api.confirmGridCodeLimit.mockResolvedValue(d)
    for (const path of ['q_capability_unit', 'voltage_deadband_pct']) {
      const limit = await screen.findByTestId(`limit-${path}`)
      expect(limit.textContent).toContain('generic quote')
      await userEvent.click(within(limit).getByRole('button', { name: /^Confirm/ }))
      await waitFor(() => expect(api.confirmGridCodeLimit).toHaveBeenCalledWith('Hub A', 'vde_4110', path))
    }
  })

  it('confirms the DC 12 limits by their own paths', async () => {
    const paths = ['harmonic_resonance_clearance_h', 'unbalance_limit_pct', 'current_tdd_standard']
    const d = draft({ unconfirmed: paths })
    const doc = { clause: 'generic clause', source: 'extracted' as const, page: 31, quote: 'generic quote' }
    d.profile.harmonic_resonance_clearance_h = { value: 0.5, ...doc }
    d.profile.unbalance_limit_pct = { value: 2, ...doc }
    d.profile.current_tdd_standard = { value: 'ieee519-2014', ...doc }
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110', d.unconfirmed)] }))
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    api.confirmGridCodeLimit.mockResolvedValue(d)
    for (const path of paths) {
      const limit = await screen.findByTestId(`limit-${path}`)
      expect(limit.textContent).toContain('generic quote')
      await userEvent.click(within(limit).getByRole('button', { name: /^Confirm/ }))
      await waitFor(() => expect(api.confirmGridCodeLimit).toHaveBeenCalledWith('Hub A', 'vde_4110', path))
    }
  })

  it('leaves the profile id out when none is typed, so the backend derives one', async () => {
    api.extractGridCode.mockResolvedValue(draft())
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    await waitFor(() => expect(api.extractGridCode).toHaveBeenCalledWith('Hub A', DOC_ID, { profile_id: undefined, overwrite: false }))
  })

  it('shows a 503 inline with the backend detail', async () => {
    api.extractGridCode.mockRejectedValue(refuse(503, 'extraction needs ANTHROPIC_API_KEY in the environment settings'))
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    expect(await screen.findByText(/needs ANTHROPIC_API_KEY in the environment settings/)).toBeTruthy()
  })

  it('offers to overwrite after a 409, and then sends overwrite', async () => {
    api.extractGridCode.mockRejectedValueOnce(refuse(409, "a draft 'vde_4110' already exists"))
    api.extractGridCode.mockResolvedValueOnce(draft())
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.type(within(row).getByLabelText('Profile id'), 'vde_4110')
    await userEvent.click(within(row).getByRole('button', { name: 'Extract limits' }))
    expect(await screen.findByText(/already exists/)).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Replace the existing draft' }))
    await waitFor(() => expect(api.extractGridCode).toHaveBeenLastCalledWith('Hub A', DOC_ID, { profile_id: 'vde_4110', overwrite: true }))
  })

  it('refuses a malformed profile id before it is sent', async () => {
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.type(within(row).getByLabelText('Profile id'), 'Bad Id!')
    expect((within(row).getByRole('button', { name: 'Extract limits' }) as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('grid codes: a blank grid code', () => {
  it('sends the id and the title', async () => {
    api.newGridCodeDraft.mockResolvedValue(draft({ review: null, unconfirmed: [] }))
    renderPanel()
    await screen.findByTestId('grid-codes')
    await userEvent.type(screen.getByLabelText('New grid code id'), 'site_code')
    await userEvent.type(screen.getByLabelText('New grid code title'), 'Site code')
    await userEvent.click(screen.getByRole('button', { name: 'New blank grid code' }))
    await waitFor(() => expect(api.newGridCodeDraft).toHaveBeenCalledWith('Hub A', {
      profile_id: 'site_code', title: 'Site code', overwrite: false,
    }))
    expect(await screen.findByLabelText('Grid-code draft')).toBeTruthy()
  })

  it('needs an id', async () => {
    renderPanel()
    await screen.findByTestId('grid-codes')
    expect((screen.getByRole('button', { name: 'New blank grid code' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('shows a refusal inline', async () => {
    api.newGridCodeDraft.mockRejectedValue(refuse(422, "profile id 'eu_rfg_dcc_ce' is a shipped profile"))
    renderPanel()
    await screen.findByTestId('grid-codes')
    await userEvent.type(screen.getByLabelText('New grid code id'), 'eu_rfg_dcc_ce')
    await userEvent.click(screen.getByRole('button', { name: 'New blank grid code' }))
    expect(await screen.findByText(/is a shipped profile/)).toBeTruthy()
  })
})

describe('grid codes: the review form', () => {
  it('shows the value, the clause, the tag, the page and the verbatim quote', async () => {
    const band = await openDraftFromList()
    expect(band.textContent).toContain('0–110 kV')
    expect(band.textContent).toContain('0.9–1.1 pu')
    expect(band.textContent).toContain('Section 5.2.1')
    expect(band.textContent).toContain('extracted')
    expect(band.textContent).toContain('page 14')
    expect(band.textContent).toContain('The voltage at the connection point shall stay between 90 % and 110 %')
    const q = screen.getByTestId('limit-q_range_demand')
    expect(q.textContent).toContain('0.33')
    expect(q.textContent).toContain('page 20')
  })

  it('warns "quote not found in the document" only where quote_found is false and no page has it', async () => {
    await openDraftFromList()
    expect(within(screen.getByTestId('limit-q_range_demand')).getByText(/quote not found in the document/i)).toBeTruthy()
    expect(within(screen.getByTestId('limit-voltage_bands[0]')).queryByText(/quote not found in the document/i)).toBeNull()
    expect(within(screen.getByTestId('limit-rvc_limit_pct')).queryByText(/quote not found in the document/i)).toBeNull()
  })

  it('says where a verbatim quote really is when the stated page is wrong', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110', ['q_range_demand'])] }))
    const d = draft()
    d.review!.limits.q_range_demand = { quote_found: false, found_on_page: 13 }
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    const q = await screen.findByTestId('limit-q_range_demand')
    expect(within(q).getByText(/quote found on page 13, not on page 20 \(as stated\)/i)).toBeTruthy()
    // it is not "not found": that wording is only for a quote no page has
    expect(within(q).queryByText(/quote not found in the document/i)).toBeNull()
    // and it names the stated page of this limit, not of another
    expect(within(screen.getByTestId('limit-voltage_bands[0]')).queryByText(/quote found on page/i)).toBeNull()
  })

  it('does not say "found on page" when the quote is on its stated page (quote_found true)', async () => {
    await openDraftFromList()
    expect(within(screen.getByTestId('limit-voltage_bands[0]')).queryByText(/quote found on page/i)).toBeNull()
  })

  it('does not call a quote missing when the document has been deleted (quote_found null)', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110', ['q_range_demand'])] }))
    const d = draft()
    d.review!.limits.q_range_demand = { quote_found: null, found_on_page: null }
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    const q = await screen.findByTestId('limit-q_range_demand')
    expect(within(q).queryByText(/quote not found in the document/i)).toBeNull()
    expect(within(q).getByText(/document is no longer in the project/i)).toBeTruthy()
  })

  it('marks a limit the document did not state, by its top-level key', async () => {
    await openDraftFromList()
    expect(within(screen.getByTestId('limit-rvc_limit_pct')).getByText(/not stated in the document — generic value/i)).toBeTruthy()
    expect(within(screen.getByTestId('limit-q_range_demand')).queryByText(/not stated in the document — generic value/i)).toBeNull()
    expect(within(screen.getByTestId('limit-voltage_bands[0]')).queryByText(/not stated in the document — generic value/i)).toBeNull()
  })

  it('marks every band when the template filled voltage_bands', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110')] }))
    const d = draft()
    d.profile.voltage_bands = [
      { kv_min: 0, kv_max: 110, v_min: 0.9, v_max: 1.1, clause: 'generic', source: 'assumed' },
      { kv_min: 110, kv_max: 400, v_min: 0.9, v_max: 1.05, clause: 'generic', source: 'assumed' },
    ]
    d.review!.filled_from_template = ['voltage_bands']
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    for (const path of ['voltage_bands[0]', 'voltage_bands[1]']) {
      expect(within(await screen.findByTestId(`limit-${path}`)).getByText(/not stated in the document — generic value/i)).toBeTruthy()
    }
  })

  it('marks a band the template filled by its own index, and no other band', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110')] }))
    const d = draft()
    d.profile.voltage_bands = [
      { kv_min: 0, kv_max: 110, v_min: 0.9, v_max: 1.1, clause: 'not stated in the document; generic', source: 'assumed' },
      { kv_min: 110, kv_max: 300, v_min: 0.9, v_max: 1.118, clause: 'Annex II', source: 'extracted', page: 44, quote: 'q' },
      { kv_min: 300, kv_max: 400, v_min: 0.9, v_max: 1.05, clause: 'Annex II', source: 'extracted', page: 44, quote: 'q2' },
    ]
    d.review!.filled_from_template = ['voltage_bands[0]', 'rvc_limit_pct']
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    const marker = /not stated in the document — generic value/i
    expect(within(await screen.findByTestId('limit-voltage_bands[0]')).getByText(marker)).toBeTruthy()
    expect(within(screen.getByTestId('limit-voltage_bands[1]')).queryByText(marker)).toBeNull()
    expect(within(screen.getByTestId('limit-voltage_bands[2]')).queryByText(marker)).toBeNull()
    expect(within(screen.getByTestId('limit-rvc_limit_pct')).getByText(marker)).toBeTruthy()
  })

  it('marks the band at the index it was listed under when the fill is in the middle', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110')] }))
    const d = draft()
    d.profile.voltage_bands = [
      { kv_min: 0, kv_max: 20, v_min: 0.9, v_max: 1.1, clause: 'Art. 12', source: 'extracted', page: 1, quote: 'q' },
      { kv_min: 20, kv_max: 110, v_min: 0.9, v_max: 1.1, clause: 'not stated in the document; generic', source: 'assumed' },
      { kv_min: 110, kv_max: 300, v_min: 0.9, v_max: 1.118, clause: 'Annex II', source: 'extracted', page: 44, quote: 'q2' },
    ]
    d.review!.filled_from_template = ['voltage_bands[1]']
    api.getGridCodeDraft.mockResolvedValue(d)
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    const marker = /not stated in the document — generic value/i
    expect(within(await screen.findByTestId('limit-voltage_bands[1]')).getByText(marker)).toBeTruthy()
    expect(within(screen.getByTestId('limit-voltage_bands[0]')).queryByText(marker)).toBeNull()
    expect(within(screen.getByTestId('limit-voltage_bands[2]')).queryByText(marker)).toBeNull()
  })

  it('offers Confirm on an extracted limit only', async () => {
    await openDraftFromList()
    expect(within(screen.getByTestId('limit-voltage_bands[0]')).getByRole('button', { name: /^Confirm/ })).toBeTruthy()
    expect(within(screen.getByTestId('limit-q_range_demand')).getByRole('button', { name: /^Confirm/ })).toBeTruthy()
    expect(within(screen.getByTestId('limit-rvc_limit_pct')).queryByRole('button', { name: /^Confirm/ })).toBeNull()
  })

  it('confirms the limit at its path and shows the new tag', async () => {
    await openDraftFromList()
    const confirmed = draft({ unconfirmed: ['q_range_demand'] })
    confirmed.profile.voltage_bands[0].source = 'code'
    api.confirmGridCodeLimit.mockResolvedValue(confirmed)
    await userEvent.click(within(screen.getByTestId('limit-voltage_bands[0]')).getByRole('button', { name: /^Confirm/ }))
    await waitFor(() => expect(api.confirmGridCodeLimit).toHaveBeenCalledWith('Hub A', 'vde_4110', 'voltage_bands[0]'))
    await waitFor(() => expect(within(screen.getByTestId('limit-voltage_bands[0]')).queryByRole('button', { name: /^Confirm/ })).toBeNull())
    expect(screen.getByTestId('limit-voltage_bands[0]').textContent).toContain('code')
  })

  it('confirms the reactive range by its own path', async () => {
    await openDraftFromList()
    api.confirmGridCodeLimit.mockResolvedValue(draft())
    await userEvent.click(within(screen.getByTestId('limit-q_range_demand')).getByRole('button', { name: /^Confirm/ }))
    await waitFor(() => expect(api.confirmGridCodeLimit).toHaveBeenCalledWith('Hub A', 'vde_4110', 'q_range_demand'))
  })

  it('shows a confirm refusal inline', async () => {
    await openDraftFromList()
    api.confirmGridCodeLimit.mockRejectedValue(refuse(422, 'limit q_range_demand is not extracted'))
    await userEvent.click(within(screen.getByTestId('limit-q_range_demand')).getByRole('button', { name: /^Confirm/ }))
    expect(await screen.findByText(/is not extracted/)).toBeTruthy()
  })
})

describe('grid codes: the draft file', () => {
  it('saves the edited YAML, and shows the field a 422 names', async () => {
    await openDraftFromList()
    api.saveGridCodeDraft.mockRejectedValue(refuse(422, 'voltage_bands[0]: v_min (1.2) is above v_max (1.1)'))
    const editor = screen.getByLabelText('Grid-code draft')
    expect((editor as HTMLTextAreaElement).value).toBe(DRAFT_YAML)
    await userEvent.type(editor, '# edited')
    await userEvent.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(api.saveGridCodeDraft).toHaveBeenCalledWith('Hub A', 'vde_4110', `${DRAFT_YAML}# edited`))
    expect(await screen.findByText(/voltage_bands\[0\]: v_min/)).toBeTruthy()
  })

  it('does not save, confirm or publish edits it has not saved', async () => {
    await openDraftFromList()
    expect((screen.getByRole('button', { name: 'Save draft' }) as HTMLButtonElement).disabled).toBe(true)
    await userEvent.type(screen.getByLabelText('Grid-code draft'), '#')
    expect((screen.getByRole('button', { name: 'Save draft' }) as HTMLButtonElement).disabled).toBe(false)
    expect((within(screen.getByTestId('limit-q_range_demand')).getByRole('button', { name: /^Confirm/ }) as HTMLButtonElement).disabled).toBe(true)
    expect((screen.getByRole('button', { name: 'Publish' }) as HTMLButtonElement).disabled).toBe(true)
  })
})

describe('grid codes: publish', () => {
  it('is disabled with unsaved edits even when every limit is confirmed', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110')] }))
    api.getGridCodeDraft.mockResolvedValue(draft({ unconfirmed: [] }))
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    const btn = await screen.findByRole('button', { name: 'Publish' })
    expect((btn as HTMLButtonElement).disabled).toBe(false)
    await userEvent.type(screen.getByLabelText('Grid-code draft'), '#')
    expect((btn as HTMLButtonElement).disabled).toBe(true)
  })

  it('is disabled while limits are unconfirmed', async () => {
    await openDraftFromList()
    expect((screen.getByRole('button', { name: 'Publish' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('the checkbox enables it, and it sends allow_unconfirmed: true', async () => {
    await openDraftFromList()
    api.publishGridCode.mockResolvedValue({ id: 'vde_4110', unconfirmed: ['voltage_bands[0]'], profiles: {} })
    await userEvent.click(screen.getByLabelText('Publish with unconfirmed limits (they will show as extracted on every report)'))
    const btn = screen.getByRole('button', { name: 'Publish' }) as HTMLButtonElement
    expect(btn.disabled).toBe(false)
    await userEvent.click(btn)
    await waitFor(() => expect(api.publishGridCode).toHaveBeenCalledWith('Hub A', 'vde_4110', true))
  })

  it('is enabled without the checkbox once every limit is confirmed, and sends allow_unconfirmed: false', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110')] }))
    api.getGridCodeDraft.mockResolvedValue(draft({ unconfirmed: [] }))
    api.publishGridCode.mockResolvedValue({ id: 'vde_4110', unconfirmed: [], profiles: {} })
    renderPanel()
    await userEvent.click(await screen.findByRole('button', { name: 'Review draft vde_4110' }))
    expect(screen.queryByLabelText(/Publish with unconfirmed limits/)).toBeNull()
    const btn = await screen.findByRole('button', { name: 'Publish' })
    expect((btn as HTMLButtonElement).disabled).toBe(false)
    await userEvent.click(btn)
    await waitFor(() => expect(api.publishGridCode).toHaveBeenCalledWith('Hub A', 'vde_4110', false))
  })

  it('shows a 409 inline', async () => {
    await openDraftFromList()
    api.publishGridCode.mockRejectedValue(refuse(409, "draft 'vde_4110' has unconfirmed limits ['q_range_demand']"))
    await userEvent.click(screen.getByLabelText(/Publish with unconfirmed limits/))
    await userEvent.click(screen.getByRole('button', { name: 'Publish' }))
    expect(await screen.findByText(/has unconfirmed limits/)).toBeTruthy()
  })

  it('refreshes the campus state, so the grid-code picker lists the new profile', async () => {
    await openDraftFromList()
    api.publishGridCode.mockResolvedValue({ id: 'vde_4110', unconfirmed: [], profiles: {} })
    const before = api.state.mock.calls.length
    await userEvent.click(screen.getByLabelText(/Publish with unconfirmed limits/))
    await userEvent.click(screen.getByRole('button', { name: 'Publish' }))
    await waitFor(() => expect(api.state.mock.calls.length).toBeGreaterThan(before))
  })
})

describe('grid codes: delete', () => {
  it('asks before deleting a document, and does nothing on cancel', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    await userEvent.click(within(row).getByRole('button', { name: 'Delete document vde-ar-n-4110.pdf' }))
    expect(confirm).toHaveBeenCalled()
    expect(api.deleteGridCodeDocument).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('deletes a document once confirmed', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    api.deleteGridCodeDocument.mockResolvedValue({ deleted: DOC_ID })
    renderPanel()
    const row = await screen.findByTestId(`document-${DOC_ID}`)
    api.gridCodes.mockResolvedValue(list({ documents: [] }))
    await userEvent.click(within(row).getByRole('button', { name: 'Delete document vde-ar-n-4110.pdf' }))
    await waitFor(() => expect(api.deleteGridCodeDocument).toHaveBeenCalledWith('Hub A', DOC_ID))
    await waitFor(() => expect(screen.queryByTestId(`document-${DOC_ID}`)).toBeNull())
    confirm.mockRestore()
  })

  it('asks before deleting a draft, and deletes it once confirmed', async () => {
    api.gridCodes.mockResolvedValue(list({ drafts: [summary('vde_4110')] }))
    api.deleteGridCodeDraft.mockResolvedValue({ deleted: 'vde_4110' })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderPanel()
    const btn = await screen.findByRole('button', { name: 'Delete draft vde_4110' })
    await userEvent.click(btn)
    expect(confirm).toHaveBeenCalled()
    expect(api.deleteGridCodeDraft).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await userEvent.click(btn)
    await waitFor(() => expect(api.deleteGridCodeDraft).toHaveBeenCalledWith('Hub A', 'vde_4110'))
    confirm.mockRestore()
  })

  it('asks before deleting a published profile, then refreshes the campus state', async () => {
    api.gridCodes.mockResolvedValue(list({ published: [summary('vde_4110')] }))
    api.deletePublishedGridCode.mockResolvedValue({ deleted: 'vde_4110' })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderPanel()
    const btn = await screen.findByRole('button', { name: 'Delete published vde_4110' })
    await userEvent.click(btn)
    expect(api.deletePublishedGridCode).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    const before = api.state.mock.calls.length
    await userEvent.click(btn)
    await waitFor(() => expect(api.deletePublishedGridCode).toHaveBeenCalledWith('Hub A', 'vde_4110'))
    await waitFor(() => expect(api.state.mock.calls.length).toBeGreaterThan(before))
    confirm.mockRestore()
  })

  it('closes the review form when its draft is deleted', async () => {
    await openDraftFromList()
    api.deleteGridCodeDraft.mockResolvedValue({ deleted: 'vde_4110' })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    await userEvent.click(screen.getByRole('button', { name: 'Delete draft' }))
    await waitFor(() => expect(screen.queryByLabelText('Grid-code draft')).toBeNull())
    confirm.mockRestore()
  })
})

describe('grid codes: the study picker', () => {
  it('marks a profile with unconfirmed limits', async () => {
    api.gridCodes.mockResolvedValue(list({ published: [summary('vde_4110', ['q_range_demand'])] }))
    renderPanel()
    const picker = await screen.findByLabelText('Grid code')
    await waitFor(() => {
      const labels = Array.from((picker as HTMLSelectElement).options).map(o => o.textContent)
      // GRID-04: the select lists the grid-codes listing's titles (shipped, then published)
      expect(labels).toContain('Title of vde_4110 (unconfirmed limits)')
    })
    const plain = Array.from((picker as HTMLSelectElement).options).map(o => o.textContent)
    expect(plain).toContain('EU RfG')
  })

  it('does not mark a fully confirmed profile', async () => {
    api.gridCodes.mockResolvedValue(list({ published: [summary('vde_4110', [])] }))
    renderPanel()
    await screen.findByTestId('grid-codes')
    const picker = await screen.findByLabelText('Grid code')
    const labels = Array.from((picker as HTMLSelectElement).options).map(o => o.textContent)
    expect(labels.some(l => l?.includes('unconfirmed'))).toBe(false)
  })
})
