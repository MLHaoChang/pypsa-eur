// The business-case line table (business-case 09): the Unit select offers only
// what the quantity source allows, every refusal sits on its row and column,
// a spreadsheet paste fills the per-year grid, the preset applies and saves with
// If-Match, and a 412 asks for a reload.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  businessCaseApi, BusinessCaseRejected, StaleEditError,
  type BusinessCaseConfig, type BusinessCaseOptions, type LineItem,
} from '../../../api/businessCase'
import BusinessCaseLines from './BusinessCaseLines'
import { financeApi } from '../../../api/finance'
import { useUIStore } from '../../../store/uiStore'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'

vi.mock('../../../api/businessCase', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/businessCase')>()
  return { ...actual, businessCaseApi: {
    getInputs: vi.fn(), putInputs: vi.fn(), getOptions: vi.fn(), getPreset: vi.fn(), getStudy: vi.fn(),
  } }
})
const api = vi.mocked(businessCaseApi)
// The project currency for the price hints (walk 04): the finance inputs' EUR.
vi.mock('../../../api/finance', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/finance')>()
  return { ...actual, financeApi: { ...actual.financeApi,
    getFinance: vi.fn().mockResolvedValue({ finance: { currency: 'EUR' }, digest: 'f1', status: 'ok' }) } }
})

const OPTS: BusinessCaseOptions = {
  template_id: 'eh_h2_hub',
  variants: { merchant: 'Merchant hub' },
  offered_rows: [{ label: 'Staff', units: ['unit'], sources: ['typed'],
    line: { name: 'Staff', kind: 'opex', category: 'staff', unit: 'unit', quantity_source: 'typed', escalation: 'opex' } }],
  categories: { revenue: ['product_sale', 'by_product'], opex: ['staff', 'maintenance'], capex: ['facility'] },
  escalations: ['opex', 'capex', 'contract'],
  units_by_source: {
    typed: { revenue: ['MWh', 'kg', 't'], opex: ['MWh', 'kg', 't', 'unit'], capex: ['unit', 'lump'] },
    share_of: { revenue: ['share'], opex: ['share'], capex: ['share'] },
    linked: { 'served_h2.h2_load': { revenue: ['MWh_H2', 'kg'], opex: ['MWh_H2', 'kg'], capex: ['MWh_H2', 'kg'] } },
  },
  catalogue_version: '1',
  outputs: [{ id: 'served_h2.h2_load', label: 'H2 served to h2_load', units: ['MWh_H2', 'kg'], derived: false }],
  outputs_reason: null,
  horizon: [2030, 2032],
  base_year: 2030,
  refusals: [],
  refusals_reason: null,
}

const H2: LineItem = {
  name: 'H2 sales', kind: 'revenue', category: 'product_sale', unit: 'kg',
  quantity_source: 'linked:served_h2.h2_load@1', escalation: 'opex',
  hint: { low: 3, high: 6, unit: 'EUR/kg', source: 'Hydrogen bank auction', year: 2024 },
}
const CAPEX: LineItem = {
  name: 'Plant', kind: 'capex', category: 'facility', unit: 'lump', quantity_source: 'typed',
  quantity: 1, price: 5e6, escalation: 'capex', life_years: 20,
  assumed: { price: { key: 'k', value: 5e6, unit: 'EUR', source: 'Defaults pack', source_year: 2025, pack: 'p', status: 'assumed' } },
}
const config = (...lines: LineItem[]): BusinessCaseConfig => ({ inputs: { lines } })

function mount(cfg: BusinessCaseConfig | null, opts: Partial<BusinessCaseOptions> = {}) {
  api.getInputs.mockResolvedValue({ business_case: cfg, digest: 'd1', status: cfg ? 'ok' : 'not_set' })
  api.getOptions.mockResolvedValue({ ...OPTS, ...opts })
  api.getStudy.mockResolvedValue(null)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><BusinessCaseLines /></QueryClientProvider>)
}
const optionsOf = (el: HTMLElement) => within(el).getAllByRole('option').map(o => (o as HTMLOptionElement).value)

beforeEach(() => { vi.clearAllMocks() })
afterEach(() => cleanup())

describe('the Unit select', () => {
  it('offers a linked line its output’s units only', async () => {
    mount(config(H2))
    const unit = await screen.findByLabelText('Unit, H2 sales')
    expect(optionsOf(unit)).toEqual(['MWh_H2', 'kg'])
    expect(screen.getByTestId('bc-from-model')).toBeTruthy()
  })
  it('offers a typed line its kind’s units, and share for a share', async () => {
    mount(config(CAPEX, { name: 'Maint', kind: 'opex', category: 'maintenance', unit: 'share',
                          quantity_source: 'share_of:capex', quantity: 0.02, escalation: 'opex' }))
    expect(optionsOf(await screen.findByLabelText('Unit, Plant'))).toEqual(['unit', 'lump'])
    expect(optionsOf(screen.getByLabelText('Unit, Maint'))).toEqual(['share'])
  })
  it('switching the source to typed picks a unit the kind allows', async () => {
    mount(config(H2))
    fireEvent.change(await screen.findByLabelText('Quantity from, H2 sales'), { target: { value: 'typed' } })
    const unit = screen.getByLabelText('Unit, H2 sales') as HTMLSelectElement
    expect(optionsOf(unit)).toEqual(['MWh', 'kg', 't'])
    expect(unit.value).toBe('kg')
  })
})

