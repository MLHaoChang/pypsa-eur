// Spec expert-catalogue §4.1/§4.2/§4.4 (issue 03a): the Expert panel on the catalogue. Plain groups in
// fixed order, the depth selector (saved per user; a jump reveals without changing it), folds with a
// summary and the Assumed count, the in-panel filter, the lens with its "Showing for · Clear" chip and
// "needs" line, the range refusal, and the stored option round trip (GK B T3).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import fixture from '../../test/fixtures/assetSchema.json'
import type { AssetSchema, ProvenanceEntry } from '../../api/assetSchema'
import type { Catalogue, CatalogueDepth } from '../../catalogue/api'
import { CATALOGUE_KEY } from '../../catalogue/useCatalogue'
import { DEPTH_STORAGE_KEY, usePanelView } from '../../catalogue/panelStore'
import { entry } from '../../catalogue/testEntries'
import { AssetFieldsEdit } from './AssetFields'
import { useUIStore } from '../../store/uiStore'
import type { FS } from './cardKit'

const openParameter = vi.fn()
vi.mock('../../catalogue/openParameter', async orig => ({
  ...(await orig<typeof import('../../catalogue/openParameter')>()),
  openParameter: (...a: unknown[]) => openParameter(...a),
}))
const openGuide = vi.fn()
vi.mock('../../catalogue/guideStore', async orig => ({
  ...(await orig<typeof import('../../catalogue/guideStore')>()),
  openGuide: (...a: unknown[]) => openGuide(...a),
}))

const GEN = (fixture as Record<string, unknown>).Generator as AssetSchema
const GROUP_OF: Record<string, string> = {
  identity: 'general', size: 'size_limits', investment: 'investment', fom: 'investment',
  variable: 'running_cost', performance: 'operation', replacement: 'replacement', provenance: 'source',
}
const DEPTH_OF: Record<string, CatalogueDepth> = {
  name: 'essentials', carrier: 'essentials', bus: 'essentials', p_nom: 'essentials', marginal_cost: 'essentials',
  ramp_limit_up: 'advanced', fuel_curve_no_load: 'detail', p_min_pu: 'advanced',
}
const PLAIN: Record<string, string> = { p_nom: 'Capacity', marginal_cost: 'Variable cost', efficiency: 'Efficiency' }

const CATALOGUE: Catalogue = {
  version: 't',
  groups: ['general', 'size_limits', 'electrical', 'operation', 'running_cost', 'investment', 'reliability',
    'replacement', 'source'].map((id, i) => ({ id, plain_name: id.replace('_', ' '), short_help: '', order: i + 1, guide: null })),
  functions: [{ id: 'dispatch', plain_name: 'Dispatch', short_help: '', guide: null },
    { id: 'load_flow', plain_name: 'Load flow', short_help: '', guide: null }],
  asset_types: [],
  entries: GEN.groups.flatMap(g => g.fields.map((f, i) => entry({
    id: `generator.${f.key}`, model_name: f.key, plain_name: PLAIN[f.key] ?? f.label, short_help: `About ${f.key}.`,
    group: GROUP_OF[g.id], order: i, depth: DEPTH_OF[f.key] ?? 'basic', kind: f.kind, options: f.options,
    options_plain: f.key === 'process_role' ? f.options.map(o => `Plain ${o}`) : [],
    unit_display: f.unit_display, reveal_when: f.reveal_when, required: f.required,
    functions: f.key === 'efficiency' ? { load_flow: 'needs', dispatch: 'uses' }
      : f.key === 'p_nom' ? { dispatch: 'needs' } : f.key === 'p_min_pu' ? { load_flow: 'needs' } : {},
    range: f.key === 'p_nom' ? { min: 0, max: null, soft_min: null, soft_max: null } : null,
    default: f.key === 'dc_ac_ratio' ? { value: 1.2, source: 'engine' } : null,
  }))),
}

const BASE: FS = {
  name: 'g1', carrier: 'gas', bus: 'b', p_nom: '10', marginal_cost: '', efficiency: '', p_min_pu: '',
  p_nom_extendable: 'false', committable: 'false', process_role: '',
}

