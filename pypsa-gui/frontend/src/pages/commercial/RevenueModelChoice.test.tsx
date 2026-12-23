import type { ReactElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RevenueModelChoice } from './RevenueModelChoice'
import { BusinessCaseTile } from '../hubDesign/cards/BusinessCaseTile'
import { useUIStore } from '../../store/uiStore'

const api = vi.hoisted(() => ({
  getInputs: vi.fn(), getOptions: vi.fn(), getPreset: vi.fn(), putInputs: vi.fn(), getStudy: vi.fn(),
}))
vi.mock('../../api/businessCase', async orig => ({ ...(await orig<object>()), businessCaseApi: api }))

const line = (name: string) => ({ name, kind: 'revenue', category: 'x', unit: 'EUR/h', quantity_source: 'typed',
  escalation: 'none', price: null, assumed: { price: { key: 'k', value: 1, unit: 'EUR', source: 's', source_year: 2025,
  pack: 'p', status: 'assumed' } } })
const preset = { template_id: 'eh_datacenter', variants: {},
  business_case: { inputs: { preset: 'eh_datacenter.gpu_cloud@1', lines: [line('GPU hours')] } } }
const wrap = (ui: ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

beforeEach(() => {
  api.getOptions.mockResolvedValue({ variants: { gpu_cloud: 'GPU cloud', colocation: 'Colocation' } })
  api.getInputs.mockResolvedValue({ status: 'not_set', business_case: null, digest: 'd0' })
  api.getPreset.mockResolvedValue(preset)
  api.putInputs.mockResolvedValue({ status: 'ok', business_case: preset.business_case, digest: 'd1' })
  api.getStudy.mockResolvedValue(null)
})
afterEach(() => { cleanup(); vi.clearAllMocks(); useUIStore.setState({ uiMode: 'guided' }) })

describe('RevenueModelChoice', () => {
  it('offers GPU cloud, colocation and none, none chosen at first', async () => {
    wrap(<RevenueModelChoice />)
    const none = await screen.findByTestId('revenue-model-none') as HTMLInputElement
    expect(none.checked).toBe(true)
    expect(screen.getByTestId('revenue-model-gpu_cloud')).toBeTruthy()
    expect(screen.getByTestId('revenue-model-colocation')).toBeTruthy()
  })

  it('a preset choice stores the preset lines through the inputs route', async () => {
    wrap(<RevenueModelChoice />)
    fireEvent.click(await screen.findByTestId('revenue-model-gpu_cloud'))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalled())
    expect(api.getPreset).toHaveBeenCalledWith('gpu_cloud')
    const [cfg, digest] = api.putInputs.mock.calls[0]
    expect(cfg.inputs.lines.map((l: { name: string }) => l.name)).toEqual(['GPU hours'])
    expect(cfg.inputs.lines[0].assumed.price.status).toBe('assumed')
    expect(digest).toBe('d0')
  })

  it('never shows raw exception text', async () => {
    api.getPreset.mockRejectedValue(new Error('Request failed with status code 500'))
    wrap(<RevenueModelChoice />)
    fireEvent.click(await screen.findByTestId('revenue-model-colocation'))
    const t = (await screen.findByTestId('revenue-model-message')).textContent ?? ''
    expect(t).toContain('could not be saved')
    expect(t).not.toContain('500')
  })

  it('names the missing finance inputs when the preset is refused', async () => {
    const { BusinessCaseRejected } = await import('../../api/businessCase')
    api.getPreset.mockRejectedValue(new BusinessCaseRejected({ code: 'finance_inputs_missing' }))
    wrap(<RevenueModelChoice />)
    fireEvent.click(await screen.findByTestId('revenue-model-colocation'))
    expect((await screen.findByTestId('revenue-model-message')).textContent).toContain('finance inputs are not set')
    expect(screen.getByTestId('revenue-model-finance')).toBeTruthy()
    expect(api.putInputs).not.toHaveBeenCalled()
  })

  it('none clears the stored lines', async () => {
    api.getInputs.mockResolvedValue({ status: 'ok', business_case: preset.business_case, digest: 'd1' })
    wrap(<RevenueModelChoice />)
    expect((await screen.findByTestId('revenue-model-gpu_cloud') as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByTestId('revenue-model-none'))
    expect(screen.getByTestId('revenue-model-confirm').textContent).toContain('1 business-case line,')
    expect(api.putInputs).not.toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('revenue-model-confirm-yes'))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledWith(null, 'd1'))
  })
})

describe('RevenueModelChoice loading and reading', () => {
  it('shows no choice until the stored lines are in', async () => {
    api.getInputs.mockReturnValue(new Promise(() => {}))
    wrap(<RevenueModelChoice />)
    const region = await screen.findByTestId('revenue-model-loading')
    expect(region.getAttribute('role')).toBe('status')
    expect(region.getAttribute('aria-busy')).toBe('true')
    expect(screen.queryByTestId('revenue-model-none')).toBeNull()
  })

  it('a failed read says so and offers Try again', async () => {
    api.getInputs.mockRejectedValueOnce(new Error('boom'))
    wrap(<RevenueModelChoice />)
    const err = await screen.findByTestId('revenue-model-read-error')
    expect(err.textContent).toContain('could not be read')
    expect(err.querySelector('[role=alert]')?.querySelector('button')).toBeNull()
    fireEvent.click(screen.getByTestId('revenue-model-reload'))
    expect(await screen.findByTestId('revenue-model-none')).toBeTruthy()
  })

  it('a preset over stored stated lines keeps them in the PUT body', async () => {
    const stated = { ...line('GPU hours'), price: 4.2, assumed: undefined }
    api.getInputs.mockResolvedValue({ status: 'ok', digest: 'd9',
      business_case: { inputs: { preset: null, lines: [stated] } } })
    wrap(<RevenueModelChoice />)
    fireEvent.click(await screen.findByTestId('revenue-model-gpu_cloud'))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalled())
    expect(api.putInputs.mock.calls[0][0].inputs.lines[0].price).toBe(4.2)
  })

  it('an empty preset says it could not be read', async () => {
    api.getPreset.mockResolvedValue({ ...preset, business_case: null })
    wrap(<RevenueModelChoice />)
    fireEvent.click(await screen.findByTestId('revenue-model-gpu_cloud'))
    expect((await screen.findByTestId('revenue-model-message')).textContent).toContain('could not be read')
  })
})

