// Study-chain 09: step 2, "How the load moves": the states, the Guided and Expert field sets, the window
// picker, the sign note, the downloads and the Next link (UX 49 conditions 1-6).
import type React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { LoadSmoothingBlock } from './LoadSmoothingCard'
import { nk } from '../../../utils/queryKeys'
import { BUSY_REASON } from '../../../components/BusyRead'
import {
  DOWNLOAD_SCHEDULE, DOWNLOAD_SERIES, GENERATE_AGAIN_LABEL, GENERATE_LABEL, GENERATING_LABEL, GENERATING_STATUS, IDLE_NOTE,
  LOAD_TITLE, NEXT_LABEL, NOT_RUN_REASON, RAMP_LINK, RAMP_UNKNOWN_REASON, RUN_AGAIN_LABEL, RUN_REFUSAL_OTHER, RUN_REFUSALS,
  REMEDY_EXPERT, REMEDY_GUIDED, SAVE_REFUSALS, RUN_SETTINGS_TITLE, SETTINGS_LINK, SETTINGS_SAVED, SETTINGS_UNSAVED, settingRows, smoothingLabel, LOAD_FIELD_LABELS, SIGN_NOTE, STALE_REASON, UNAVAILABLE_REASON, WORKLOAD_TITLE, rowFigure, socBandText, windowLabel,
} from '../loadSmoothingWords'

const campus = vi.hoisted(() => ({
  getDcLoadSmoothing: vi.fn(), getDcLoadSmoothingWindow: vi.fn(), dcLoadSmoothingCsv: vi.fn(), runDcHires: vi.fn(),
  getDcHiresSettings: vi.fn(), saveDcHiresSettings: vi.fn(),
}))
vi.mock('../../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../../api/campusElectrical')>('../../../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, setActiveSection: vi.fn(), uiMode: 'guided' }))
vi.mock('../../../store/uiStore', () => {
  const useUIStore = (sel: (s: typeof ui) => unknown) => sel(ui)
  useUIStore.getState = () => ui
  return { useUIStore }
})
const nav = vi.hoisted(() => ({
  openSectionInExpert: vi.fn(), openSectionInGuided: vi.fn(), showGridReadinessFrom: vi.fn(),
  withReturnFrom: vi.fn((jump: () => void, _label?: string) => jump()),
}))
vi.mock('../../../layout/flowNavigation', () => nav)
const shared = vi.hoisted(() => ({ downloadBlob: vi.fn() }))
vi.mock('../../results/shared', async () => ({ ...(await vi.importActual<object>('../../results/shared')), downloadBlob: shared.downloadBlob }))
vi.mock('recharts', async () => {
  const real = await vi.importActual<typeof import('recharts')>('recharts')
  return { ...real, ResponsiveContainer: ({ children }: { children: React.ReactElement }) => <div style={{ width: 400, height: 140 }}>{children}</div> }
})

const row = (id: string, quantity: string, value: number, unit: string, source = 'simulated', note = 'n') =>
  ({ id, quantity, value, unit, source, note })
const RUN = {
  state: 'current', digest: 'abc', ramp_as_run: 2, cutoff_hz: 0.2, soc_band: [0.2, 0.8], soc_source: 'assumed (generic)',
  settings: { filter: 'lowpass', cutoff_hz: null, recovery_s: 300, efficiency_store: 0.95 }, load_settings: { seed: 5, resolution_s: 0.1 },
  requirements: [
    row('power_mw', 'Power', 12.3456, 'MW'), row('energy_mwh', 'Energy', 3.2, 'MWh'),
    row('nameplate_mwh', 'Nameplate', 4, 'MWh', 'assumed', 'usable / band'), row('c_rate', 'C-rate', 0.5, '1/h', 'simulated', 'power / nameplate'),
    row('equivalent_cycles_per_year', 'Cycles', 1234.5, '1/yr'), row('max_poc_ramp_mw_per_min', 'Ramp', 1.9, 'MW/min'),
  ],
  reconciliation: [], schedule_note: 's = 0 in every hour without a window', notes: [], source: 's',
  windows: [
    { index: 0, snapshot: '2028-07-18T15:00:00', event: 'peak hour', resolution_s: 0.1, focus_s: null },
    { index: 1, snapshot: '2028-07-18T02:00:00', event: 'job stop', resolution_s: 0.1, focus_s: null },
    { index: 2, snapshot: '2028-01-03T09:00:00', event: 'ramp', resolution_s: 0.1, focus_s: null },
    { index: 3, snapshot: '2028-02-03T09:00:00', event: 'idle', resolution_s: 0.1, focus_s: null },
  ],
}
const WINDOW = {
  index: 0, snapshot: '2028-07-18T15:00:00', event: 'peak hour', resolution_s: 0.1, points_total: 3, points: 3,
  bess_sign: 'x', units: {}, series: { time_s: [0, 0.1, 0.2], load_mw: [50, 55, 50], poc_mw: [50, 51, 50], bess_mw: [0, 4, 0], energy_mwh: [0, 0, 0], soc_pu: [0.5, 0.5, 0.5] },
}

function renderIt(expert = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><LoadSmoothingBlock expert={expert} /></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  ui.currentProject = 'Site A'
  campus.getDcLoadSmoothing.mockResolvedValue(RUN)
  campus.getDcLoadSmoothingWindow.mockResolvedValue(WINDOW)
})
afterEach(cleanup)