function Panel({ fs: initial, provenance, focusField, onFs }: {
  fs?: FS; provenance?: Record<string, ProvenanceEntry>; focusField?: string; onFs?: (fs: FS) => void
}) {
  const [fs, setFs] = useState<FS>({ ...BASE, ...initial })
  onFs?.(fs)
  return (
    <div className="grid grid-cols-2">
      <AssetFieldsEdit schema={GEN} fs={fs} set={setFs} current={{ ...BASE, ...initial }} carriers={[]} buses={[]}
        provenance={provenance} focusField={focusField} />
    </div>
  )
}

function mount(props: Parameters<typeof Panel>[0] = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  qc.setQueryData(CATALOGUE_KEY, CATALOGUE)
  return render(<QueryClientProvider client={qc}><Panel {...props} /></QueryClientProvider>)
}

const has = (id: string) => screen.queryByTestId(`param-generator.${id}`) !== null

beforeEach(() => {
  window.localStorage.removeItem(DEPTH_STORAGE_KEY)
  usePanelView.setState({ depth: 'basic', lens: 'all', reveal: null })
  openParameter.mockReset()
  openGuide.mockReset()
})
afterEach(() => cleanup())

describe('one CatalogueField per entry', () => {
  it('shows the plain name and unit, tagged with the entry id', () => {
    mount()
    const cap = screen.getByTestId('param-generator.p_nom')
    expect(cap.textContent).toContain('Capacity')
    expect(cap.textContent).toContain('(MW)')
  })

  it('opens the entry in the guide from its (i) button', () => {
    mount()
    fireEvent.click(screen.getByTestId('param-generator.p_nom-guide'))
    expect(openGuide).toHaveBeenCalledWith('generator.p_nom', expect.anything())
  })

  it('refuses a value outside the hard range with the server\'s plain-name text', () => {
    mount({ fs: { p_nom: '-5' } })
    expect(screen.getByTestId('param-generator.p_nom-range').textContent).toBe('Capacity must be at least 0; got -5.0.')
  })

  it('shows the Assumed chip for a default-pack value, with one key line for the panel', () => {
    const stamp: ProvenanceEntry = { status: 'default', source: 'Generic pack', source_year: 2024, currency_year: null,
      range: null, illustrative: false }
    mount({ provenance: { marginal_cost: stamp, efficiency: stamp } })
    expect(screen.getByTestId('param-generator.marginal_cost-assumed').textContent).toBe('Assumed')
    expect(screen.getAllByTestId('panel-assumed-key')).toHaveLength(1)
    expect(screen.getByTestId('panel-assumed-key').textContent).toBe('Assumed a default value, used until you set your own.')
  })

  it('shows the short help only at Advanced and Full detail', () => {
    mount()
    expect(screen.queryByTestId('param-generator.p_nom-help')).toBeNull()
    fireEvent.click(screen.getByTestId('panel-depth-advanced'))
    expect(screen.getByTestId('param-generator.p_nom-help').textContent).toBe('About p_nom.')
  })
})

describe('stored option round trip (GK B T3)', () => {
  it('lists plain option names but keeps the raw option as the value', () => {
    let seen: FS = {}
    mount({ onFs: fs => { seen = fs } })
    const select = within(screen.getByTestId('asset-enum-process_role')).getByRole('combobox') as HTMLSelectElement
    const raw = GEN.groups[0].fields.find(f => f.key === 'process_role')!.options[0]
    expect(within(select).getByText(`Plain ${raw}`)).toBeTruthy()
    fireEvent.change(select, { target: { value: raw } })
    expect(seen.process_role).toBe(raw)
  })

  it('reads an unknown stored option as itself, flagged, never blank or coerced', () => {
    mount({ fs: { process_role: 'legacy_role' } })
    const select = within(screen.getByTestId('asset-enum-process_role')).getByRole('combobox') as HTMLSelectElement
    expect(select.value).toBe('legacy_role')
    expect(screen.getByTestId('asset-enum-unknown-process_role').textContent).toContain('legacy_role')
  })
})