describe('RevenueModelChoice refusals', () => {
  it('a stale edit says so in plain words and offers Try again', async () => {
    const { StaleEditError } = await import('../../api/businessCase')
    api.putInputs.mockRejectedValueOnce(new StaleEditError('x'))
    wrap(<RevenueModelChoice />)
    fireEvent.click(await screen.findByTestId('revenue-model-gpu_cloud'))
    expect((await screen.findByTestId('revenue-model-message')).textContent).toContain('nothing was saved')
    const reads = api.getInputs.mock.calls.length
    fireEvent.click(screen.getByTestId('revenue-model-retry'))
    await waitFor(() => expect(api.putInputs).toHaveBeenCalledTimes(2))
    expect(reads).toBeGreaterThan(1)
  })

  it('shows Custom, never a silent none, for lines that came from no preset', async () => {
    api.getInputs.mockResolvedValue({ status: 'ok', digest: 'd2',
      business_case: { inputs: { preset: null, lines: [line('Own fee')] } } })
    wrap(<RevenueModelChoice />)
    expect(await screen.findByTestId('revenue-model-custom')).toBeTruthy()
    expect((screen.getByTestId('revenue-model-own') as HTMLInputElement).checked).toBe(true)
    expect((screen.getByTestId('revenue-model-none') as HTMLInputElement).checked).toBe(false)
  })
})

describe('BusinessCaseTile', () => {
  const stored = { status: 'ok', business_case: preset.business_case, digest: 'd1' }
  it('shows no tile for none', async () => {
    wrap(<BusinessCaseTile />)
    await waitFor(() => expect(api.getInputs).toHaveBeenCalled())
    expect(screen.queryByTestId('hub-results-business-case')).toBeNull()
  })

  it('shows NPV and payback after a run, labelled as its own basis', async () => {
    api.getInputs.mockResolvedValue(stored)
    api.getStudy.mockResolvedValue({ status: 'done', report: { currency: 'EUR', kpis: {
      project_npv: { value: 18400000, status: 'ok', reason: null, unit: 'EUR' },
      project_npv_without_end_value: { value: 9000000, status: 'ok', reason: null, unit: 'EUR' },
      payback_years: { value: 6.5, status: 'ok', reason: null } } } })
    wrap(<BusinessCaseTile />)
    expect((await screen.findByTestId('hub-results-bc-payback_years')).textContent).toContain('6.5 years')
    expect(screen.getByTestId('hub-results-bc-project_npv').textContent).toContain('€\u00a018\u00a0m')
    expect(screen.getByTestId('hub-results-bc-project_npv_without_end_value').textContent).toContain('€\u00a09')
    expect(screen.getByTestId('hub-results-bc-basis').textContent).toContain('not summed')
    expect(screen.getByTestId('hub-results-bc-show').textContent).toBe('Show the business case ›')
  })

  it('names the missing input when a figure is not established', async () => {
    api.getInputs.mockResolvedValue(stored)
    api.getStudy.mockResolvedValue({ status: 'done', report: { kpis: {
      project_npv: { value: null, status: 'not_established', reason: 'wacc_nominal_missing' },
      payback_years: { value: null, status: 'not_established', reason: 'never_recovers' } } } })
    wrap(<BusinessCaseTile />)
    expect((await screen.findByTestId('hub-results-bc-missing')).textContent).toContain('the WACC is not set')
    expect(screen.getByTestId('hub-results-bc-finance')).toBeTruthy()
    expect(screen.queryByTestId('hub-results-bc-project_npv')).toBeNull()
  })

  it('shows no figure for a report the inputs have moved past', async () => {
    api.getInputs.mockResolvedValue(stored)
    api.getStudy.mockResolvedValue({ status: 'done', staleness: { stale: true }, report: { kpis: {
      project_npv: { value: 5, status: 'ok', reason: null }, payback_years: { value: 1, status: 'ok', reason: null } } } })
    wrap(<BusinessCaseTile />)
    expect((await screen.findByTestId('hub-results-bc-stale')).textContent).toContain('Out of date')
    expect(screen.queryByTestId('hub-results-bc-project_npv')).toBeNull()
  })

  it('says it is running, never not run, while a run is in progress', async () => {
    api.getInputs.mockResolvedValue(stored)
    api.getStudy.mockResolvedValue({ status: 'running', report: { kpis: {} } })
    wrap(<BusinessCaseTile />)
    expect(await screen.findByTestId('hub-results-bc-running')).toBeTruthy()
    expect(screen.queryByTestId('hub-results-bc-none')).toBeNull()
  })

  it('says it has not been run when no report is stored', async () => {
    api.getInputs.mockResolvedValue(stored)
    wrap(<BusinessCaseTile />)
    expect((await screen.findByTestId('hub-results-bc-none')).textContent).toContain('Not run yet')
  })
})