describe('the words', () => {
  it('names a window by its event and hour, never an id', () => {
    expect(windowLabel({ event: 'peak hour', snapshot: '2028-07-18T15:00:00' })).toBe('Peak hour · 18 Jul 15:00')
  })
  it('writes the SOC band as a range in per cent and the C-rate as C', () => {
    expect(socBandText([0.2, 0.8])).toBe('20–80 %')
    expect(rowFigure(row('c_rate', 'C-rate', 0.5, '1/h'))).toEqual({ value: '0.5', unit: 'C' })
    expect(rowFigure(row('power_mw', 'Power', 12.3456, 'MW'))).toEqual({ value: '12.35', unit: 'MW' })
  })
})

describe('the states', () => {
  it('a busy project is said in the card, with a button to read again', async () => {
    campus.getDcLoadSmoothing.mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: { error_kind: 'network_busy' } } } }))
    renderIt()
    expect(await screen.findByText(BUSY_REASON, undefined, { timeout: 5000 })).toBeTruthy()
    expect(screen.getByRole('button', { name: `Try again: ${LOAD_TITLE}` })).toBeTruthy()
    expect(screen.queryByText(UNAVAILABLE_REASON)).toBeNull()
  })
  it('not run: names the state, offers no figures', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    renderIt()
    expect(await screen.findByText(/has not been generated yet/)).toBeTruthy()
    expect(screen.getByText('Not run yet')).toBeTruthy()
    expect(screen.queryByTestId('load-smoothing-requirements')).toBeNull()
  })
  it.each([['inputs_changed', STALE_REASON], ['ramp_unknown', RAMP_UNKNOWN_REASON]])('stale (%s): the figures are withheld', async (reason, words) => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'stale', reason, message: 'm', ramp_as_run: 2 })
    renderIt()
    expect(await screen.findByText(words)).toBeTruthy()
    expect(screen.queryByTestId('load-smoothing-requirements')).toBeNull()
    expect(screen.queryByTestId('load-smoothing-charts')).toBeNull()
    expect(campus.getDcLoadSmoothingWindow).not.toHaveBeenCalled()
  })
  it.each([[409, 'Not available for this run'], [500, 'Read failed']])('a %i on the run reads "%s"', async (status, pill) => {
    campus.getDcLoadSmoothing.mockRejectedValue(Object.assign(new Error('x'), { response: { status } }))
    renderIt()
    expect(await screen.findByText(UNAVAILABLE_REASON)).toBeTruthy()
    expect(screen.getByText(pill)).toBeTruthy()
  })
  it('an error says the run cannot be read', async () => {
    campus.getDcLoadSmoothing.mockRejectedValue(new Error('x'))
    renderIt()
    expect(await screen.findByText(UNAVAILABLE_REASON)).toBeTruthy()
  })
})

