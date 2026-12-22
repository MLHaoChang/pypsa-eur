// The Library's shipped cost references and their apply drawer: plain words only
// (no basis codes or internal ids), the reference beside the default with both money
// years, the source notes spelled out, the credit badge, confirmations only when the
// preview asks for them, the card before Apply, and an "applied" receipt.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { libraryReferencesApi, type ReferencePreview, type ReferenceSummary } from '../../../api/libraryReferences'
import { networkApi } from '../../../api/network'
import { LibraryReferences } from './LibraryReferences'
import { ReferenceApplyDrawer } from './ReferenceApplyDrawer'
import { priceYearWords, quantityWords, spellOutNotes } from './referenceWords'
import { EditCardTable } from '../../../components/EditCard'
import { euroUnit, euroYears } from '../../../utils/money'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'

vi.mock('../../../api/libraryReferences', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/libraryReferences')>()
  return { ...actual, libraryReferencesApi: { list: vi.fn(), detail: vi.fn(), preview: vi.fn(), apply: vi.fn() } }
})
vi.mock('../../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getGenerators: vi.fn(), getLinks: vi.fn() } }
})
const api = vi.mocked(libraryReferencesApi)
const net = vi.mocked(networkApi)

const PV: ReferenceSummary = {
  scope: 'common', reference_id: 'eu-dea-2026-08', technology: 'solar-utility', projection_year: 2030,
  currency: 'EUR', currency_year: 2025, capacity_basis: 'MW_e AC output', capacity_basis_code: 'output_electric_ac',
  includes_grid_connection: true, applicability: 'DEA Danish representative technology benchmark',
  publisher: 'Danish Energy Agency and Energinet', licence: 'CC-BY-4.0',
  attribution: 'Danish Energy Agency / Energinet technology catalogues, August 2026.', source_url: 'https://ens.dk/media/8615/download',
}
const VALUE = (value: number, unit: string, year: number | null, source: string, projection: number) => ({
  key: 'solar-utility.investment.overnight', label: 'Investment', parameter: 'overnight', value, unit,
  currency: year ? 'EUR' : null, currency_year: year, projection_year: projection, source,
})
const DETAIL = {
  scope: 'common' as const,
  reference: { ...PV, included_costs: 'Fixed-tilt total investment includes grid connection; FOM includes land rent.',
               unmapped_terms: ['Do not substitute DC module capacity for AC capacity', 'FOM excludes inverter replacement'],
               source_sheet: '22 Utility-scale PV', source_cells: {} },
  pack: { stamp: 'generic_defaults@2026-10-20:sha256:x', version: '2026-10-20', chosen_by: 'latest_generic' as const, note: null },
  comparison: [{ parameter: 'overnight', pack_stamp: 'p', differs: true,
                 reference: VALUE(556_220.85, 'EUR/MW', 2025, 'Danish Energy Agency / Energinet; 22 Utility-scale PV!E17', 2030),
                 pack: VALUE(482_478.5, 'EUR/MW', 2020, 'Danish Energy Agency, technology-data v0.14.0', 2030) }],
}
const ROWS = [{ field: 'overnight_cost', new: 556_220.85, differs: true,
  reference: { parameter: 'overnight', value: 556_220.85, unit: 'EUR/MW', currency_year: 2025, projection_year: 2030,
               source: 'Danish Energy Agency / Energinet; 22 Utility-scale PV!E17', cell: 'E17', label: 'Nominal investment' },
  pack: { key: 'solar-utility.investment.overnight', value: 482_478.5, unit: 'EUR/MW', currency_year: 2020,
          projection_year: 2030, source: 'technology-data v0.14.0' } }]
const NEEDS = [
  { confirmation: 'dc_ac' as const, text: 'This PV cost is per MW of AC output. Left unticked, nothing is applied.' },
  { confirmation: 'money_year' as const,
    text: '2025 EUR price data, read as 2020 money: not adjusted for inflation. Compared with the default it replaces (2020 EUR). Left unticked, nothing is applied.',
    disclosure: '2025 EUR price data, read as 2020 money: not adjusted for inflation.',
    read_as_source: 'the default it replaces (2020 EUR)' },
]
const CARD = { version: 1 as const, kind: 'parameter_edit', tool: 'apply_library_reference', says: 'pv overnight_cost', complete: true,
  digest: 'd1', rows: [{ component_class: 'Generator', name: 'pv', field: 'overnight_cost', label: 'Overnight cost',
                         old: 400_000, new: 556_220.85, unit: 'EUR/MW', role: 'typed' as const,
                         display: { old: 400, new: 556.22085, unit: 'EUR/kW' } },
    { component_class: 'Generator', name: 'pv', field: 'fom_cost', label: 'Fixed O&M',
      old: 8_000, new: 12_300, unit: 'EUR/MW/yr', role: 'typed' as const,
      display: { old: 8, new: 12.3, unit: 'EUR/kW/yr' } },
    { component_class: 'Generator', name: 'pv', field: 'money_year', label: '', unit: '', old: null, new: null,
      role: 'note' as const, note: 'Confirmed: 2025 EUR price data, read as 2020 money: not adjusted for inflation.' }] }