describe('depth', () => {
  it('opens at Basic and nests: Basic shows every Essentials entry', () => {
    mount()
    expect(screen.getByTestId('panel-depth-basic').getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByTestId('panel-depth-essentials'))
    const essentials = ['name', 'p_nom', 'marginal_cost'].filter(has)
    expect(essentials).toEqual(['name', 'p_nom', 'marginal_cost'])
    expect(has('efficiency')).toBe(false)
    fireEvent.click(screen.getByTestId('panel-depth-basic'))
    expect(['name', 'p_nom', 'marginal_cost', 'efficiency'].every(has)).toBe(true)
  })

  it('folds deeper entries per group with a count, one click away', () => {
    mount()
    expect(has('p_min_pu')).toBe(false)
    const fold = screen.getByTestId('panel-group-operation-advanced')
    expect(fold.textContent).toMatch(/Advanced \(\d+\)/)
    fireEvent.click(fold)
    expect(has('p_min_pu')).toBe(true)
    expect(usePanelView.getState().depth).toBe('basic')
  })

  it('says how many values a fold holds, so an edit is never hidden silently', () => {
    mount({ fs: { p_min_pu: '0.3' } })
    expect(screen.getByTestId('panel-group-operation-advanced').textContent).toMatch(/^▸ Advanced \(\d+ · 1 set\)$/)
  })

  it('in Guided (the field drawer) shows the Essentials, the rest behind folds, and leaves the saved depth', () => {
    useUIStore.setState({ uiMode: 'guided' })
    try {
      usePanelView.setState({ depth: 'advanced' })
      mount()
      expect(screen.queryByTestId('panel-depth')).toBeNull()
      expect(['name', 'p_nom', 'marginal_cost'].every(has)).toBe(true)
      expect(has('efficiency')).toBe(false)
      fireEvent.click(screen.getByTestId('panel-group-operation-basic'))
      expect(has('efficiency')).toBe(true)
      expect(usePanelView.getState().depth).toBe('advanced')
    } finally { useUIStore.setState({ uiMode: 'expert' }) }
  })

  it('is saved per user, not per project', () => {
    mount()
    fireEvent.click(screen.getByTestId('panel-depth-detail'))
    expect(window.localStorage.getItem(DEPTH_STORAGE_KEY)).toBe('detail')
  })

  it('a jump through openParameter reveals that asset\'s field, until its panel closes', () => {
    usePanelView.setState({ reveal: { scope: 'Generator', asset: 'g1', key: 'p_min_pu' } })
    const { unmount } = mount()
    expect(has('p_min_pu')).toBe(true)
    expect(usePanelView.getState().depth).toBe('basic')
    unmount()
    expect(usePanelView.getState().reveal).toBeNull()
  })

  it('ignores a reveal meant for another asset', () => {
    usePanelView.setState({ reveal: { scope: 'Generator', asset: 'other', key: 'p_min_pu' } })
    mount()
    expect(has('p_min_pu')).toBe(false)
  })

  it('a jump to a deeper field reveals it without changing the saved depth', () => {
    mount({ focusField: 'p_min_pu' })
    expect(has('p_min_pu')).toBe(true)
    expect(usePanelView.getState().depth).toBe('basic')
    expect(window.localStorage.getItem(DEPTH_STORAGE_KEY)).toBeNull()
  })
})

describe('groups', () => {
  it('fold with ▸/▾ and show a one-line summary while folded', () => {
    mount()
    const head = screen.getByTestId('panel-group-size_limits')
    expect(head.textContent).toContain('▾')
    fireEvent.click(head)
    expect(head.textContent).toContain('▸')
    expect(has('p_nom')).toBe(false)
    expect(screen.getByTestId('panel-group-size_limits-summary').textContent).toBe('Capacity: 10 MW · 1 set')
  })

  it('count Assumed values in the group header', () => {
    const stamp: ProvenanceEntry = { status: 'default', source: null, source_year: null, currency_year: null,
      range: null, illustrative: false }
    mount({ provenance: { marginal_cost: stamp } })
    expect(screen.getByTestId('panel-group-running_cost-assumed').textContent).toBe('Assumed 1')
  })

  it('give the reason for a deeper field too, so a fold never hides one silently', () => {
    mount()
    const ramp = CATALOGUE.entries.find(e => e.model_name === 'ramp_limit_up')!.plain_name
    expect(screen.getAllByTestId('panel-reason-operation').some(p => p.textContent?.includes(ramp))).toBe(true)
  })

  it('give reasons on the fallback path while the catalogue loads', () => {
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, enabled: false } } })}>
      <div className="grid grid-cols-2"><AssetFieldsEdit schema={GEN} fs={BASE} set={() => {}} current={BASE} carriers={[]} buses={[]} /></div>
    </QueryClientProvider>)
    expect(screen.getAllByTestId(/^asset-reason-/).some(p => /shown when the energy type is wind/.test(p.textContent ?? ''))).toBe(true)
  })

  it('show the built-in default of an unset field at Full detail only', () => {
    mount()
    expect(screen.queryByTestId('param-generator.dc_ac_ratio-built-in')).toBeNull()
    fireEvent.click(screen.getByTestId('panel-depth-detail'))
    expect(screen.getByTestId('param-generator.dc_ac_ratio-built-in').textContent).toBe('Built-in default: 1.2')
  })

  it('say on one line why a field is out of view (UX DGS-EXTRAS-1)', () => {
    mount()
    const reasons = screen.getAllByTestId('panel-reason-size_limits').map(p => p.textContent)
    expect(reasons.some(r => /: shown when .+ is on\.$/.test(r ?? ''))).toBe(true)
  })
})

