import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { BUSY_REASON } from '../../../components/BusyRead'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AssumptionsTable, WhatWeAssumed } from './AssumptionsBehindResult'
import { studyChainApi, type AssumptionRow } from '../../../api/studyChain'
import { useUIStore } from '../../../store/uiStore'
import * as nav from '../../../layout/flowNavigation'

vi.mock('../../../layout/flowNavigation', () => ({ openFlowTargetInPlace: vi.fn(), openCommonCauseGroups: vi.fn() }))

const row = (o: Partial<AssumptionRow>): AssumptionRow => ({ key: 'k', stage: 'load', label: 'PUE at design',
  shown: 'template value', provenance: 'assumed', moves_result: true, moves_source: 'static', stale: false, unreadable: false,
  conflicts_with: [], source: null, fix: null, ...o })
const ROWS = [
  row({ key: 'a', fix: { card: 'dc_load', section: 'loads', component: '', entity: '', field: 'pue_at_design' } }),
  row({ key: 'b', stage: 'ram', label: 'Gas outage rate', moves_result: null, moves_source: 'unknown' }),
  row({ key: 'c', stage: 'load', label: 'Waste heat note', moves_result: false, moves_source: 'record' }),
]

function mount(ui: React.ReactElement) {
  useUIStore.setState({ currentProject: 'p' } as never)
  vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(ROWS)
  return render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
}
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('What we assumed: loading and failure', () => {
  it('shows a skeleton while pending and the synthetic line stays', async () => {
    useUIStore.setState({ currentProject: 'p' } as never)
    vi.spyOn(studyChainApi, 'getAssumptions').mockReturnValue(new Promise(() => {}))
    render(<QueryClientProvider client={new QueryClient()}><WhatWeAssumed /></QueryClientProvider>)
    expect(screen.getByTestId('what-we-assumed-loading')).toBeTruthy()
  })
  it('says it is unavailable on error and Try again reads it again', async () => {
    useUIStore.setState({ currentProject: 'p' } as never)
    const spy = vi.spyOn(studyChainApi, 'getAssumptions').mockRejectedValue(new Error('x'))
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AssumptionsTable /></QueryClientProvider>)
    fireEvent.click(await screen.findByText('Try again', undefined, { timeout: 3000 }))  // after the one new try
    await waitFor(() => expect(spy.mock.calls.length).toBeGreaterThan(1))
    expect(await screen.findByText('The assumptions could not be read. Try again in a moment.', undefined, { timeout: 3000 })).toBeTruthy()
  })
  it.each([['Guided', <WhatWeAssumed key="g" />], ['Expert', <AssumptionsTable key="e" />]])(
    '%s: a busy project is said in place, never as if nothing were assumed', async (_mode, ui) => {
      useUIStore.setState({ currentProject: 'p' } as never)
      vi.spyOn(studyChainApi, 'getAssumptions').mockRejectedValue(
        Object.assign(new Error('x'), { response: { status: 409, data: { detail: { error_kind: 'network_busy' } } } }))
      render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
      expect(await screen.findByText(BUSY_REASON, undefined, { timeout: 5000 })).toBeTruthy()
      expect(screen.getByRole('button', { name: 'Try again: What we assumed' })).toBeTruthy()
      expect(screen.queryByText('No assumed inputs.')).toBeNull()
      expect(screen.queryByText(/What we assumed \(/)).toBeNull()
    })
})

describe('What we assumed', () => {
  it('folds to five rows with (N more) Show all', async () => {
    const many = Array.from({ length: 7 }, (_, i) => row({ key: `m${i}`, label: `Row ${i}` }))
    useUIStore.setState({ currentProject: 'p' } as never)
    vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue(many)
    render(<QueryClientProvider client={new QueryClient()}><WhatWeAssumed /></QueryClientProvider>)
    expect(await screen.findAllByTestId('what-we-assumed-row')).toHaveLength(5)
    expect(screen.getByTestId('what-we-assumed-toggle').textContent).toContain('(2 more) Show all')
    fireEvent.click(screen.getByTestId('what-we-assumed-toggle'))
    expect(screen.getAllByTestId('what-we-assumed-row')).toHaveLength(7)
  })
  it.each([['guided', <WhatWeAssumed key="g" />, 'what-we-assumed-fix', 'Edit in Expert ›'],
    ['expert', <AssumptionsTable key="e" />, 'assumptions-table-fix', 'Edit ›']] as const)(
    '%s: failures that generators share open the common-cause groups', async (uiMode, ui, testId, words) => {
      useUIStore.setState({ currentProject: 'p', uiMode } as never)
      vi.spyOn(studyChainApi, 'getAssumptions').mockResolvedValue([row({ key: 'run:shared_failures:Generator:gas',
        fix: { card: 'inputs', section: 'assets', component: 'Generator', entity: 'g1', field: '' } })])
      render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
      const link = await screen.findByTestId(testId)
      expect(link.textContent?.trim()).toBe(words)
      vi.mocked(nav.openCommonCauseGroups).mockClear()
      vi.mocked(nav.openFlowTargetInPlace).mockClear()
      fireEvent.click(link)
      expect(nav.openCommonCauseGroups).toHaveBeenCalledOnce()
      expect(nav.openFlowTargetInPlace).not.toHaveBeenCalled()
    })
  it('lists rows in the service order and links only rows with a fix target', async () => {
    mount(<WhatWeAssumed />)
    const rows = await screen.findAllByTestId('what-we-assumed-row')
    expect(rows).toHaveLength(3)
    expect(rows[0].textContent).toContain('Moves the result (expected)')
    expect(rows[1].textContent).toContain('Not tested')
    expect(rows[2].textContent).toContain('Does not move it')
    expect(rows[2].textContent).not.toContain('(expected)')
    expect(screen.getByTestId('what-we-assumed-key').textContent).toContain('Not tested')
    expect(screen.getAllByTestId('what-we-assumed-fix')).toHaveLength(1)
    fireEvent.click(screen.getByTestId('what-we-assumed-fix'))
    expect(nav.openFlowTargetInPlace).toHaveBeenCalledWith(
      expect.objectContaining({ section: 'loads', component: 'Load', entity: 'it_load' }))
  })
  it('an IT-load edit link scrolls to the Data-centre set-up anchor once it mounts', async () => {
    const block = document.createElement('div')
    block.setAttribute('data-anchor', 'dc-setup-block')
    block.scrollIntoView = vi.fn()
    document.body.appendChild(block)
    mount(<WhatWeAssumed />)
    fireEvent.click(await screen.findByTestId('what-we-assumed-fix'))
    expect(block.scrollIntoView).toHaveBeenCalled()
    block.remove()
  })
  it('the Expert table filters by stage and impact', async () => {
    mount(<AssumptionsTable />)
    await screen.findAllByTestId('assumptions-table-row')
    fireEvent.change(screen.getByTestId('assumptions-table-stage'), { target: { value: 'load' } })
    expect(screen.getAllByTestId('assumptions-table-row')).toHaveLength(2)
    fireEvent.change(screen.getByTestId('assumptions-table-moves'), { target: { value: 'Does not move it' } })
    expect(screen.getByTestId('assumptions-table').textContent).toContain('1 of 3')
    await waitFor(() => expect(screen.getAllByTestId('assumptions-table-row')).toHaveLength(1))
  })
})