describe('refusals sit on their row and column (G9)', () => {
  it('places the stored lines’ refusals, in words', async () => {
    mount(config(H2, CAPEX), { refusals: [
      { code: 'business_case_refused', refusal: 'price_not_established', field: 'lines[0].price', message: 'x' },
      { code: 'business_case_refused', refusal: 'life_missing', field: 'lines[1].life_years', message: 'x' },
    ] })
    const rows = await screen.findAllByTestId('bc-row-refusals')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toMatch(/^Price: not established/)
    expect(rows[1].textContent).toMatch(/^Life \(years\): needed for capex/)
    expect(screen.getByLabelText('Price, H2 sales').getAttribute('aria-invalid')).toBe('true')
    // A refusal on a detail column offers the way to it on its own line.
    fireEvent.click(within(rows[1]).getByRole('button', { name: 'Show details' }))
    expect(screen.getByLabelText('Life (years), Plant')).toBeTruthy()
  })
  it('hides them while there are unsaved edits, and says why', async () => {
    mount(config(H2), { refusals: [
      { code: 'business_case_refused', refusal: 'price_not_established', field: 'lines[0].price', message: 'x' },
    ] })
    await screen.findByTestId('bc-row-refusals')
    fireEvent.change(screen.getByLabelText('Price, H2 sales'), { target: { value: '4' } })
    expect(screen.queryByTestId('bc-row-refusals')).toBeNull()
    expect(screen.getByTestId('bc-unsaved')).toBeTruthy()
  })
  it('places a 422 from the save on its cell', async () => {
    mount(config(CAPEX))
    fireEvent.change(await screen.findByLabelText('Price, Plant'), { target: { value: '6000000' } })
    api.putInputs.mockRejectedValue(new BusinessCaseRejected({ code: 'business_case_inputs_invalid',
      errors: [{ loc: ['body', 'business_case', 'inputs', 'lines', '0', 'life_years'], msg: 'Input should be greater than or equal to 1' }] }))
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    const row = await screen.findByTestId('bc-row-refusals')
    expect(row.textContent).toMatch(/^Life \(years\): Input should be/)
  })
  it('asks kW per GPU beside a GPU-hour line linked to the model, and saves it (C#19)', async () => {
    const gpu: LineItem = { name: 'GPU hours', kind: 'revenue', category: 'compute', unit: 'GPU_h',
      quantity_source: 'linked:it_energy.it_load@1', escalation: 'opex' }
    mount(config(gpu, CAPEX))
    const field = await screen.findByLabelText('kW per GPU')
    // Why the field is there (UX plan GO, point 4).
    expect(screen.getByTestId('bc-kw-per-gpu').textContent).toMatch(/the GPU-hour line takes its quantity from the model/)
    fireEvent.change(field, { target: { value: '1.2' } })
    api.putInputs.mockResolvedValue({ business_case: { ...config(gpu, CAPEX), kw_per_gpu: 1.2 }, digest: 'd2', status: 'ok' })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalled())
    expect(api.putInputs.mock.calls[0][0]!.kw_per_gpu).toBe(1.2)
  })
  it('a refused kW per GPU marks its field and says so in words', async () => {
    const gpu: LineItem = { name: 'GPU hours', kind: 'revenue', category: 'compute', unit: 'GPU_h',
      quantity_source: 'linked:it_energy.it_load@1', escalation: 'opex' }
    mount(config(gpu))
    fireEvent.change(await screen.findByLabelText('kW per GPU'), { target: { value: '0' } })
    api.putInputs.mockRejectedValue(new BusinessCaseRejected({ code: 'business_case_inputs_invalid',
      errors: [{ loc: ['body', 'business_case', 'kw_per_gpu'], msg: 'Input should be greater than 0' }] }))
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    expect((await screen.findByTestId('bc-kw-refusal')).textContent).toBe('kW per GPU: enter a number above 0.')
    // Beside its field, not in the case-level list (shots on PR A).
    expect(screen.queryByTestId('bc-case-refusals')).toBeNull()
    expect(screen.getByLabelText('kW per GPU').getAttribute('aria-invalid')).toBe('true')
  })
  it('asks kW per GPU for a line reading GPUs added, beside a typed GPU-hour line', async () => {
    const typedGpu: LineItem = { name: 'GPU hours', kind: 'revenue', category: 'compute', unit: 'GPU_h',
      quantity_source: 'typed', quantity: 1000, escalation: 'opex' }
    const hw: LineItem = { ...CAPEX, name: 'IT hardware', unit: 'unit', quantity_source: 'linked:gpus_added@1' }
    mount(config(typedGpu, hw))
    expect(await screen.findByLabelText('kW per GPU')).toBeTruthy()
    cleanup()
    mount(config(typedGpu, CAPEX))
    await screen.findByLabelText('Unit, GPU hours')
    expect(screen.queryByLabelText('kW per GPU')).toBeNull()
  })
  it('asks no kW per GPU without a linked GPU-hour line', async () => {
    mount(config(H2, CAPEX))
    await screen.findByLabelText('Unit, H2 sales')
    expect(screen.queryByLabelText('kW per GPU')).toBeNull()
  })
  it('says the lines are checked once the investment case has run', async () => {
    mount(config(H2), { refusals: null, refusals_reason: 'investment_case_missing' })
    expect((await screen.findByTestId('bc-refusals-reason')).textContent).toMatch(/Run the investment case/)
  })
  it('a busy model reads busy, not out of date (PG-09 Y1)', async () => {
    mount(config(H2), { refusals: null, refusals_reason: 'network_busy' })
    const text = (await screen.findByTestId('bc-refusals-reason')).textContent ?? ''
    expect(text).toMatch(/^The model is busy/)
    expect(text).not.toMatch(/out of date/)
  })
})