describe('filter', () => {
  it('narrows to matching fields at any depth, with the "/" hint and key', () => {
    mount()
    const input = screen.getByTestId('panel-filter') as HTMLInputElement
    expect(input.parentElement?.textContent).toContain('/')
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: '/' })) })
    expect(document.activeElement).toBe(input)
    fireEvent.change(input, { target: { value: 'no_load' } })
    expect(has('fuel_curve_no_load')).toBe(true)
    expect(has('p_nom')).toBe(false)
    fireEvent.change(input, { target: { value: 'zzz' } })
    expect(screen.getByTestId('panel-no-match').textContent).toBe('No field matches "zzz".')
  })
})

describe('lens', () => {
  it('a saved Expert lens never filters or marks Guided, and stays saved', () => {
    usePanelView.setState({ lens: 'load_flow' })
    useUIStore.setState({ uiMode: 'guided' })
    try {
      mount()
      expect(screen.queryByTestId('panel-lens-chip')).toBeNull()
      expect(screen.queryByTestId('panel-needs')).toBeNull()
      expect(has('p_nom')).toBe(true)
      expect(usePanelView.getState().lens).toBe('load_flow')
    } finally { useUIStore.setState({ uiMode: 'expert' }) }
  })

  it('shows "Showing for: Load flow · Clear", keeps Essentials, and names what is missing', () => {
    mount()
    fireEvent.change(screen.getByTestId('panel-lens'), { target: { value: 'load_flow' } })
    const chip = screen.getByTestId('panel-lens-chip')
    expect(chip.textContent).toContain('Showing for:')
    expect(chip.textContent).toContain('Clear')
    expect(has('p_nom')).toBe(true)
    expect(has('name')).toBe(true)
    expect(has('fuel_price')).toBe(false)
    expect(screen.getByTestId('panel-needs').textContent).toBe('Load flow needs 2 more: Efficiency ›, Minimum output share ›'
      .replace('Minimum output share', CATALOGUE.entries.find(e => e.model_name === 'p_min_pu')!.plain_name))
    fireEvent.click(screen.getByTestId('panel-needs-generator.efficiency'))
    expect(openParameter).toHaveBeenCalledWith({ entry: expect.objectContaining({ id: 'generator.efficiency' }), asset: 'g1' })
    fireEvent.click(screen.getByTestId('panel-lens-clear'))
    expect(usePanelView.getState().lens).toBe('all')
    expect(screen.queryByTestId('panel-lens-chip')).toBeNull()
  })

  it('marks a folded group whose entries the lens needs', () => {
    usePanelView.setState({ lens: 'load_flow' })
    mount()
    fireEvent.click(screen.getByTestId('panel-group-operation'))
    expect(screen.getByTestId('panel-group-operation-needs').textContent).toBe('2 needed for Load flow')
  })

  it('is never saved', () => {
    mount()
    fireEvent.change(screen.getByTestId('panel-lens'), { target: { value: 'dispatch' } })
    expect(JSON.stringify({ ...window.localStorage })).not.toContain('dispatch')
  })
})
