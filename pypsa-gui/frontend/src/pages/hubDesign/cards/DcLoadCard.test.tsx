// The Data centre card (DC COH 05): every input with its source chip, the patch each edit sends, the
// plant-on read-only PUE, refusals and range checks, and the parity of its words with the server's labels.
import type React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DcLoadCard } from './DcLoadCard'
import type { DcLoadInput, DcLoadInputs } from '../../../api/campusElectrical'
import { CRITICAL_SHARE_FIX, CRITICAL_SHARE_HELP, DC_CARD_WORDS, WORKLOAD_HELP, rangeRefusal, type DcCardKey } from '../dcCardWords'

const campus = vi.hoisted(() => ({ setDcLoad: vi.fn(), getDcLoad: vi.fn(), getDcCoolingPlant: vi.fn() }))
vi.mock('../../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../../api/campusElectrical')>('../../../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../../../api/simulation', () => ({ resultsApi: results }))
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, readOnly: false }))
vi.mock('../../../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))
vi.mock('../../../layout/flowNavigation', () => ({ openCoolingPlant: vi.fn(), openCoolingPlantInExpert: vi.fn() }))

const SPEC = { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'genset' } }
const ONE = [{ cod: '2030-01-01', it_mw: 36 }]
const TWO = [{ cod: '2027-01-01', it_mw: 12 }, { cod: '2030-01-01', it_mw: 24 }]
const KEYS: DcCardKey[] = ['phases', 'utilisation', 'workload_mix', 'critical_share', 'pue_at_design',
  'ambient_annual_mean_c', 'ambient_seasonal_amplitude_k', 'ambient_diurnal_amplitude_k']
const CHIPPED = KEYS.filter(k => k !== 'workload_mix')
// The labels the server sends: dc_load_update.LABELS and the literals in dc_load_inputs.py.
const SERVER_LABELS: Record<DcCardKey, string> = {
  phases: 'IT load per phase', utilisation: 'Workload', workload_mix: 'Workload mix', critical_share: 'Critical share',
  pue_at_design: 'PUE at design', ambient_annual_mean_c: 'Ambient mean',
  ambient_seasonal_amplitude_k: 'Ambient seasonal swing', ambient_diurnal_amplitude_k: 'Ambient daily swing',
}

/** The GET .../dc-load body; `assumed` keys read 'template default', every other row 'user'. */
function dcLoad({ phases = ONE, plant = false, assumed = [] as string[], utilisation = 'ai_training', mix = null as Record<string, number> | null } = {}): DcLoadInputs {
  const source = (k: string): DcLoadInput['source'] => assumed.includes(k) ? 'template default' : 'user'
  const row = (key: string, value: unknown, extra: Partial<DcLoadInput> = {}): DcLoadInput =>
    ({ key, label: SERVER_LABELS[key as DcCardKey], value, unit: null, source: source(key), ...extra })
  return { template: 'eh_dc_hub', inputs: [
    row('phases', phases, { unit: 'MW' }),
    row('utilisation', utilisation),
    row('workload_mix', mix),
    row('critical_share', SPEC.critical_share, { unit: 'fraction', display_value: SPEC.critical_share * 100 }),
    plant
      ? row('pue_at_design', null, { source: 'cooling plant (derived)', stated_value_unused: SPEC.pue_at_design })
      : row('pue_at_design', SPEC.pue_at_design, { unit: 'ratio' }),
    row('ambient_annual_mean_c', 10, { unit: '°C' }),
    row('ambient_seasonal_amplitude_k', 8, { unit: 'K' }),
    row('ambient_diurnal_amplitude_k', 5, { unit: 'K' }),
  ] }
}
const refusal = (data: unknown) => ({ response: { status: 422, data: { detail: data } } })
function renderIt(ui_: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return { client, ...render(<QueryClientProvider client={client}>{ui_}</QueryClientProvider>) }
}
const save = () => screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement
const replace = async (el: HTMLElement, v: string) => { await userEvent.clear(el); await userEvent.type(el, v) }

