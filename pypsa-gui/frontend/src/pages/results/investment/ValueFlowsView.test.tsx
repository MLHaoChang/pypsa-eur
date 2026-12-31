import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, fireEvent, within, waitFor, cleanup } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ChartSpec } from '../../../api/reports'
import { resetReportCharts } from '../reportCharts'
import ValueFlowsView from './ValueFlowsView'
import { TWO_WAY } from './valueFlows.test'
import { expectAllButtonsNamed } from '../../../test-utils/accessibleName'
import * as shared from '../shared'
import { useUIStore } from '../../../store/uiStore'

vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))
vi.mock('../../../utils/chartPng', () => ({
  svgToPngBlob: vi.fn().mockResolvedValue(new Blob(['png'], { type: 'image/png' })),
}))
const reportApi = vi.hoisted(() => ({ listReportCharts: vi.fn(), addReportChart: vi.fn(), removeReportChart: vi.fn() }))
vi.mock('../../../api/reports', async () => ({
  ...(await vi.importActual<typeof import('../../../api/reports')>('../../../api/reports')),
  ...reportApi,
}))

describe('ValueFlowsView', () => {
  it('links to the physical energy-flow view', () => {
    render(<ValueFlowsView payload={TWO_WAY} sankeyWidth={600} />)
    fireEvent.click(screen.getByTestId('vf-to-energy-flows'))
    expect(useUIStore.getState().resultsTabRequest).toBe('flows')
  })

  it('shows the table with its sums and a Sankey of a two-way pair', () => {
    const { container } = render(<ValueFlowsView payload={TWO_WAY} sankeyWidth={600} />)
    expect(screen.getByTestId('vf-conservation').getAttribute('data-status')).toBe('ok')
    const dev = screen.getByTestId('vf-row-developer')
    expect(within(dev).getByText('-800')).toBeTruthy()
    expect(dev.textContent).toContain('Developer')
    expect(dev.textContent).not.toContain('(developer)')
    // The app's disclosure: a button that opens the streams, no bare <details>.
    expect(dev.querySelector('details')).toBeNull()
    expect(screen.queryByTestId('vf-stream-developer-dr_availability')).toBeNull()
    fireEvent.click(screen.getByTestId('vf-fold-developer'))
    expect(screen.getByTestId('vf-fold-developer').getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByTestId('vf-stream-developer-dr_availability').textContent)
      .toContain('300')
    // ui-modern 02 slice 6: the shared frame, the SVG action and a key for the node colours.
    const frame = screen.getByTestId('vf-flow')
    expect(frame.hasAttribute('data-chart-frame')).toBe(true)
    expect(within(frame).getByRole('heading', { name: /^Money flows · / })).toBeTruthy()
    expect(within(frame).getByRole('button', { name: 'SVG' })).toBeTruthy()
    expect(screen.getByTestId('vf-key').textContent).toBe('Blue: a participant of this projectGrey: external')
    const svg = screen.getByTestId('vf-sankey').querySelector('svg')
    expect(svg).toBeTruthy()
    // Five nodes drawn (the pair dso ↔ developer is two payer and two payee
    // nodes, never a loop) and three links.
    const labels = [...svg!.querySelectorAll('text')].map(t => t.textContent)
    expect(labels.filter(l => l === 'Netz AG')).toHaveLength(2)
    expect(labels.filter(l => l === 'Developer')).toHaveLength(2)
    // Node names read as the table's do, never as a raw id.
    expect(labels).toContain('Retailer')
    expect(labels).not.toContain('retailer')
    expect(svg!.querySelectorAll('path.recharts-sankey-link, .recharts-sankey-link path, path')
      .length).toBeGreaterThanOrEqual(3)
    expectAllButtonsNamed(container)
  })

  it('does not draw an incomplete ledger and names its flags', () => {
    const payload = structuredClone(TWO_WAY)
    payload.conservation_ok = null
    payload.flags = ['ledger_incomplete:2']
    payload.periods!._.conservation = { ok: null, checks: [
      { name: 'reconciliation', ok: null, detail: '2 line(s) unknown' }] }
    payload.periods!._.by_participant.dso.net = null
    render(<ValueFlowsView payload={payload} sankeyWidth={600} />)
    expect(screen.getByTestId('vf-conservation').textContent)
      .toContain('not established (reconciliation)')
    expect(screen.queryByTestId('vf-sankey')).toBeNull()
    expect(within(screen.getByTestId('vf-flow')).queryByRole('button', { name: 'SVG' })).toBeNull()
    expect(screen.getByTestId('vf-sankey-unavailable').textContent).toContain('ledger_incomplete:2')
    expect(within(screen.getByTestId('vf-row-dso')).getAllByText('unavailable').length).toBe(1)
  })

  it('says the battery wear flags in words, not as keys', () => {
    const payload = structuredClone(TWO_WAY)
    payload.conservation_ok = null
    payload.flags = ['battery_wear_not_a_cash_flow', 'battery_wear_not_established']
    payload.periods!._.conservation = { ok: null, checks: [
      { name: 'reconciliation', ok: null, detail: '2 line(s) unknown' }] }
    render(<ValueFlowsView payload={payload} sankeyWidth={600} />)
    const text = screen.getByTestId('vf-sankey-unavailable').textContent
    expect(text).toContain('The wear of battery cells that the solve charged is not a payment, so it is not in this case.')
    expect(text).toContain("The saved record of battery wear can't be read, so its amount is not known. Solve again to count it.")
    expect(text).not.toContain('battery_wear')
  })

  it('names a failed check', () => {
    const payload = structuredClone(TWO_WAY)
    payload.periods!._.conservation = { ok: false, checks: [
      { name: 'coverage', ok: false, detail: ['bill:energy: …'] }] }
    render(<ValueFlowsView payload={payload} sankeyWidth={600} />)
    expect(screen.getByTestId('vf-conservation').textContent).toBe('Conservation failed: coverage')
  })

  it('exports the table as CSV and picks a period', () => {
    const spy = vi.spyOn(shared, 'downloadCSV').mockImplementation(() => {})
    const payload = structuredClone(TWO_WAY)
    payload.periods = { 2030: TWO_WAY.periods!._, 2040: structuredClone(TWO_WAY.periods!._) }
    payload.periods[2040].by_participant.developer.net = -900
    render(<ValueFlowsView payload={payload} sankeyWidth={600} />)
    fireEvent.change(screen.getByLabelText(/Period/), { target: { value: '2040' } })
    expect(within(screen.getByTestId('vf-row-developer')).getByText('-900')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Export CSV' }))
    expect(spy).toHaveBeenCalledWith('value_flows_2040.csv', expect.any(Array), expect.any(Array))
    spy.mockRestore()
  })
})

describe('ValueFlowsView · report', () => {
  beforeEach(() => {
    resetReportCharts()
    reportApi.listReportCharts.mockReset().mockResolvedValue({ charts: [], limit: 12 })
    reportApi.addReportChart.mockReset().mockImplementation(async (_p: string, spec: ChartSpec) => ({
      id: 'chart-0123456789abcdef', created_at: 't', earlier_solve: false, ...spec,
    }))
    useUIStore.setState({ currentProject: 'demo' })
  })

  async function save(period?: string) {
    const payload = structuredClone(TWO_WAY)
    payload.periods = { 2030: TWO_WAY.periods!._, 2040: structuredClone(TWO_WAY.periods!._) }
    render(<ValueFlowsView payload={payload} sankeyWidth={600} />)
    if (period) fireEvent.change(screen.getByLabelText(/Period/), { target: { value: period } })
    const frame = screen.getByTestId('vf-flow')
    await userEvent.click(await within(frame).findByRole('button', { name: 'Add to report' }))
    await waitFor(() => expect(reportApi.addReportChart).toHaveBeenCalled())
    const spec = reportApi.addReportChart.mock.calls.at(-1)![1] as ChartSpec
    cleanup()
    reportApi.addReportChart.mockClear()
    return spec
  }

  it('saves the flow table, and each period is its own figure', async () => {
    const a = await save('2030')
    expect(a.view).toBe('value-flows')
    expect(a.figure).toBe('value_flows_2030')
    expect(a.columns!.length).toBeGreaterThan(0)
    expect(a.rows!.length).toBeGreaterThan(0)
    const b = await save('2040')
    expect(b.figure).toBe('value_flows_2040')
    expect(a.figure).not.toBe(b.figure)
  })
})