const preview = (over: Partial<ReferencePreview>): ReferencePreview => ({
  card: null, needs: NEEDS, missing: ['dc_ac', 'money_year'], notes: [], rows: ROWS as never, pack: DETAIL.pack,
  licence: 'CC-BY-4.0', attribution: PV.attribution, ...over })

function wrap(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>)
}

const INTERNAL = /output_electric|input_electric|eu-dea-|solar-utility|onwind|P2[a-d]|GS-|§/

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  api.list.mockResolvedValue([PV])
  api.detail.mockResolvedValue(DETAIL as never)
  net.getGenerators.mockResolvedValue([{ name: 'pv' }] as never)
  net.getLinks.mockResolvedValue([] as never)
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('LibraryReferences', () => {
  it('lists references in plain words with the credit badge', async () => {
    const { container } = wrap(<LibraryReferences />)
    const item = await screen.findByRole('button', { name: 'Utility-scale PV, fixed tilt, 2030' })
    const list = screen.getByTestId('lib-reference-list')
    expect(list.textContent).toContain('2025 prices · per MW AC output')
    expect(list.textContent).toContain('Includes grid connection')
    expect(screen.getByTestId('lib-reference-badge').textContent).toBe('DEA · CC BY 4.0')
    fireEvent.click(item)
    const detail = await screen.findByTestId('lib-reference-detail')
    const row = within(screen.getByTestId('lib-reference-comparison')).getByText('Investment cost').closest('tr')!
    expect(row.getAttribute('data-differs')).toBe('true')
    expect(row.textContent).toContain('€\u00a0482.48/kW (2020 prices)')
    expect(row.textContent).toContain('€\u00a0556.22/kW (2025 prices)')
    expect(screen.getByTestId('lib-reference-comparison').textContent).not.toMatch(/\bEUR\b/)
    const notes = screen.getByTestId('lib-reference-notes').textContent!
    expect(notes).toContain('fixed O&M (FOM) includes land rent')
    expect(notes.match(/fixed O&M \(FOM\)/g)).toHaveLength(1)
    expect(detail.textContent).not.toMatch(INTERNAL)
    expect(container.textContent).not.toMatch(INTERNAL)
    expectAllButtonsNamed(container)
  })

  it('opens the apply drawer for a chosen asset', async () => {
    api.preview.mockResolvedValue(preview({}))
    wrap(<LibraryReferences />)
    fireEvent.click(await screen.findByRole('button', { name: 'Utility-scale PV, fixed tilt, 2030' }))
    const pick = await screen.findByTestId('lib-reference-asset')
    await waitFor(() => expect(within(pick).getByRole('option', { name: 'pv' })).toBeTruthy())
    fireEvent.change(pick, { target: { value: 'pv' } })
    fireEvent.click(screen.getByTestId('lib-reference-use'))
    expect(await screen.findByTestId('ref-apply-drawer')).toBeTruthy()
    await waitFor(() => expect(api.preview).toHaveBeenCalledWith(expect.objectContaining({
      component_class: 'Generator', name: 'pv', technology: 'solar-utility', projection_year: 2030, confirm: [] })))
  })
})