beforeEach(() => {
  vi.clearAllMocks()
  ui.currentProject = 'Site A'
  ui.readOnly = false
  results.getEhTemplate.mockResolvedValue({ dc_load: { spec: SPEC } })
  campus.getDcLoad.mockResolvedValue(dcLoad())
  campus.setDcLoad.mockResolvedValue({ spec: SPEC, series_changed: true })
  campus.getDcCoolingPlant.mockResolvedValue({ plant: null })
})
afterEach(() => cleanup())

describe('Data centre card: sources', () => {
  it.each([['single-year', ONE], ['staged', TWO]])('%s default: every input reads Assumed with its source, and the key shows', async (_n, phases) => {
    campus.getDcLoad.mockResolvedValue(dcLoad({ phases, assumed: KEYS }))
    renderIt(<DcLoadCard />)
    await screen.findByTestId('dc-load-card')
    for (const k of CHIPPED) {
      const chips = screen.getAllByTestId(`dc-card-chip-${k}`)
      expect(chips).toHaveLength(k === 'phases' ? phases.length : 1)
      for (const c of chips) expect(c.textContent).toContain('Assumed')
      const srcs = screen.getAllByTestId(`dc-card-source-${k}`)
      expect(srcs).toHaveLength(chips.length)
      for (const s of srcs) expect(s.textContent).toBe('template default')
    }
    expect(screen.getByTestId('dc-card-assumed-key').textContent).toMatch(/Assumed.*Confirmed.*Stated/s)
  })
})