describe('a current run', () => {
  it('Guided: two panels and the sign note, the BESS rows, three chips, no settings or downloads', async () => {
    renderIt()
    expect(await screen.findByTestId('load-smoothing-charts')).toBeTruthy()
    expect(screen.getByTestId('load-smoothing-load')).toBeTruthy()
    expect(screen.getByTestId('load-smoothing-bess')).toBeTruthy()
    expect(screen.getByTestId('load-smoothing-sign').textContent).toBe(SIGN_NOTE)
    expect(screen.getByTestId('load-smoothing-row-soc_band').textContent).toContain('20–80 %')
    expect(screen.getByTestId('load-smoothing-row-c_rate').textContent).toContain('0.5 C')
    expect(screen.getByTestId('load-smoothing-row-power_mw').textContent).toContain('12.35 MW')
    expect(screen.getByTestId('load-smoothing-row-equivalent_cycles_per_year').textContent).toContain('1,235 cycles/yr')
    expect(screen.getByTestId('load-smoothing-row-c_rate').textContent).toContain('battery power divided by its nameplate energy')
    expect(screen.getByTestId('load-smoothing-idle').textContent).toBe(IDLE_NOTE)
    expect(screen.queryByTestId('load-smoothing-row-nameplate_mwh')).toBeNull()
    expect(within(screen.getByTestId('load-smoothing-windows')).getAllByRole('button')).toHaveLength(3)
    expect(screen.queryByTestId('load-smoothing-settings')).toBeNull()
    expect(screen.queryByText(DOWNLOAD_SCHEDULE)).toBeNull()
    expect(campus.getDcLoadSmoothingWindow).toHaveBeenCalledWith('Site A', 0)
  })
  it('Expert: every row, every window, the settings of 06 and 07, and both downloads', async () => {
    renderIt(true)
    expect(await screen.findByTestId('load-smoothing-settings')).toBeTruthy()
    expect(screen.getByTestId('load-smoothing-row-nameplate_mwh')).toBeTruthy()
    expect(within(screen.getByTestId('load-smoothing-windows')).getAllByRole('button')).toHaveLength(4)
    const settings = screen.getByTestId('load-smoothing-settings').textContent ?? ''
    for (const w of ['Filter', 'Low-pass', 'Seed', 'Resolution (s)', 'Charging efficiency', 'Connection ramp limit (MW/min)', 'from the unit']) expect(settings).toContain(w)
    expect(screen.getByText(DOWNLOAD_SCHEDULE)).toBeTruthy()
    expect(screen.getByText(DOWNLOAD_SERIES)).toBeTruthy()
  })
  it('picking a window reads that window', async () => {
    renderIt(true)
    await screen.findByTestId('load-smoothing-charts')
    await userEvent.click(screen.getByRole('button', { name: 'Job stop · 18 Jul 02:00' }))
    await waitFor(() => expect(campus.getDcLoadSmoothingWindow).toHaveBeenCalledWith('Site A', 1))
  })
  it('the downloads save the schedule and the series by their content names', async () => {
    campus.dcLoadSmoothingCsv.mockResolvedValue(new Blob(['a']))
    renderIt(true)
    await userEvent.click(await screen.findByText(DOWNLOAD_SCHEDULE))
    await waitFor(() => expect(shared.downloadBlob).toHaveBeenCalledWith('bess-schedule.csv', expect.any(Blob)))
    await userEvent.click(screen.getByText(DOWNLOAD_SERIES))
    await waitFor(() => expect(shared.downloadBlob).toHaveBeenCalledWith('load-series.csv', expect.any(Blob)))
  })
  it('"Next: Time base ›" opens step 3: the Guided card, or Expert', async () => {
    renderIt()
    await userEvent.click(await screen.findByText(NEXT_LABEL))
    expect(ui.setActiveSection).toHaveBeenCalledWith('profiles')
    cleanup()
    renderIt(true)
    await userEvent.click(await screen.findByText(NEXT_LABEL))
    expect(nav.openSectionInExpert).toHaveBeenCalledWith('profiles')
  })
  it('shows no Next link before a run', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    renderIt()
    await screen.findByText(/has not been generated yet/)
    expect(screen.queryByText(NEXT_LABEL)).toBeNull()
  })
})

const refuse = (kind: string, message = 'engine words: no hour to window') =>
  Object.assign(new Error('x'), { response: { status: 422, data: { detail: { error_kind: kind, message } } } })

