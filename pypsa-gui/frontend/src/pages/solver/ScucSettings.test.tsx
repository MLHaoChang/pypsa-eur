// DC 22 PR B: Solver settings › Network › Reliability › "Cover the loss of a
// unit". The labels are the catalogue's; the losses are picked from the
// project's own units, batteries and grid-import links; off keeps the fields
// visible but disabled with the reason; a bad response time is refused inline
// with the field's label and never patched.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { SolverConfig } from '../../api/types'
import { useUIStore } from '../../store/uiStore'
import MODEL_NAMES from '../../catalogue/modelNames.generated.json'
import { NONE_PICKED, OFF_REASON, RESPONSE_REFUSAL, SCUC_WORDS, SOME_PICKED, ScucSettings } from './ScucSettings'

const net = vi.hoisted(() => ({ getGenerators: vi.fn(), getStorageUnits: vi.fn() }))
const scuc = vi.hoisted(() => ({ links: vi.fn() }))
vi.mock('../../api/scuc', () => ({ scucApi: scuc }))
vi.mock('../../api/network', async () => {
  const real = await vi.importActual<typeof import('../../api/network')>('../../api/network')
  return { ...real, networkApi: { ...real.networkApi, ...net } }
})

const DRAFT = { scuc: true, scuc_contingencies: [], scuc_response_min: null } as unknown as SolverConfig

function renderIt(draft: Partial<SolverConfig> = {}) {
  const patch = vi.fn()
  const onError = vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}>
    <ScucSettings draft={{ ...DRAFT, ...draft } as SolverConfig} patch={patch} onError={onError} />
  </QueryClientProvider>)
  return { patch, onError }
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'p', uiMode: 'expert' })
  net.getGenerators.mockResolvedValue([{ name: 'GT 3' }])
  net.getStorageUnits.mockResolvedValue([{ name: 'BESS A' }, { name: 'Pumped' }])
  scuc.links.mockResolvedValue({
    links: [{ kind: 'Unit', name: 'Fuel cell' }, { kind: 'Grid link', name: 'Import' }], storage: ['Pumped'],
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Cover the loss of a unit settings', () => {
  it('names the setting with the catalogue plain names', () => {
    const rel = (MODEL_NAMES as Record<string, Record<string, string>>).reliability
    expect(SCUC_WORDS).toEqual({ title: rel.scuc, losses: rel.scuc_contingencies, response: rel.scuc_response_min })
    renderIt()
    const block = screen.getByTestId('solver-scuc')
    expect(block.textContent).toContain('Cover the loss of a unit')
    expect(block.textContent).toContain('Losses to cover')
    expect(block.textContent).toContain('Response time (min)')
    expect(block.textContent).not.toMatch(/scuc|solver_config|SCUC|contingenc/i)
  })

  it('picks from the units, batteries and grid-import links', async () => {
    const { patch } = renderIt()
    await screen.findByText('GT 3')
    const box = screen.getByTestId('solver-scuc-losses')
    expect(box.textContent).toContain('Unit GT 3')
    expect(box.textContent).toContain('Battery BESS A')
    expect(box.textContent).toContain('Grid link Import')
    expect(box.textContent).toContain('Unit Fuel cell')
    expect(box.textContent).toContain('Storage Pumped')
    expect(screen.getByTestId('solver-scuc-none-picked').textContent).toBe(NONE_PICKED)
    expect(screen.queryByTestId('solver-scuc-some-picked')).toBeNull()
    fireEvent.click(screen.getByText('BESS A').closest('label')!.querySelector('input')!)
    expect(patch).toHaveBeenCalledWith({ scuc_contingencies: ['BESS A'] })
  })

  it('shows a picked list without the default line, and a name no longer in the network', async () => {
    const { patch } = renderIt({ scuc_contingencies: ['GT 3', 'Old unit'] })
    expect(screen.queryByTestId('solver-scuc-gone')).toBeNull()  // not before the lists load
    await screen.findByText('BESS A')
    expect(screen.queryByTestId('solver-scuc-none-picked')).toBeNull()
    expect(screen.getByTestId('solver-scuc-some-picked').textContent).toBe(SOME_PICKED)
    expect(screen.getByTestId('solver-scuc').textContent).toContain('It can also take several times as long')
    expect(screen.getByTestId('solver-scuc-gone').textContent).toContain('Old unit')
    expect(screen.getByTestId('solver-scuc-gone').textContent).toContain('Not in this network: untick it to run.')
    expect(screen.getByTestId('solver-scuc').textContent).toContain('covers the loss of any one of the Losses to cover')
    fireEvent.click(screen.getByTestId('solver-scuc-gone').querySelector('input')!)
    expect(patch).toHaveBeenCalledWith({ scuc_contingencies: ['GT 3'] })
  })

  it('keeps the fields visible but disabled while off, with the reason', async () => {
    renderIt({ scuc: false })
    await screen.findByText('GT 3')
    expect(screen.getByTestId('solver-scuc-off-reason').textContent).toBe(OFF_REASON)
    expect(OFF_REASON).toBe('Turn on Cover the loss of a unit to set these.')
    expect((screen.getByTestId('solver-scuc-losses') as HTMLFieldSetElement).disabled).toBe(true)
    expect((screen.getByTestId('solver-scuc-response') as HTMLInputElement).disabled).toBe(true)
    expect(screen.queryByTestId('solver-scuc-none-picked')).toBeNull()
  })

  it('folds the losses after eight', async () => {
    net.getGenerators.mockResolvedValue(Array.from({ length: 10 }, (_, i) => ({ name: `GT ${i + 1}` })))
    renderIt()
    await screen.findByText('GT 1')
    expect(screen.queryByText('GT 9')).toBeNull()
    const more = screen.getByTestId('solver-scuc-more')
    expect(more.textContent).toBe('▸ (6 more) Show all')
    fireEvent.click(more)
    expect(screen.getByText('Import')).toBeTruthy()
    expect(more.textContent).toBe('▾ Show fewer')
  })

  it('shows the default response time of 10 min', () => {
    renderIt()
    expect((screen.getByTestId('solver-scuc-response') as HTMLInputElement).value).toBe('10')
  })

  it('refuses a response time that is not above 0, opening with the label, and never patches it', () => {
    const { patch, onError } = renderIt()
    fireEvent.change(screen.getByTestId('solver-scuc-response'), { target: { value: '0' } })
    expect(screen.getByTestId('solver-scuc-response-error').textContent).toBe(RESPONSE_REFUSAL)
    expect(RESPONSE_REFUSAL.startsWith('Response time: ')).toBe(true)
    expect(onError).toHaveBeenLastCalledWith(RESPONSE_REFUSAL)
    expect(patch).not.toHaveBeenCalled()
    fireEvent.change(screen.getByTestId('solver-scuc-response'), { target: { value: '15' } })
    expect(patch).toHaveBeenCalledWith({ scuc_response_min: 15 })
    expect(onError).toHaveBeenLastCalledWith(null)
  })

  it('clears a refusal when switched off, so Save is not held', () => {
    const { patch, onError } = renderIt()
    fireEvent.change(screen.getByTestId('solver-scuc-response'), { target: { value: '-1' } })
    fireEvent.click(screen.getByTestId('solver-scuc-on'))
    expect(onError).toHaveBeenLastCalledWith(null)
    expect(patch).toHaveBeenCalledWith({ scuc: false })
  })
})