describe('Data centre card: critical share (E6-04)', () => {
  const withShare = (value: number | null, extra: Partial<DcLoadInput> = {}, opts = {}) => {
    const d = dcLoad(opts)
    const r = d.inputs.find(x => x.key === 'critical_share')!
    Object.assign(r, { value, display_value: value === null ? 103 / 1.3 : value * 100, source: value === null ? 'template default' : r.source }, extra)
    return d
  }
  const NOTICE = 'The critical bus carries less than the IT load: 35.1 MW against 37.1 MW.'

  it('without a stored share the field is empty, Assumed, and says what the bus carries', async () => {
    campus.getDcLoad.mockResolvedValue(withShare(null))
    renderIt(<DcLoadCard />)
    const input = await screen.findByLabelText('Critical share (%)') as HTMLInputElement
    expect(input.value).toBe('')
    expect(screen.getByTestId('dc-card-chip-critical_share').textContent).toContain('Assumed')
    expect(screen.getByTestId('dc-card-source-critical_share').textContent).toBe('template default')
    expect(screen.getByTestId('dc-card-share-help').textContent).toContain('79.2 % of the facility load')
    expect(save().disabled).toBe(true)
    await userEvent.type(input, '85')
    expect(screen.getByTestId('dc-card-chip-critical_share').textContent).toContain('Stated')
    await userEvent.click(save())
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { critical_share: 0.85 }))
  })

  it('typing the shown percentage is an entry; clearing it again changes nothing', async () => {
    campus.getDcLoad.mockResolvedValue(withShare(null, { display_value: 80 }))
    renderIt(<DcLoadCard />)
    const input = await screen.findByLabelText('Critical share (%)')
    await userEvent.type(input, '80')
    expect(save().disabled).toBe(false)
    await userEvent.clear(input)
    expect(save().disabled).toBe(true)
    expect(screen.queryByTestId('dc-card-invalid')).toBeNull()
  })

  it('a stored share below the IT load shows the notice; clearing the field sends null', async () => {
    campus.getDcLoad.mockResolvedValue(withShare(0.75, { notice: NOTICE }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-card-share-notice')).textContent).toContain(NOTICE)
    await userEvent.clear(screen.getByLabelText('Critical share (%)'))
    expect(screen.queryByTestId('dc-card-share-notice')).toBeNull()
    expect(screen.getByTestId('dc-card-share-help').textContent).toBe(CRITICAL_SHARE_HELP.cleared)
    expect(screen.getByTestId('dc-card-chip-critical_share').textContent).toContain('Assumed')
    await userEvent.click(save())
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { critical_share: null }))
  })

  it('the notice corrects the share in one click', async () => {
    campus.getDcLoad.mockResolvedValue(withShare(0.75, { notice: NOTICE }))
    renderIt(<DcLoadCard />)
    await userEvent.click(await screen.findByRole('button', { name: CRITICAL_SHARE_FIX }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { critical_share: null }))
  })

  it('read-only shows the notice without the way to correct it; no notice, no line', async () => {
    ui.readOnly = true
    campus.getDcLoad.mockResolvedValue(withShare(0.75, { notice: NOTICE }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-card-share-notice')).textContent).toBe(NOTICE)
    expect(screen.getByTestId('dc-card-share-help').textContent).toBe('')
    cleanup()
    ui.readOnly = false
    campus.getDcLoad.mockResolvedValue(withShare(0.85))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-card-share-help')).textContent).toBe(CRITICAL_SHARE_HELP.typed)
    expect(screen.queryByTestId('dc-card-share-notice')).toBeNull()
  })

  it('gives no fix where clearing the share cannot help', async () => {
    campus.getDcLoad.mockResolvedValue(withShare(0.75, { notice: NOTICE, notice_fix: false }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-card-share-notice')).textContent).toBe(NOTICE)
    expect(screen.getByTestId('dc-card-share-help').textContent).toBe('')
  })

  it('an edit that moved the bus names its size before and after; another edit does not', async () => {
    campus.setDcLoad.mockResolvedValue({ spec: SPEC, series_changed: true, critical_bus: { before_mw: 32.58, after_mw: 34.42, short_mw: 1.84 } })
    campus.getDcLoad.mockResolvedValueOnce(withShare(0.75)).mockResolvedValue(withShare(null))
    const { client } = renderIt(<DcLoadCard />)
    await replace(await screen.findByLabelText('PUE at design'), '1.4')
    await userEvent.click(save())
    expect((await screen.findByTestId('dc-card-bus-moved')).textContent).toBe('The critical bus now carries the IT load with its losses: '
      + 'peak 32.6 MW before, 34.4 MW now. Before, it was up to 1.8 MW below the IT load. Undo restores it.')
    // an undo brings the stored share back: the line goes with it
    campus.getDcLoad.mockResolvedValue(withShare(0.75))
    await client.invalidateQueries()
    await waitFor(() => expect(screen.queryByTestId('dc-card-bus-moved')).toBeNull())
    campus.getDcLoad.mockResolvedValue(withShare(null))
    await client.invalidateQueries()
    await screen.findByTestId('dc-card-bus-moved')
    campus.setDcLoad.mockResolvedValue({ spec: SPEC, series_changed: true })
    await replace(screen.getByLabelText('PUE at design'), '1.5')
    await userEvent.click(save())
    await waitFor(() => expect(screen.queryByTestId('dc-card-bus-moved')).toBeNull())
  })

  it('with the cooling plant on the share is not used', async () => {
    campus.getDcLoad.mockResolvedValue(withShare(null, {}, { plant: true }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-card-share-help')).textContent).toBe(CRITICAL_SHARE_HELP.plant)
  })
})

describe('Data centre card: edits', () => {
  it('editing PUE shows Stated, and Save sends exactly {pue_at_design}', async () => {
    campus.getDcLoad.mockResolvedValue(dcLoad({ assumed: KEYS }))
    renderIt(<DcLoadCard />)
    await replace(await screen.findByLabelText('PUE at design'), '1.4')
    expect(screen.getByTestId('dc-card-chip-pue_at_design').textContent).toContain('Stated')
    expect(screen.queryByTestId('dc-card-source-pue_at_design')).toBeNull() // an edited field shows Stated, not the stored default source
    await userEvent.click(save())
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { pue_at_design: 1.4 }))
  })

  it('workload to inference sends utilisation and the spec-keyed mix, with the one-line help; back to AI training sends null', async () => {
    renderIt(<DcLoadCard />)
    await userEvent.selectOptions(await screen.findByLabelText('Workload'), 'inference')
    expect(screen.getByTestId('dc-card-workload-help').textContent).toBe(WORKLOAD_HELP.inference)
    await userEvent.click(save())
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', {
      utilisation: 'inference', workload_mix: { trough_share: 0.4, peak_share: 0.85, peak_hour: 20 } }))
    cleanup()
    campus.setDcLoad.mockClear()
    campus.getDcLoad.mockResolvedValue(dcLoad({ utilisation: 'inference', mix: { trough_share: 0.3, peak_share: 0.9, peak_hour: 14 } }))
    renderIt(<DcLoadCard />)
    await userEvent.selectOptions(await screen.findByLabelText('Workload'), 'ai_training')
    expect(screen.getByTestId('dc-card-workload-help').textContent).toBe(WORKLOAD_HELP.ai_training)
    await userEvent.click(save())
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { utilisation: 'ai_training', workload_mix: null }))
  })

  it('an ambient edit sends the ambient_* key', async () => {
    renderIt(<DcLoadCard />)
    await replace(await screen.findByLabelText('Ambient seasonal swing'), '12')
    await userEvent.click(save())
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { ambient_seasonal_amplitude_k: 12 }))
  })
})