describe('ReferenceApplyDrawer', () => {
  it('asks only for the confirmations the preview names, then shows the card and applies', async () => {
    api.preview.mockImplementation(async args => args.confirm.length === 2
      ? preview({ card: CARD as never, missing: [] }) : preview({}))
    api.apply.mockResolvedValue({ component_class: 'Generator', name: 'pv', written: { overnight_cost: 556_220.85 },
      source: 's', currency: 'EUR', currency_year: 2025, licence: 'CC-BY-4.0', attribution: PV.attribution, notes: [],
      receipt: { version: 1, digest: 'd1', outcome: 'verified', says: '', results_stale: true,
                 undo: { tool: 'undo_last', available: true },
                 rows: [{ ...CARD.rows[0], readback: 556_220.85 }, { ...CARD.rows[1], readback: 12_300 }] } } as never)
    const { container } = wrap(<ReferenceApplyDrawer open onClose={() => {}} componentClass="Generator" name="pv"
      technology="solar-utility" projectionYear={2030} />)
    expect(await screen.findByTestId('ref-apply-waiting')).toBeTruthy()
    expect(screen.queryByTestId('ref-apply-apply')).toBeNull()
    const needs = screen.getByTestId('ref-apply-needs')
    expect(needs.textContent).toContain('Use it as it is, without adjusting for inflation')
    expect(needs.textContent).toContain('2025 € price data, read as 2020 money: not adjusted for inflation.')
    expect(needs.textContent).toContain('Compared with the default it replaces (2020 €)')
    expect(screen.queryByTestId('ref-apply-confirm-grid_connection')).toBeNull()
    const table = screen.getByTestId('ref-apply-comparison')
    expect(table.textContent).toContain('€\u00a0556.22/kW (2025 prices)')
    expect(table.textContent).not.toMatch(/\bEUR\b/)
    expect((screen.getByTestId('ref-apply-choice') as HTMLSelectElement).textContent)
      .toContain('2025 prices · per MW AC output')
    fireEvent.click(screen.getByTestId('ref-apply-confirm-dc_ac'))
    fireEvent.click(screen.getByTestId('ref-apply-confirm-money_year'))
    const apply = await screen.findByTestId('ref-apply-apply')
    // With the card up, the whole drawer is in one notation: picker, table, confirmations, card.
    const drawer = screen.getByRole('dialog')
    const card = within(drawer).getByTestId('chat-edit-card')
    expect(card.textContent).toContain('€/kW')
    expect(card.textContent).toContain('€/MW/yr')
    expect(card.textContent).toContain('Confirmed: 2025 € price data')
    expect(drawer.textContent).not.toMatch(/\bEUR\b/)
    fireEvent.click(apply)
    await waitFor(() => expect(api.apply).toHaveBeenCalledWith(expect.objectContaining({
      digest: 'd1', confirm: ['dc_ac', 'money_year'] })))
    const receipt = await screen.findByTestId('ref-apply-receipt')
    expect(receipt.textContent).toContain('Investment cost: applied. The project now shows €\u00a0556.22/kW.')
    expect(receipt.textContent).toContain('€\u00a012.3/kW per year')
    expect(screen.getByRole('dialog').textContent).not.toMatch(/\bEUR\b/)
    expect(receipt.textContent).not.toMatch(/verified/i)
    expect(container.textContent).not.toMatch(INTERNAL)
    expectAllButtonsNamed(container)
  })

  it('shows a refusal and applies nothing', async () => {
    api.preview.mockRejectedValue({ response: { data: { detail: {
      error_kind: 'currency_mismatch', message: 'This asset is priced from a GBP pack. Nothing is converted.' } } } })
    wrap(<ReferenceApplyDrawer open onClose={() => {}} componentClass="Generator" name="pv"
      technology="solar-utility" projectionYear={2030} />)
    expect((await screen.findByTestId('ref-apply-refused')).textContent).toContain('Nothing is converted')
    expect(api.apply).not.toHaveBeenCalled()
  })
})

const LIFE = { source_release: 'August 2026', currency: 'EUR', currency_year: 2025, price_basis: 'real',
  not_stated: ['stack replacement cost is not published', 'a', 'b', 'c', 'd', 'e', 'f'] }
const openPv = async () => {
  wrap(<LibraryReferences />)
  fireEvent.click(await screen.findByRole('button', { name: 'Utility-scale PV, fixed tilt, 2030' }))
  return screen.findByTestId('lib-reference-detail')
}