describe('Generate (06b PR2a)', () => {
  beforeEach(() => {
    campus.runDcHires.mockReset()
    campus.getDcHiresSettings.mockResolvedValue({ workload: null })
    ui.uiMode = 'guided'
  })
  it('not run: the action sentence and the primary button; the answer\'s view replaces the state', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.runDcHires.mockResolvedValue({ digest: 'd', view: RUN })
    renderIt()
    expect(await screen.findByText(NOT_RUN_REASON)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: GENERATE_LABEL }))
    expect(await screen.findByTestId('load-smoothing-requirements')).toBeTruthy()
    expect(campus.runDcHires).toHaveBeenCalledWith('Site A')
    expect(campus.getDcLoadSmoothing).toHaveBeenCalledTimes(1)
  })
  it('a null view reads the state again', async () => {
    campus.getDcLoadSmoothing.mockResolvedValueOnce({ state: 'none', message: 'm' }).mockResolvedValue(RUN)
    campus.runDcHires.mockResolvedValue({ digest: 'd', view: null })
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    expect(await screen.findByTestId('load-smoothing-requirements')).toBeTruthy()
    expect(campus.getDcLoadSmoothing).toHaveBeenCalledTimes(2)
  })
  it('while it runs the button says so, is busy and inert; the status sits outside the button', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.runDcHires.mockReturnValue(new Promise(() => {}))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    const button = await screen.findByRole('button', { name: GENERATING_LABEL })
    expect(button.getAttribute('aria-busy')).toBe('true')
    expect((button as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe(GENERATING_STATUS)
    expect(button.getAttribute('role')).toBeNull()
  })
  it('out of date: the rule-ag line and "Run again"', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'stale', reason: 'inputs_changed', message: 'm', ramp_as_run: 2 })
    renderIt()
    expect(await screen.findByText(STALE_REASON)).toBeTruthy()
    expect(screen.getByRole('button', { name: RUN_AGAIN_LABEL })).toBeTruthy()
  })
  it.each(['guided', 'expert'])('ramp unknown (%s): no Generate, the link scrolls to the scorecard\'s ramp row, Back to this card', async mode => {
    ui.uiMode = mode
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'stale', reason: 'ramp_unknown', message: 'm', ramp_as_run: 2 })
    renderIt(mode === 'expert')
    fireEvent.click(await screen.findByRole('button', { name: RAMP_LINK }))
    expect(screen.queryByTestId('load-smoothing-generate')).toBeNull()
    // DC 40c UX 2: request-then-scroll (requestGridReadiness), never a bare panel switch.
    expect(nav.showGridReadinessFrom).toHaveBeenLastCalledWith(LOAD_TITLE)
    expect(nav.openSectionInGuided).not.toHaveBeenCalled()
  })
  it('ramp unreadable: the stale state says why in the server\'s words', async () => {
    const why = 'The ramp limit could not be read: the template row is in MW, not MW/min.'
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'stale', reason: 'ramp_unknown', message: 'm', ramp_as_run: 2, ramp_problem: why })
    renderIt()
    expect(await screen.findByText(why)).toBeTruthy()
    expect(screen.queryByText(RAMP_UNKNOWN_REASON)).toBeNull()
  })
  it('a ramp_limit_unreadable refusal shows its message and the link to the ramp row', async () => {
    const why = 'The ramp limit could not be read: the template row is in MW, not MW/min.'
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.runDcHires.mockRejectedValue(refuse('ramp_limit_unreadable', why))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    const status = screen.getByTestId('load-smoothing-generate-status')
    await waitFor(() => expect(status.textContent).toContain(why))
    fireEvent.click(within(status).getByRole('button', { name: RAMP_LINK }))
    expect(nav.showGridReadinessFrom).toHaveBeenLastCalledWith(LOAD_TITLE)
  })
  it('a refusal is its fixed sentence, never the engine\'s text, and clears on the next Generate', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.runDcHires.mockRejectedValueOnce(refuse('load_profile_unbuildable')).mockReturnValue(new Promise(() => {}))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    const status = screen.getByTestId('load-smoothing-generate-status')
    await waitFor(() => expect(status.textContent).toContain(RUN_REFUSALS.load_profile_unbuildable))
    expect(screen.queryByText(/engine words/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: GENERATE_LABEL }))
    await waitFor(() => expect(status.textContent).toBe(GENERATING_STATUS))
  })
  it.each(['study_running', 'load_profile_run_in_progress'])('%s keeps the button disabled while it says wait', async kind => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.runDcHires.mockRejectedValue(refuse(kind))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    await waitFor(() => expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe(RUN_REFUSALS[kind]))
    expect((screen.getByRole('button', { name: GENERATE_LABEL }) as HTMLButtonElement).disabled).toBe(true)
  })
  it('a wait clears after a while: the button comes back and the state is read again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
      campus.runDcHires.mockRejectedValue(refuse('study_running'))
      renderIt()
      fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
      await waitFor(() => expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe(RUN_REFUSALS.study_running))
      const reads = campus.getDcLoadSmoothing.mock.calls.length
      await vi.advanceTimersByTimeAsync(5100)
      await waitFor(() => expect((screen.getByRole('button', { name: GENERATE_LABEL }) as HTMLButtonElement).disabled).toBe(false))
      expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe('')
      expect(campus.getDcLoadSmoothing.mock.calls.length).toBeGreaterThan(reads)
    } finally {
      vi.useRealTimers()
    }
  })
  it('a run started on one project lands in that project, and a switch clears its refusal', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    let finish: (v: unknown) => void = () => {}
    campus.runDcHires.mockReturnValue(new Promise(r => { finish = r }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const tree = () => <QueryClientProvider client={client}><LoadSmoothingBlock /></QueryClientProvider>
    const view = render(tree())
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    ui.currentProject = 'Site B'
    view.rerender(tree())
    finish({ digest: 'd', view: RUN })
    await waitFor(() => expect(client.getQueryData(nk('Site A', 'results', 'dc_load_smoothing'))).toEqual(RUN))
    expect(client.getQueryData(nk('Site B', 'results', 'dc_load_smoothing'))).not.toEqual(RUN)
    expect(campus.runDcHires).toHaveBeenCalledWith('Site A')
    ui.currentProject = 'Site A'
  })
  it('an unknown refusal gets the general sentence', async () => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.runDcHires.mockRejectedValue(new Error('network'))
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    await waitFor(() => expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe(RUN_REFUSAL_OTHER))
  })
  it('current: Guided has no button, Expert a quiet "Generate again"', async () => {
    renderIt()
    expect(await screen.findByTestId('load-smoothing-requirements')).toBeTruthy()
    expect(screen.queryByTestId('load-smoothing-generate')).toBeNull()
    cleanup()
    renderIt(true)
    expect(await screen.findByRole('button', { name: GENERATE_AGAIN_LABEL })).toBeTruthy()
  })
  it('Expert shows the workload mix read only, in the form\'s words; Guided and a null workload hide it', async () => {
    campus.getDcHiresSettings.mockResolvedValue({
      workload: { utilisation: 'inference', workload_mix: { trough_share: 0.4, peak_share: 0.85, peak_hour: 20 } },
    })
    renderIt(true)
    const box = await screen.findByTestId('load-smoothing-workload')
    expect(within(box).getByText(WORKLOAD_TITLE)).toBeTruthy()
    expect(within(box).getByText('Inference')).toBeTruthy()
    expect(within(box).getByText('Lowest load')).toBeTruthy()
    expect(within(box).getByText('40 %')).toBeTruthy()
    expect(within(box).getByText('20:00')).toBeTruthy()
    expect(within(box).queryByText(/trough_share/)).toBeNull()
    expect(box.querySelector('input')).toBeNull()
    cleanup()
    renderIt()
    await screen.findByTestId('load-smoothing-requirements')
    expect(screen.queryByTestId('load-smoothing-workload')).toBeNull()
    cleanup()
    campus.getDcHiresSettings.mockResolvedValue({ workload: null })
    renderIt(true)
    await screen.findByTestId('load-smoothing-requirements')
    expect(screen.queryByTestId('load-smoothing-workload')).toBeNull()
  })

  // ── 06b PR2b: the load profile settings form (Expert) ──
  const SETTINGS = {
    revision: 'none', assumed: true, stored_invalid: false, stored: null, workload: null,
    load: { seed: 1, resolution_s: 0.1, n_windows: 3 }, smoothing: { filter: 'lowpass', cutoff_hz: null, recovery_s: 300 },
    defaults: { load: { resolution_s: 0.1, n_windows: 3 }, smoothing: { filter: 'lowpass', cutoff_hz: null, recovery_s: 300 } },
    bounds: {
      load: { seed: { minimum: 0, nullable: false }, resolution_s: { minimum: 0.02, maximum: 1, nullable: false }, n_windows: { minimum: 1, maximum: 24, nullable: false } },
      smoothing: { filter: { enum: ['lowpass', 'band'], nullable: false }, cutoff_hz: { exclusiveMinimum: 0, maximum: 25, nullable: true }, recovery_s: { exclusiveMinimum: 0, maximum: 3600, nullable: false } },
    },
  }
  const saved = { ...SETTINGS, revision: 'r2', assumed: false }
  const httpErr = (status: number, detail: object) => Object.assign(new Error('x'), { response: { status, data: { detail } } })

  it('Guided has no settings form; Expert shows it with "Seed 1 (assumed)" while assumed, even with no run', async () => {
    campus.getDcHiresSettings.mockResolvedValue(SETTINGS)
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    renderIt()
    await screen.findByRole('button', { name: GENERATE_LABEL })
    expect(screen.queryByTestId('load-settings')).toBeNull()
    cleanup()
    renderIt(true)
    const form = await screen.findByTestId('load-settings')
    expect(within(form).getByTestId('load-settings-seed-assumed').textContent).toContain('Assumed')
    expect((screen.getByTestId('load-settings-load-seed') as HTMLInputElement).value).toBe('1')
    expect((screen.getByTestId('load-settings-smoothing-cutoff_hz') as HTMLInputElement).value).toBe('')
  })
  it('a save names the revision it read, sends numbers and nulls, and reads the run again', async () => {
    campus.getDcHiresSettings.mockResolvedValue(SETTINGS)
    campus.saveDcHiresSettings.mockResolvedValue(saved)
    renderIt(true)
    const resolution = await screen.findByTestId('load-settings-load-resolution_s')
    fireEvent.change(resolution, { target: { value: '0.2' } })
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(campus.saveDcHiresSettings).toHaveBeenCalledWith('Site A', {
      base: 'none',
      load: { seed: 1, resolution_s: 0.2, n_windows: 3 },
      smoothing: { filter: 'lowpass', cutoff_hz: null, recovery_s: 300 },
    }))
    await waitFor(() => expect(screen.getByTestId('load-settings-status').textContent).toBe(SETTINGS_SAVED))
    await waitFor(() => expect(campus.getDcLoadSmoothing.mock.calls.length).toBeGreaterThan(1))
    expect(screen.queryByTestId('load-settings-seed-assumed')).toBeNull()
  })
  // ── DC 08 PR 2: shaft oscillation ──
  const TROW = (o: object) => ({ machine: 'G1', mode_hz: 9.5, f_lo_hz: 8.5, f_hi_hz: 10.5, limit_mw: 0.25, before_mw: 1.5, after_mw: 0.1,
    state: 'pass_shaped', reason: '', assumed: [], ...o })
  const withRows = (rows: object[]) => campus.getDcLoadSmoothing.mockResolvedValue({ ...RUN, bands: [{}], torsional: rows })

  it('torsional: no bands shows neither the line nor the table', async () => {
    renderIt()
    await screen.findByTestId('load-smoothing-requirements')
    expect(screen.queryByTestId('load-smoothing-torsional-line')).toBeNull()
    cleanup()
    renderIt(true)
    await screen.findByTestId('load-smoothing-requirements')
    expect(screen.queryByTestId('load-smoothing-torsional')).toBeNull()
  })
  it.each([
    [[TROW({})], 'Shaped to avoid shaft oscillation in every checked band.'],
    [[TROW({ state: 'pass', before_mw: 0.1 })], 'Every shaft-oscillation band is within its limit without shaping.'],
    [[TROW({}), TROW({ state: 'fail' })], 'A shaft-oscillation limit is still exceeded after shaping. Add battery power or smooth the load profile further, then run again.'],
    [[TROW({}), TROW({ state: 'emt' })], 'Not every shaft-oscillation band could be checked. A detailed (EMT) study or a finer load profile is needed for the rest.'],
    [[TROW({ assumed: ['eps'] })], 'Shaped to avoid shaft oscillation in every checked band. Some limits rest on assumed values.'],
  ])('Guided: one line from the rows (%#), never green over a failed or unchecked band', async (rows, line) => {
    withRows(rows)
    renderIt()
    expect((await screen.findByTestId('load-smoothing-torsional-line')).textContent).toBe(line)
    expect(screen.queryByTestId('load-smoothing-torsional')).toBeNull()
  })
  it('Expert: the band table lists machine, band, limit, before, after, state, reason and assumed inputs', async () => {
    withRows([TROW({ assumed: ['eps', 'clearance'] }),
      TROW({ machine: null, mode_hz: null, limit_mw: null, before_mw: null, after_mw: null, state: 'not_evaluated', reason: 'no limit' })])
    renderIt(true)
    const t = await screen.findByTestId('load-smoothing-torsional')
    const a = within(screen.getByTestId('load-smoothing-torsional-row-0')).getAllByRole('cell').map(c => c.textContent?.trim())
    expect(a.slice(0, 6)).toEqual(['G1', '9.5 (8.5 to 10.5)', '0.250', '1.50', '0.100', 'Within limit after shaping'])
    expect(a[7]).toContain('oscillation tolerance, frequency clearance')
    const b = within(screen.getByTestId('load-smoothing-torsional-row-1')).getAllByRole('cell').map(c => c.textContent?.trim())
    expect(b).toEqual(['—', '8.5 to 10.5', '—', '—', '—', 'Not checked', 'no limit', ''])
    expect(t.textContent).toContain('Shaft oscillation')
    expect(screen.queryByTestId('load-smoothing-torsional-line')).toBeNull()
  })
  it('the shaping toggle shows only with bands; a save sends its value, true or false', async () => {
    const S = { ...SETTINGS, torsional_bands: true,
      smoothing: { ...SETTINGS.smoothing, torsional_shaping: true }, defaults: { ...SETTINGS.defaults, smoothing: { ...SETTINGS.defaults.smoothing, torsional_shaping: true } },
      bounds: { ...SETTINGS.bounds, smoothing: { ...SETTINGS.bounds.smoothing, torsional_shaping: { boolean: true, nullable: false } } } }
    campus.getDcHiresSettings.mockResolvedValue({ ...S, torsional_bands: false })
    renderIt(true)
    await screen.findByTestId('load-settings')
    expect(screen.queryByTestId('load-settings-smoothing-torsional_shaping')).toBeNull()
    cleanup()
    campus.getDcHiresSettings.mockResolvedValue(S)
    campus.saveDcHiresSettings.mockResolvedValue({ ...S, revision: 'r2' })
    renderIt(true)
    const box = (await screen.findByTestId('load-settings-smoothing-torsional_shaping')) as HTMLInputElement
    expect(box.checked).toBe(true)
    fireEvent.click(box)
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(campus.saveDcHiresSettings.mock.calls[0][1].smoothing.torsional_shaping).toBe(false))
  })
  it('an out-of-bounds value marks the field and blocks Save; Reset fills the defaults without saving', async () => {
    campus.getDcHiresSettings.mockResolvedValue({ ...SETTINGS, assumed: false, revision: 'r1' })
    renderIt(true)
    const n = await screen.findByTestId('load-settings-load-n_windows')
    fireEvent.change(n, { target: { value: '30' } })
    expect(n.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByTestId('load-settings-load-n_windows-reason').textContent).toBe('Enter a whole number between 1 and 24.')
    expect(screen.getByTestId('load-settings-status').textContent).toBe(SETTINGS_UNSAVED)
    expect((screen.getByTestId('load-settings-save') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByTestId('load-settings-reset'))
    expect((n as HTMLInputElement).value).toBe('3')
    expect(campus.saveDcHiresSettings).not.toHaveBeenCalled()
  })
  it.each([
    ['dc_hires_settings_changed', 409], ['dc_hires_settings_busy', 409], ['dc_load_spec_missing', 409], ['study_running', 409],
  ])('save refusal %s reads its fixed sentence, never the server text', async (kind, status) => {
    campus.getDcHiresSettings.mockResolvedValue({ ...SETTINGS, assumed: false, revision: 'r1' })
    campus.saveDcHiresSettings.mockRejectedValue(httpErr(status, { error_kind: kind, message: 'server words' }))
    renderIt(true)
    fireEvent.change(await screen.findByTestId('load-settings-load-n_windows'), { target: { value: '4' } })
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(screen.getByTestId('load-settings-status').textContent).toContain(SAVE_REFUSALS[kind]))
    expect(screen.queryByText(/server words/)).toBeNull()
    const reload = screen.queryByTestId('load-settings-reload')
    expect(!!reload).toBe(kind === 'dc_hires_settings_changed')
    if (reload) expect(reload.parentElement).toBe(screen.getByTestId('load-settings-status'))
  })
  it('a 422 names the field and marks it', async () => {
    campus.getDcHiresSettings.mockResolvedValue({ ...SETTINGS, assumed: false, revision: 'r1' })
    campus.saveDcHiresSettings.mockRejectedValue(httpErr(422, { error_kind: 'dc_hires_settings_invalid', message: 'm', field: 'load.resolution_s' }))
    renderIt(true)
    const r = await screen.findByTestId('load-settings-load-resolution_s')
    fireEvent.change(r, { target: { value: '0.3' } })
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(screen.getByTestId('load-settings-status').textContent).toBe('Resolution (s) is not valid. Change it and save again.'))
    expect(r.getAttribute('aria-invalid')).toBe('true')
  })
  it('a stored block that no longer validates shows as stored, never as the defaults, and can be saved', async () => {
    campus.getDcHiresSettings.mockResolvedValue({
      ...SETTINGS, assumed: false, stored_invalid: true, revision: 'bad', load: null, smoothing: null,
      stored: { load: { seed: 3, resolution_s: 7, n_windows: 3 }, smoothing: { filter: 'lowpass', cutoff_hz: null, recovery_s: 300 } },
    })
    campus.saveDcHiresSettings.mockResolvedValue(saved)
    renderIt(true)
    const r = await screen.findByTestId('load-settings-load-resolution_s') as HTMLInputElement
    expect(r.value).toBe('7')
    expect(r.getAttribute('aria-invalid')).toBe('true')
    expect((screen.getByTestId('load-settings-load-seed') as HTMLInputElement).value).toBe('3')
    expect(screen.getByTestId('load-settings-invalid-note')).toBeTruthy()
    fireEvent.change(r, { target: { value: '0.1' } })
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(campus.saveDcHiresSettings).toHaveBeenCalledWith('Site A', expect.objectContaining({ base: 'bad' })))
  })
  it.each(['dc_hires_settings_stored_invalid', 'load_profile_unbuildable'])('%s: Expert says "below", Guided says Expert and links to it', async kind => {
    campus.getDcLoadSmoothing.mockResolvedValue({ state: 'none', message: 'm' })
    campus.getDcHiresSettings.mockResolvedValue(SETTINGS)
    campus.runDcHires.mockRejectedValue(refuse(kind))
    renderIt(true)
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    await waitFor(() => expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe(RUN_REFUSALS[kind] + REMEDY_EXPERT))
    expect(screen.queryByTestId('load-smoothing-settings-link')).toBeNull()
    cleanup()
    renderIt()
    fireEvent.click(await screen.findByRole('button', { name: GENERATE_LABEL }))
    const link = await screen.findByTestId('load-smoothing-settings-link')
    expect(screen.getByTestId('load-smoothing-generate-status').textContent).toBe(RUN_REFUSALS[kind] + REMEDY_GUIDED + ' ' + SETTINGS_LINK)
    fireEvent.click(link)
    expect(nav.withReturnFrom).toHaveBeenCalledWith(expect.any(Function), LOAD_TITLE)
    expect(nav.openSectionInExpert).toHaveBeenCalledWith('loads')
  })
  it('the form and the read-only table share their words, and the table says it is the last run\'s', async () => {
    campus.getDcHiresSettings.mockResolvedValue(SETTINGS)
    renderIt(true)
    const table = await screen.findByTestId('load-smoothing-settings')
    expect(within(table).getByText(RUN_SETTINGS_TITLE)).toBeTruthy()
    await screen.findByTestId('load-settings')
    const rows = settingRows(RUN as never)
    for (const r of rows.filter(r => r.key !== 'ramp')) {
      const key = r.key.replace(/^hires_/, '')
      expect(r.label).toBe(r.key.startsWith('hires_') ? (LOAD_FIELD_LABELS[key] ?? r.label) : smoothingLabel(key))
      const field = screen.queryByTestId(`load-settings-${r.key.startsWith('hires_') ? 'load' : 'smoothing'}-${key}`)
      if (field) expect(within(screen.getByTestId('load-settings')).getByLabelText(r.label)).toBe(field)
    }
    expect(within(screen.getByTestId('load-settings')).getByLabelText('SOC recovery time (s)')).toBeTruthy()
  })
  it('a stored block that omits keys shows their defaults as "Not stored", keeps the stored values, and saves', async () => {
    campus.getDcHiresSettings.mockResolvedValue({
      ...SETTINGS, assumed: false, stored_invalid: true, revision: 'bad', load: null, smoothing: null,
      stored: { load: null, smoothing: {} },
    })
    campus.saveDcHiresSettings.mockResolvedValue(saved)
    renderIt(true)
    const sel = await screen.findByTestId('load-settings-smoothing-filter') as HTMLSelectElement
    expect(sel.value).toBe('lowpass')
    expect(screen.getByTestId('load-settings-smoothing-filter-omitted').textContent).toBe('Not stored: default')
    expect((screen.getByTestId('load-settings-load-resolution_s') as HTMLInputElement).value).toBe('0.1')
    const seed = screen.getByTestId('load-settings-load-seed') as HTMLInputElement
    expect(seed.value).toBe('')
    expect((screen.getByTestId('load-settings-save') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('load-settings-load-seed-reason').textContent).toBe('Enter a whole number, at least 0.')
    fireEvent.change(seed, { target: { value: '4' } })
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(campus.saveDcHiresSettings).toHaveBeenCalledWith('Site A', expect.objectContaining({
      base: 'bad', load: expect.objectContaining({ seed: 4, resolution_s: 0.1 }),
    })))
  })
  it('a stored filter that is not an option is shown, not read as Low-pass', async () => {
    campus.getDcHiresSettings.mockResolvedValue({
      ...SETTINGS, assumed: false, stored_invalid: true, revision: 'bad', load: null, smoothing: null,
      stored: { load: { seed: 3 }, smoothing: { filter: 'sinc' } },
    })
    renderIt(true)
    const sel = await screen.findByTestId('load-settings-smoothing-filter') as HTMLSelectElement
    expect(sel.value).toBe('sinc')
    expect(sel.getAttribute('aria-invalid')).toBe('true')
  })
  it('the form starts again for another project at the same revision, so one project\'s edits are never saved to another', async () => {
    campus.getDcHiresSettings.mockResolvedValue(SETTINGS)
    campus.saveDcHiresSettings.mockResolvedValue(saved)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const tree = () => <QueryClientProvider client={client}><LoadSmoothingBlock expert /></QueryClientProvider>
    const view = render(tree())
    fireEvent.change(await screen.findByTestId('load-settings-load-n_windows'), { target: { value: '7' } })
    ui.currentProject = 'Site B'
    view.rerender(tree())
    await waitFor(() => expect((screen.getByTestId('load-settings-load-n_windows') as HTMLInputElement).value).toBe('3'))
    fireEvent.click(screen.getByTestId('load-settings-save'))
    await waitFor(() => expect(campus.saveDcHiresSettings).toHaveBeenCalledWith('Site B', expect.objectContaining({
      load: expect.objectContaining({ n_windows: 3 }),
    })))
  })
  it('range hints are words', async () => {
    campus.getDcHiresSettings.mockResolvedValue(SETTINGS)
    renderIt(true)
    const form = await screen.findByTestId('load-settings')
    for (const w of ['0 or more', '0.02 to 1', '1 to 24', 'above 0, up to 3600']) expect(within(form).getAllByText(w).length).toBeGreaterThan(0)
    expect(form.textContent).not.toMatch(/>0|<1/)
  })
})