describe('Data centre card: the cooling plant', () => {
  it('plant on: PUE is read-only with the link, cooling reads from the plant', async () => {
    campus.getDcLoad.mockResolvedValue(dcLoad({ plant: true }))
    renderIt(<DcLoadCard />)
    await screen.findByTestId('dc-load-card')
    expect(screen.queryByTestId('dc-card-pue')).toBeNull()
    const pue = await screen.findByTestId('dc-pue-plant-value') as HTMLInputElement
    expect(pue.disabled).toBe(true)
    expect(pue.readOnly).toBe(true)
    expect(screen.getByTestId('dc-pue-set-by-plant').textContent).toContain('Set by the cooling plant in Assets & sizing')
    expect(screen.getByTestId('dc-card-cooling').textContent).toContain('from the cooling plant')
    expect(screen.getByTestId('dc-card-cooling').textContent).not.toContain('from PUE')
  })

  it('plant off: cooling reads from PUE', async () => {
    renderIt(<DcLoadCard />)
    await screen.findByTestId('dc-card-pue')
    expect(screen.getByTestId('dc-card-cooling').textContent).toContain('from PUE')
    expect(screen.queryByTestId('dc-pue-set-by-plant')).toBeNull()
  })
})

describe('Data centre card: refusals and ranges', () => {
  it('a server refusal opens with the label', async () => {
    campus.setDcLoad.mockRejectedValue(refusal({ error_kind: 'dc_load_invalid', field: 'dc_load.pue_at_design',
      message: 'dc_load.pue_at_design: 1.05 is below what the architecture’s own conversion losses need (at least 1.031).' }))
    renderIt(<DcLoadCard />)
    await replace(await screen.findByLabelText('PUE at design'), '1.05')
    await userEvent.click(save())
    const text = (await screen.findByTestId('dc-load-refusal')).textContent ?? ''
    expect(text.startsWith('PUE at design: 1.05 is below')).toBe(true)
    expect(text).not.toContain('dc_load')
  })

  it('out-of-range input disables Save and shows the range refusal; Save starts disabled with the reason', async () => {
    renderIt(<DcLoadCard />)
    const share = await screen.findByLabelText('Critical share (%)')
    expect(save().disabled).toBe(true)
    expect(screen.getByTestId('dc-card-save-note').textContent).toContain('Nothing changed yet.')
    await replace(share, '120')
    expect(save().disabled).toBe(true)
    expect(screen.getByTestId('dc-card-invalid').textContent).toBe(rangeRefusal('critical_share'))
    await replace(share, '75')
    await replace(screen.getByLabelText('Ambient mean'), '99')
    expect(save().disabled).toBe(true)
    expect(screen.getByTestId('dc-card-invalid').textContent).toBe(rangeRefusal('ambient_annual_mean_c'))
    expect(campus.setDcLoad).not.toHaveBeenCalled()
  })
})

describe('Data centre card: words match the server', () => {
  it('every card label equals the label of the same key in GET dc-load', async () => {
    renderIt(<DcLoadCard />)
    await screen.findByTestId('dc-load-card')
    const served = (await campus.getDcLoad.mock.results[0].value as DcLoadInputs).inputs
    for (const k of KEYS) {
      const label = served.find(i => i.key === k)?.label
      // The server names the phase row 'IT load per phase'; the card says 'IT load' (reported, not edited).
      if (k === 'phases') expect(label?.startsWith(DC_CARD_WORDS[k].label)).toBe(true)
      else expect(DC_CARD_WORDS[k].label, k).toBe(label)
    }
  })
})