describe('LibraryReferences labels (LG-17)', () => {
  for (const mode of ['guided', 'expert'] as const) {
    it(`states applicability, prices and pack version in words, never ids or hashes (${mode})`, async () => {
      useUIStore.setState({ mode } as never)
      const detail = await openPv()
      expect(screen.getByTestId('lib-reference-prices').textContent)
        .toBe('Prices in 2025 euros. Compared with the defaults pack 2026-10-20.')
      expect(detail.textContent).toContain('DEA Danish representative technology benchmark.')
      expect(detail.textContent).not.toContain('..')
      expect(detail.textContent).not.toMatch(/sha256|[0-9a-f]{8,}/)
    })
  }

  it('shows the lifecycle release, prices and a folded not-stated list', async () => {
    api.detail.mockResolvedValue({ ...DETAIL, lifecycle: LIFE } as never)
    await openPv()
    const box = screen.getByTestId('lib-reference-lifecycle')
    expect(box.textContent).toContain('Source release: August 2026. Prices in 2025 euros, in real terms.')
    expect(box.textContent).not.toMatch(/\bEUR\b|\breal\b(?! terms)/)
    const list = screen.getByTestId('lib-reference-lifecycle-not-stated')
    expect(list.querySelectorAll('li')).toHaveLength(5)
    expect(list.textContent).toContain('Stack replacement cost is not published.')
    fireEvent.click(screen.getByRole('button', { name: '(2 more) Show all' }))
    expect(list.querySelectorAll('li')).toHaveLength(7)
  })

  it('says in the standing words when the lifecycle details are unavailable, with no exception text', async () => {
    api.detail.mockResolvedValue({ ...DETAIL, lifecycle: null, lifecycle_unavailable: 'Traceback boom' } as never)
    const detail = await openPv()
    const note = screen.getByTestId('lib-reference-lifecycle-unavailable')
    expect(note.getAttribute('role')).toBe('status')
    expect(note.textContent).toBe('The lifecycle details could not be read. Try again in a moment. The cost comparison above is not affected.')
    expect(detail.textContent).not.toContain('boom')
    expect(screen.getByTestId('lib-reference-comparison')).toBeTruthy()
  })

  it('renders a display-only entry with every comparison field null, in plain words', async () => {
    api.detail.mockResolvedValue({ scope: 'common', reference: null, pack: null, comparison: null, battery: { x: 1 } } as never)
    const detail = await openPv()
    expect(detail.textContent).toBe('No cost reference to show for this entry.')
    expect(screen.queryByTestId('lib-reference-comparison')).toBeNull()
    expect(screen.queryByTestId('lib-reference-use')).toBeNull()
  })

  it('the apply drawer states applicability and prices once, before the checklist', async () => {
    api.preview.mockResolvedValue(preview({}))
    wrap(<ReferenceApplyDrawer open onClose={() => {}} componentClass="Generator" name="pv"
      technology="solar-utility" projectionYear={2030} />)
    const scope = await screen.findByTestId('ref-apply-scope')
    expect(scope.textContent).toBe('DEA Danish representative technology benchmark. Prices in 2025 euros.')
  })
})

describe('spellOutNotes', () => {
  it('spells out an abbreviation the first time only', () => {
    expect(spellOutNotes(['FOM a', 'FOM b', 'LHV c'])).toEqual(['fixed O&M (FOM) a', 'FOM b', 'lower heating value (LHV) c'])
  })
})

describe('sourceWords', () => {
  it('reads a workbook cell and a file path in words', async () => {
    const { sourceWords } = await import('./referenceWords')
    expect(sourceWords('Danish Energy Agency / Energinet; 22 Utility-scale PV!D17'))
      .toBe('Danish Energy Agency / Energinet, sheet "22 Utility-scale PV", cell D17')
    expect(sourceWords('Danish Energy Agency, inputs/technology_data_for_el_and_dh.xlsx'))
      .toBe('Danish Energy Agency technology data')
    expect(sourceWords('my quote')).toBe('my quote')
  })
})

describe('euro notation in the shared edit card', () => {
  it('is off unless asked: every other card keeps the backend words', () => {
    render(<EditCardTable card={CARD as never} guided />)
    const card = screen.getByTestId('chat-edit-card')
    expect(card.textContent).toContain('EUR/kW')
    expect(card.textContent).toMatch(/stored as \S+ EUR\/MW/)
    expect(card.textContent).toContain('2025 EUR price data')
  })

  it('leaves another currency and a share as they are', () => {
    expect(euroUnit('GBP/MW')).toBe('GBP/MW')
    expect(euroYears('2025 GBP price data')).toBe('2025 GBP price data')
    expect(quantityWords(5000, 'GBP/MW')).toBe('5,000 GBP/MW')
    expect(quantityWords(0.02, 'share/year')).toBe('2 % per year')
    expect(priceYearWords(2025, 'share/year')).toBe('')
    expect(quantityWords(12_300, 'EUR/MW/yr')).toBe('€\u00a012.3/kW per year')
  })
})