describe('revenue prices', () => {
  it('an empty revenue price reads not established, with the public range beside it, never filled', async () => {
    mount(config(H2))
    expect(await screen.findByTestId('bc-not-established')).toBeTruthy()
    expect(screen.getByTestId('bc-hint').textContent).toBe('Public range 3–6 EUR per kg · Hydrogen bank auction, 2024')
    expect((screen.getByLabelText('Price, H2 sales') as HTMLInputElement).value).toBe('')
  })
  it('a range in another currency says so and is never converted (walk 04)', async () => {
    mount(config({ ...H2, hint: { ...H2.hint!, unit: 'GBP/kW_year' } }))
    expect((await screen.findByTestId('bc-hint-currency')).textContent)
      .toBe('In GBP, not converted: type the price in EUR, the project currency.')
  })
  it('a range in the project currency adds no note', async () => {
    mount(config(H2))
    await screen.findByTestId('bc-hint')
    expect(screen.queryByTestId('bc-hint-currency')).toBeNull()
  })
})

describe('the per-year grid', () => {
  it('pastes a spreadsheet row from the cell into the years, never text as 0', async () => {
    mount(config(CAPEX))
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of Plant' }))
    const first = screen.getByLabelText('Price 2030, Plant')
    fireEvent.paste(first, { clipboardData: { getData: () => '100\tabc\t300\t400' } })
    expect((screen.getByLabelText('Price 2030, Plant') as HTMLInputElement).value).toBe('100')
    expect((screen.getByLabelText('Price 2031, Plant') as HTMLInputElement).value).toBe('')
    expect((screen.getByLabelText('Price 2032, Plant') as HTMLInputElement).value).toBe('300')
    expect(screen.getByTestId('bc-paste-note').textContent)
      .toBe('2 pasted · 1 not a number (2031), left as they were · 1 past 2032, not used')
  })
})

describe('preset, add, save', () => {
  it('applies the preset, then saves it with If-Match', async () => {
    mount(null)
    api.getPreset.mockResolvedValue({ template_id: 'eh_h2_hub', variants: OPTS.variants,
      business_case: { inputs: { preset: 'eh_h2_hub.merchant@1', lines: [H2, CAPEX] } } })
    fireEvent.click(await screen.findByRole('button', { name: 'Apply preset' }))
    await screen.findByLabelText('Unit, H2 sales')
    expect(api.getPreset).toHaveBeenCalledWith('merchant')
    api.putInputs.mockResolvedValue({ business_case: config(H2, CAPEX), digest: 'd2', status: 'ok' })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalled())
    const [body, ifMatch] = api.putInputs.mock.calls[0]
    expect(ifMatch).toBe('d1')
    expect(body!.inputs.lines.map(l => l.name)).toEqual(['H2 sales', 'Plant'])
    expect(await screen.findByText('Lines saved.')).toBeTruthy()
  })
  it('a preset replaces the lines only: the receivable days stay', async () => {
    mount({ inputs: { receivable_days: 45, lines: [] } })
    api.getPreset.mockResolvedValue({ template_id: 'eh_h2_hub', variants: OPTS.variants,
      business_case: { inputs: { preset: 'eh_h2_hub.merchant@1', lines: [CAPEX] } } })
    fireEvent.click(await screen.findByRole('button', { name: 'Apply preset' }))
    await screen.findByLabelText('Unit, Plant')
    api.putInputs.mockResolvedValue({ business_case: config(CAPEX), digest: 'd2', status: 'ok' })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalled())
    expect(api.putInputs.mock.calls[0][0]!.inputs).toMatchObject({ receivable_days: 45, preset: 'eh_h2_hub.merchant@1' })
  })
  it('a preset keeps a typed revenue price and fills kW per GPU as Assumed; an edit makes it Stated (C#19)', async () => {
    const gpu: LineItem = { name: 'GPU-hours', kind: 'revenue', category: 'service_fee', unit: 'GPU_h',
      quantity_source: 'linked:it_energy@1', escalation: 'opex' }
    const kwa = { value: 1.275, unit: 'kW/GPU', source: 'NVIDIA DGX H100 system datasheet', source_year: 2023,
                  range_low: 0.9, range_high: 1.85, status: 'assumed' as const }
    mount(config({ ...gpu, price: 3.1 }))
    api.getPreset.mockResolvedValue({ template_id: 'eh_datacenter', variants: OPTS.variants,
      business_case: { inputs: { preset: 'eh_datacenter.gpu_cloud@1', lines: [gpu, CAPEX] },
                       kw_per_gpu: 1.275, kw_per_gpu_assumed: kwa } })
    fireEvent.click(await screen.findByRole('button', { name: 'Apply preset' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Replace' }))
    await screen.findByText('Preset applied. Values you typed were kept. Review the lines, then save.')
    const field = screen.getByLabelText('kW per GPU') as HTMLInputElement
    await waitFor(() => expect(field.value).toBe('1.275'))
    const pill = screen.getByTestId('bc-kw-provenance')
    expect(pill.textContent).toBe('Assumed')
    expect(pill.getAttribute('title')).toBe('kW per GPU: NVIDIA DGX H100 system datasheet, 2023 (range 0.9–1.85 kW per GPU)')
    expect((screen.getByLabelText('Price, GPU-hours') as HTMLInputElement).value).toBe('3.1')
    fireEvent.change(field, { target: { value: '1.4' } })
    expect(screen.getByTestId('bc-kw-provenance').textContent).toBe('Stated')
    api.putInputs.mockResolvedValue({ business_case: { ...config(gpu, CAPEX), kw_per_gpu: 1.4 }, digest: 'd2', status: 'ok' })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalled())
    expect(api.putInputs.mock.calls[0][0]).toMatchObject({ kw_per_gpu: 1.4, kw_per_gpu_assumed: null })
  })
  it('a linked line reads in words when the outputs are not offered, never the engine id', async () => {
    mount(config(H2), { outputs: null, outputs_reason: 'no_current_solve' })
    const src = await screen.findByLabelText('Quantity from, H2 sales') as HTMLSelectElement
    expect(src.selectedOptions[0].textContent).toBe('From the model (outputs not offered now)')
    expect(screen.getByTestId('bc-outputs-reason').textContent).toMatch(/no current solve; run the optimisation/)
  })
  it('asks before a preset replaces lines', async () => {
    mount(config(CAPEX))
    fireEvent.click(await screen.findByRole('button', { name: 'Apply preset' }))
    expect(screen.getByTestId('bc-preset-confirm').textContent).toMatch(
      /^Replace the 1 line with the preset\? It fills empty and assumed values\. Values you typed stay on lines that match the preset's, and a line the preset lacks stays if you\s+typed a value in it\. Other lines are replaced or removed\./)
    expect(api.getPreset).not.toHaveBeenCalled()
  })
  it('adds an offered row with a unique name, and a blank line', async () => {
    mount(config(CAPEX), { offered_rows: [{ ...OPTS.offered_rows[0], label: 'Staff costs' }] })
    fireEvent.change(await screen.findByTestId('bc-add'), { target: { value: '0' } })
    expect(screen.getByLabelText('Unit, Staff')).toBeTruthy()
    fireEvent.change(screen.getByTestId('bc-add'), { target: { value: 'blank:revenue' } })
    expect((screen.getByLabelText('Category, New line 1') as HTMLSelectElement).value).toBe('product_sale')
  })
  it('does not offer again an offered row already among the lines (a kept Staff line)', async () => {
    mount(config({ ...CAPEX, name: 'Staff', kind: 'opex', category: 'staff', unit: 'unit', assumed: {} }))
    const add = await screen.findByTestId('bc-add')
    const staff = within(add).getByRole('option', { name: 'Staff (already a line)' }) as HTMLOptionElement
    expect(staff.disabled).toBe(true)
    fireEvent.change(add, { target: { value: '0' } })
    expect(screen.queryByLabelText('Unit, Staff 2')).toBeNull()
    expect(screen.getAllByLabelText(/^Unit, /)).toHaveLength(1)
  })
  it('the preset needs the finance inputs: the refusal links to them', async () => {
    mount(null)
    api.getPreset.mockRejectedValue(new BusinessCaseRejected({ code: 'finance_inputs_missing', message: 'x' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Apply preset' }))
    expect((await screen.findByTestId('bc-open-finance')).textContent).toBe('Finance inputs ›')
  })
  it('discarding asks first and names what is lost', async () => {
    mount(config(CAPEX))
    fireEvent.change(await screen.findByLabelText('Price, Plant'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Discard changes' }))
    expect(screen.getByTestId('bc-discard-confirm').textContent).toMatch(/^Discard the unsaved changes to the lines\?/)
    expect(api.getInputs).toHaveBeenCalledTimes(1)
  })
  it('a 412 asks for a reload', async () => {
    mount(config(CAPEX))
    fireEvent.change(await screen.findByLabelText('Price, Plant'), { target: { value: '1' } })
    api.putInputs.mockRejectedValue(new StaleEditError('changed'))
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    expect(await screen.findByTestId('bc-stale')).toBeTruthy()
  })
  it('an edit to an assumed value makes it stated', async () => {
    mount(config(CAPEX))
    expect((await screen.findByTestId('bc-provenance')).textContent).toBe('Assumed')
    fireEvent.change(screen.getByLabelText('Price, Plant'), { target: { value: '1' } })
    expect(screen.getByTestId('bc-provenance').textContent).toBe('Stated')
  })
  it('names every button', async () => {
    mount(config(H2, CAPEX))
    await screen.findByLabelText('Unit, H2 sales')
    expectAllButtonsNamed(document.body)
  })
})

// GK B W4 (business case 10): a break-even line names a revenue line, so renaming,
// retyping or removing that line clears the choice; the save still carries If-Match.
describe('the break-even line', () => {
  const withBe = () => ({ ...config(H2, CAPEX), break_even_line: 'H2 sales' })
  const saved = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    return api.putInputs.mock.calls[0]
  }
  beforeEach(() => {
    api.putInputs.mockImplementation(async (cfg) => ({ business_case: cfg, digest: 'd2', status: 'ok' }))
  })

  it('is chosen in the draft and saved with the lines', async () => {
    mount(config(H2, CAPEX))
    fireEvent.change(await screen.findByLabelText('Break-even on'), { target: { value: 'H2 sales' } })
    const [cfg, ifMatch] = await saved()
    expect(cfg?.break_even_line).toBe('H2 sales')
    expect(ifMatch).toBe('d1')
  })
  it('stays when another line changes', async () => {
    mount(withBe())
    fireEvent.change(await screen.findByLabelText('Price, Plant'), { target: { value: '1' } })
    expect((await saved())[0]?.break_even_line).toBe('H2 sales')
  })
  it('clears when its line is renamed', async () => {
    mount(withBe())
    fireEvent.change(await screen.findByLabelText('Name, line 1'), { target: { value: 'H2 offtake' } })
    expect((screen.getByLabelText('Break-even on') as HTMLSelectElement).value).toBe('')
    expect((await saved())[0]?.break_even_line).toBeNull()
  })
  it('clears when its line is retyped', async () => {
    mount(withBe())
    fireEvent.change(await screen.findByLabelText('Kind, H2 sales'), { target: { value: 'opex' } })
    expect((await saved())[0]?.break_even_line).toBeNull()
  })
  it('clears when its line is removed', async () => {
    mount(withBe())
    fireEvent.click(await screen.findByRole('button', { name: 'Remove H2 sales' }))
    expect((await saved())[0]?.break_even_line).toBeNull()
  })
  it('a clear does not get past a stale If-Match', async () => {
    mount(withBe())
    fireEvent.click(await screen.findByRole('button', { name: 'Remove H2 sales' }))
    api.putInputs.mockRejectedValue(new StaleEditError('changed'))
    const [cfg, ifMatch] = await saved()
    expect(cfg?.break_even_line).toBeNull()
    expect(ifMatch).toBe('d1')
    expect(await screen.findByTestId('bc-stale')).toBeTruthy()
  })
})

// BC 15: the volume factor (lease-up) strip under the table, saved with the lines.
describe('the volume factor strip', () => {
  const saved = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    return api.putInputs.mock.calls[0][0]!.inputs
  }
  const cell = (y: number) => screen.getByLabelText(`Volume factor (lease-up), % ${y}`) as HTMLInputElement
  beforeEach(() => {
    api.putInputs.mockImplementation(async (cfg) => ({ business_case: cfg, digest: 'd2', status: 'ok' }))
  })

  it('at default every operating year is blank (100 %) and the save adds nothing', async () => {
    mount(config(CAPEX))
    await screen.findByTestId('bc-volume-factor')
    expect([2030, 2031, 2032].map(y => [cell(y).value, cell(y).placeholder])).toEqual([['', '100'], ['', '100'], ['', '100']])
    expect(screen.getByTestId('bc-vf-key').textContent).toBe('Blank = 100 %')
    expect(screen.getByTestId('bc-vf-scope').textContent).toMatch(/^Scales: lines priced on the model's served output/)
    fireEvent.change(screen.getByLabelText('Price, Plant'), { target: { value: '1' } })
    expect(await saved()).not.toHaveProperty('volume_factor_by_year')
  })
  it('an edit marks the draft unsaved and saves fractions in the one PUT', async () => {
    mount(config(CAPEX))
    await screen.findByTestId('bc-volume-factor')
    fireEvent.change(cell(2031), { target: { value: '60' } })
    expect(screen.getByTestId('bc-unsaved')).toBeTruthy()
    const inputs = await saved()
    expect(inputs.volume_factor_by_year).toEqual({ 2031: 0.6 })
    expect(inputs.lines).toHaveLength(1)
  })
  it('refuses an entry outside 0..100 beside the strip, keeps it, and holds the save', async () => {
    mount(config(CAPEX))
    await screen.findByTestId('bc-volume-factor')
    fireEvent.change(cell(2031), { target: { value: '150' } })
    expect(cell(2031).value).toBe('150')
    expect(cell(2031).getAttribute('aria-invalid')).toBe('true')
    expect(cell(2031).className).toContain('border-danger')
    expect(screen.getByTestId('bc-vf-refusals').textContent).toBe('Volume factor (lease-up) 2031: must be between 0 and 100 %')
    expect((screen.getByRole('button', { name: 'Save the lines' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('bc-save-off').textContent).toMatch(/Fix the volume factor/)
    fireEvent.change(cell(2031), { target: { value: '' } })
    expect(screen.queryByTestId('bc-vf-refusals')).toBeNull()
  })
  it('sets every operating year at once', async () => {
    mount(config(CAPEX))
    await screen.findByTestId('bc-volume-factor')
    fireEvent.change(screen.getByLabelText('Set all years, %'), { target: { value: '50' } })
    fireEvent.click(screen.getByRole('button', { name: 'Set all years' }))
    expect(cell(2032).value).toBe('50')
    expect((await saved()).volume_factor_by_year).toEqual({ 2030: 0.5, 2031: 0.5, 2032: 0.5 })
  })
  it('shows a save’s validation error on the strip, not with the lines', async () => {
    mount(config(CAPEX))
    await screen.findByTestId('bc-volume-factor')
    fireEvent.change(cell(2030), { target: { value: '40' } })
    api.putInputs.mockRejectedValue(new BusinessCaseRejected({ code: 'business_case_inputs_invalid',
      errors: [{ loc: ['body', 'business_case', 'inputs', 'volume_factor_by_year', '2030'], msg: 'Input should be a finite number' }] }))
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    expect((await screen.findByTestId('bc-vf-refusals')).textContent)
      .toBe('Volume factor (lease-up), % 2030: Input should be a finite number')
    expect(cell(2030).getAttribute('aria-invalid')).toBe('true')
    expect(screen.queryByTestId('bc-case-refusals')).toBeNull()
  })
  it('the stale message names the strip', async () => {
    mount(config(CAPEX))
    await screen.findByTestId('bc-volume-factor')
    fireEvent.change(cell(2030), { target: { value: '40' } })
    api.putInputs.mockRejectedValue(new StaleEditError('changed'))
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    expect((await screen.findByTestId('bc-stale')).textContent).toMatch(/The lines or the volume factor changed elsewhere/)
  })
  it('Remove on the report’s ignored years takes them out of the draft; Save writes it', async () => {
    api.getStudy.mockResolvedValueOnce({ status: 'done', report: { pnl: {
      years: [2030, 2031, 2032], streams: {}, rows: {}, volume_factor: { 2031: 0.6 }, volume_factor_ignored: [2029],
    } } })
    mount({ inputs: { lines: [CAPEX], volume_factor_by_year: { 2029: 0.5, 2031: 0.6 } } })
    const line = await screen.findByTestId('bc-volume-factor-ignored')
    expect(line.textContent).toMatch(/^Ignored, outside the operating years: 2029/)
    fireEvent.click(within(line).getByRole('button', { name: /Remove/ }))
    expect(screen.getByTestId('bc-unsaved')).toBeTruthy()
    expect((await saved()).volume_factor_by_year).toEqual({ 2031: 0.6 })
  })
})

describe('a capex line with no terminal-value method (#21)', () => {
  const finance = (terminal_value?: { method: string }) =>
    vi.mocked(financeApi.getFinance).mockResolvedValue(
      { finance: { currency: 'EUR', ...(terminal_value ? { terminal_value } : {}) }, digest: 'f1', status: 'ok' } as never)
  afterEach(() => { finance() })

  it('says the plant has no end-of-life value and links to the setting', async () => {
    finance({ method: 'none' })
    mount(config(CAPEX))
    const note = await screen.findByTestId('bc-terminal-missing')
    expect(note.textContent).toContain('Plant has no end-of-life value: choose a terminal-value method that can price it.')
    expect(within(note).getByTestId('bc-open-terminal').textContent).toContain('Terminal value')
    // The link opens the finance panel and asks it to scroll to the terminal-value field.
    useUIStore.setState({ terminalValueScrollRequest: false })
    fireEvent.click(within(note).getByTestId('bc-open-terminal'))
    expect(useUIStore.getState().terminalValueScrollRequest).toBe(true)
  })
  it('says it too when the finance inputs leave the method unset', async () => {
    finance()
    mount(config(CAPEX))
    expect(await screen.findByTestId('bc-terminal-missing')).toBeTruthy()
  })
  it('says nothing once the project has a method, or when there is no capex line', async () => {
    finance({ method: 'remaining_life_annuity' })
    mount(config(CAPEX))
    await screen.findByLabelText('Unit, Plant')
    expect(screen.queryByTestId('bc-terminal-missing')).toBeNull()
    cleanup()
    finance({ method: 'none' })
    mount(config(H2))
    await screen.findByLabelText('Unit, H2 sales')
    expect(screen.queryByTestId('bc-terminal-missing')).toBeNull()
  })
})

describe('the de-rating of a capacity payment (#21)', () => {
  const CAP: LineItem = {
    name: 'Capacity payment', kind: 'revenue', category: 'capacity_payment', unit: 'kW_year',
    quantity_source: 'linked:capacity.StorageUnit.bess@1', escalation: 'opex',
  }
  it('shows its refusal on the field, which opens from the row and takes a value in 0 to 1', async () => {
    mount(config(CAP), { refusals: [
      { code: 'business_case_refused', refusal: 'derating_missing', field: 'lines[0].derating', message: 'x' },
    ] })
    const row = await screen.findByTestId('bc-row-refusals')
    expect(row.textContent).toMatch(/^De-rating: set the share of the capacity the market pays for/)
    fireEvent.click(within(row).getByRole('button', { name: 'Show details' }))
    const field = screen.getByLabelText('De-rating, Capacity payment') as HTMLInputElement
    expect(field.getAttribute('aria-invalid')).toBe('true')
    expect(field.value).toBe('')  // no default
    fireEvent.change(field, { target: { value: '0.9' } })
    await waitFor(() => expect((screen.getByLabelText('De-rating, Capacity payment') as HTMLInputElement).value).toBe('0.9'))
  })
  it('is offered on a capacity payment linked to capacity only', async () => {
    mount(config(H2, { ...CAP, name: 'Typed fee', quantity_source: 'typed', unit: 'MWh' }))
    fireEvent.click(await screen.findByLabelText('Show details of Typed fee'))
    await screen.findByLabelText('Money year, Typed fee')  // its details are open
    expect(screen.queryByLabelText(/^De-rating/)).toBeNull()
    fireEvent.click(screen.getByLabelText('Show details of H2 sales'))
    expect(screen.queryByLabelText(/^De-rating/)).toBeNull()
  })
})

describe('Indexation: % per year, stored as a fraction (bc-23)', () => {
  const CONTRACT: LineItem = {
    name: 'GoO', kind: 'revenue', category: 'by_product', unit: 'MWh', quantity_source: 'typed',
    quantity: 1, price: 1, escalation: 'contract', indexation: 0.07,
  }
  const field = () => screen.getByLabelText('Indexation, GoO') as HTMLInputElement
  const open = async () => {
    mount(config(CONTRACT))
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of GoO' }))
  }
  beforeEach(() => {
    api.putInputs.mockImplementation(async (cfg) => ({ business_case: cfg, digest: 'd2', status: 'ok' }))
  })

  it('shows the stored fraction as % per year, without float noise, with its unit', async () => {
    await open()
    expect(field().value).toBe('7')
    expect(screen.getByTestId('bc-line-details').textContent).toContain('%/yr')
    expect(screen.getByTestId('bc-line-details').textContent).not.toMatch(/fraction/)
  })
  it('shows 0.0215 as 2.15, not with float noise', async () => {
    mount(config({ ...CONTRACT, indexation: 0.0215 }))
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of GoO' }))
    expect(field().value).toBe('2.15')
  })
  it('an untouched field sends no write, even after focus and blur', async () => {
    await open()
    fireEvent.focus(field()); fireEvent.blur(field())
    expect(api.putInputs).not.toHaveBeenCalled()
    expect((screen.getByRole('button', { name: 'Save the lines' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.queryByTestId('bc-unsaved')).toBeNull()
  })
  it.each([['2', 0.02], ['7', 0.07], ['-5', -0.05], ['2.15', 0.0215]])('typing %s stores exactly %s', async (typed, stored) => {
    mount(config({ ...CONTRACT, indexation: 0.03 })) // a start that none of the typed values equals
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of GoO' }))
    fireEvent.change(field(), { target: { value: typed } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    expect(api.putInputs.mock.calls[0][0]!.inputs.lines[0].indexation).toBe(stored)
  })
  it('clearing stores nothing, never 0; a typed 0 stays 0', async () => {
    await open()
    fireEvent.change(field(), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    expect(api.putInputs.mock.calls[0][0]!.inputs.lines[0].indexation ?? null).toBeNull()
    cleanup(); vi.clearAllMocks(); api.putInputs.mockImplementation(async (cfg) => ({ business_case: cfg, digest: 'd2', status: 'ok' }))
    await open()
    fireEvent.change(field(), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    expect(api.putInputs.mock.calls[0][0]!.inputs.lines[0].indexation).toBe(0)
  })
  it('200 is not saved silently: it asks for a confirmation first', async () => {
    await open()
    fireEvent.change(field(), { target: { value: '200' } })
    expect(screen.getByTestId('bc-indexation-confirm').textContent).toContain('200 %/yr')
    const save = screen.getByRole('button', { name: 'Save the lines' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    expect(screen.getByTestId('bc-save-off').textContent).toContain('GoO')
    fireEvent.click(within(screen.getByTestId('bc-indexation-confirm')).getByRole('checkbox'))
    expect(save.disabled).toBe(false)
  })
  const save = () => screen.getByRole('button', { name: 'Save the lines' }) as HTMLButtonElement
  const confirmBox = () => within(screen.getByTestId('bc-indexation-confirm')).getByRole('checkbox') as HTMLInputElement
  it('a rename drops the confirmation: the renamed line asks again', async () => {
    await open()
    fireEvent.change(field(), { target: { value: '15' } })
    fireEvent.click(confirmBox())
    expect(save().disabled).toBe(false)
    fireEvent.change(screen.getByLabelText('Name, line 1'), { target: { value: 'GoO renamed' } })
    expect(save().disabled).toBe(true)
    expect(confirmBox().checked).toBe(false)
  })
  it('renaming a line that already stores an unusual rate asks, it is a new line', async () => {
    mount(config({ ...CONTRACT, indexation: 0.15 }))
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of GoO' }))
    fireEvent.change(screen.getByLabelText('Quantity, GoO'), { target: { value: '2' } })
    expect(save().disabled).toBe(false) // the stored 15 %/yr under its stored name is not asked again
    fireEvent.change(screen.getByLabelText('Name, line 1'), { target: { value: 'GoO renamed' } })
    expect(save().disabled).toBe(true)
  })
  it('a confirmation does not carry to a deleted then re-added line of the same name', async () => {
    mount(config(CONTRACT, { ...CONTRACT, name: 'GoO2', indexation: 0.05 }))
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of GoO' }))
    fireEvent.change(field(), { target: { value: '15' } })
    fireEvent.click(confirmBox())
    fireEvent.click(screen.getByRole('button', { name: 'Remove GoO' }))
    fireEvent.change(screen.getByLabelText('Name, line 1'), { target: { value: 'GoO' } })
    fireEvent.click(await screen.findByRole('button', { name: 'Show details of GoO' }))
    fireEvent.change(field(), { target: { value: '15' } })
    expect(confirmBox().checked).toBe(false)
    expect(save().disabled).toBe(true)
  })
  it('a discard clears the confirmation', async () => {
    await open()
    fireEvent.change(field(), { target: { value: '15' } })
    fireEvent.click(confirmBox())
    fireEvent.click(screen.getByRole('button', { name: 'Discard changes' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Discard' }))
    await waitFor(() => expect(field().value).toBe('7'))
    fireEvent.change(field(), { target: { value: '15' } })
    expect(confirmBox().checked).toBe(false)
    expect(save().disabled).toBe(true)
  })
  it('a save clears the confirmation', async () => {
    await open()
    fireEvent.change(field(), { target: { value: '15' } })
    fireEvent.click(confirmBox())
    fireEvent.click(save())
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    api.getInputs.mockResolvedValue({ business_case: api.putInputs.mock.calls[0][0], digest: 'd2', status: 'ok' })
    fireEvent.change(field(), { target: { value: '25' } })
    expect(confirmBox().checked).toBe(false)
    expect(save().disabled).toBe(true)
  })
  it('a served refusal for the rate reads in words on its cell', async () => {
    mount(config(CONTRACT), { refusals: [
      { code: 'business_case_refused', refusal: 'indexation_out_of_range', field: 'lines[0].indexation', message: 'x' },
    ] })
    expect((await screen.findByTestId('bc-row-refusals')).textContent).toMatch(/^Indexation: between −20 and \+30 %\/yr/)
  })
})

describe('the volume class (BC 18)', () => {
  const SERVICE: LineItem = {
    name: 'Service', kind: 'revenue', category: 'product_sale', unit: 't', quantity_source: 'typed',
    quantity: 10, price: 50, escalation: 'opex',
  }
  const open = async (name: string) => {
    const row = (await screen.findByLabelText(`Name, line 1`)).closest('tr')!
    fireEvent.click(within(row).getAllByRole('button')[0])
    return screen.queryByLabelText(`Volume class, ${name}`) as HTMLSelectElement | null
  }
  beforeEach(() => {
    api.putInputs.mockImplementation(async (cfg) => ({ business_case: cfg, digest: 'd2', status: 'ok' }))
  })

  it('a typed revenue line offers the three classes, unset reading Not stated', async () => {
    mount(config(SERVICE))
    const sel = (await open('Service'))!
    expect(sel.value).toBe('')
    expect(within(sel).getAllByRole('option').map(o => o.textContent)).toEqual(
      ['Not stated', 'Fixed (never scales)', 'Follows volume (scales with lease-up)'])
    fireEvent.change(sel, { target: { value: 'volume' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    expect(api.putInputs.mock.calls[0][0]!.inputs.lines[0].volume_class).toBe('volume')
  })
  it('a linked line and a capex line offer none', async () => {
    mount(config(H2))
    expect(await open('H2 sales')).toBeNull()
    cleanup()
    mount(config(CAPEX))
    expect(await open('Plant')).toBeNull()
  })
  it('leaving typed or becoming capex clears a stated class', async () => {
    mount(config({ ...SERVICE, volume_class: 'fixed' }))
    expect((await open('Service'))!.value).toBe('fixed')
    fireEvent.change(screen.getByLabelText('Kind, Service'), { target: { value: 'capex' } })
    expect(screen.queryByLabelText('Volume class, Service')).toBeNull()
    fireEvent.change(screen.getByLabelText('Kind, Service'), { target: { value: 'revenue' } })
    expect((screen.getByLabelText('Volume class, Service') as HTMLSelectElement).value).toBe('')
    fireEvent.change(screen.getByLabelText('Price, Service'), { target: { value: '51' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save the lines' }))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(1))
    expect(api.putInputs.mock.calls[0][0]!.inputs.lines[0]).not.toHaveProperty('volume_class')
  })
  it('the refusal sits on the select, in the backend’s one sentence', async () => {
    mount(config(SERVICE), { refusals: [
      { code: 'business_case_refused', refusal: 'volume_factor_typed_line', field: 'lines[0].volume_class', message: 'x' },
    ] })
    const row = await screen.findByTestId('bc-row-refusals')
    const li = within(row).getByText(/^Volume class:/, { selector: 'li' })
    expect(li.textContent).toMatch(
      /^Volume class: choose Fixed or Follows volume, or set the volume factor to 100 % in every year of this line\./)
    fireEvent.click(within(row).getByRole('button', { name: 'Show details' }))
    const sel = screen.getByLabelText('Volume class, Service')
    expect(sel.getAttribute('aria-invalid')).toBe('true')
    expect(sel.getAttribute('aria-describedby')).toBe(li.id)
    expect(li.id).toBeTruthy()
  })
})
