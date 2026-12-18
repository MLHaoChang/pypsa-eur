// Plan 1 A2: an individual asset node shows the type icon, the component name
// and the sizing figure; with the overlay on, the per-component dispatch
// (with direction), the SoC gauge for storage and the period-effective
// capacity in place of the installed figure. Rendered like the BusNode test:
// <ReactFlowProvider> for the Handles, the results context hand-built.
import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { ReactFlowProvider, type NodeProps } from '@xyflow/react'
import { AssetNode, AssetStateLegend } from './TopologyCanvas'
import { CanvasResultsContext, type AssetOverlay, type OverlayData } from '../components/CanvasResultsContext'
import type { AssetNodeDescriptor } from './topologyAssets'
import { CanvasMarksContext, type AssetMark } from '../canvas/CanvasStates'
import { LENS_DIM_OPACITY, lensDims } from '../canvas/assetStates'
import { assetMarkerHtml } from '../canvas/mapMarker'

const BESS: AssetNodeDescriptor = {
  id: 'asset-StorageUnit:BESS', cls: 'StorageUnit', name: 'BESS', bus: 'B', buses: [{ bus: 'B', port: 'bus' }],
  typeId: 'bess', typeLabel: 'Battery storage', color: '#7c3aed', icon: 'battery', carrier: 'battery',
  sizing: { amount: 40, unit: 'MWh' }, maxHours: 4, candidate: false, outOfService: false,
}

const overlay = (byAsset: Record<string, AssetOverlay>): OverlayData => ({
  enabled: true, idx: 0, iso: '', kind: 'p',
  byBus: new Map(), byLine: new Map(), byLink: new Map(), byAssetGroup: new Map(), byAssetGroupSoC: new Map(),
  byAssetGroupCapacity: new Map(), byAsset: new Map(Object.entries(byAsset)),
} as OverlayData)

function renderNode(d: AssetNodeDescriptor, results?: OverlayData, selected = false) {
  const node = <AssetNode {...({ id: d.id, data: d, selected } as unknown as NodeProps)} />
  return render(
    <ReactFlowProvider>
      {results ? <CanvasResultsContext.Provider value={results}>{node}</CanvasResultsContext.Provider> : node}
    </ReactFlowProvider>,
  )
}

describe('AssetNode', () => {
  it('shows the name, the sizing figure and the type as its tooltip', () => {
    const { container, getByText } = renderNode(BESS)
    getByText('BESS')
    expect(container.querySelector('[data-testid="asset-figure"]')?.textContent).toBe('40 MWh · 10 MW')
    expect(container.querySelector('[data-asset-node]')?.getAttribute('title')).toContain('Battery storage')
    expect(container.querySelector('svg')).not.toBeNull()   // the type icon
  })

  it('with the overlay on: dispatch with direction, SoC gauge, effective capacity in the sizing unit', () => {
    const { container, getByText } = renderNode(BESS, overlay({
      'StorageUnit:BESS': { cls: 'StorageUnit', dispatchMW: -2.5, socPct: 75, capacity: 15 },
    }))
    getByText('▼ 2.5 MW')                      // charging
    getByText('SoC 75 %')
    expect(container.querySelector('[data-testid="asset-figure"]')?.textContent).toBe('60 MWh · 15 MW')   // 15 MW × 4 h
  })

  it('a generator injects (▲); a load consumes (▼)', () => {
    const pv: AssetNodeDescriptor = { ...BESS, id: 'asset-Generator:PV', cls: 'Generator', name: 'PV', typeId: 'pv', icon: 'sun', sizing: { amount: 12, unit: 'MW' }, maxHours: undefined }
    renderNode(pv, overlay({ 'Generator:PV': { cls: 'Generator', dispatchMW: 7.5, socPct: null, capacity: 12 } })).getByText('▲ 7.5 MW')
    const hall: AssetNodeDescriptor = { ...pv, id: 'asset-Load:Hall', cls: 'Load', name: 'Hall', typeId: 'load', icon: 'load_elec', sizing: { amount: 8, unit: 'MW' } }
    renderNode(hall, overlay({ 'Load:Hall': { cls: 'Load', dispatchMW: 4, socPct: null, capacity: null } })).getByText('▼ 4.0 MW')
  })

  // Expert-catalogue 04 (spec §5.1): the states draw the same on every type.
  const style = (c: HTMLElement) => (c.querySelector('[data-asset-node]') as HTMLElement).style
  it('names its glyph with the type for assistive tech', () => {
    renderNode(BESS).getByRole('img', { name: 'Battery storage' })
  })
  it('colours the node by its type token and selects with the ink ring', () => {
    const { container } = renderNode(BESS, undefined, true)
    expect(style(container).borderColor).toBe('var(--color-asset-bess)')
    expect(style(container).boxShadow).toContain('var(--color-state-halo)')
  })
  it('a candidate is dashed with a "+" badge until a solve builds it', () => {
    const opt = { ...BESS, candidate: true }
    const open = renderNode(opt)
    expect(style(open.container).borderStyle).toBe('dashed')
    expect(open.container.querySelector('[data-testid="candidate-badge"]')).not.toBeNull()
    expect(open.container.querySelector('[data-asset-node]')?.getAttribute('title')).toContain('Candidate: sized by the study')
    const built = renderNode(opt, overlay({ 'StorageUnit:BESS': { cls: 'StorageUnit', dispatchMW: 0, socPct: null, capacity: 5 } }))
    expect(style(built.container).borderStyle).toBe('solid')
    expect(built.container.querySelector('[data-testid="candidate-badge"]')).toBeNull()
    const unbuilt = renderNode(opt, overlay({ 'StorageUnit:BESS': { cls: 'StorageUnit', dispatchMW: 0, socPct: null, capacity: 0 } }))
    expect(style(unbuilt.container).borderColor).toBe('var(--color-state-unbuilt)')
  })
  it('an out-of-service asset is hatched', () => {
    const { container } = renderNode({ ...BESS, outOfService: true })
    expect(style(container).backgroundImage).toContain('var(--color-state-hatch)')
    expect(container.querySelector('[data-asset-node]')?.getAttribute('title')).toContain('Out of service')
  })
  it('a multi-port node has one handle per port', () => {
    const chp: AssetNodeDescriptor = { ...BESS, id: 'asset-Link:CHP', cls: 'Link', name: 'CHP', typeId: 'chp', icon: 'chp',
      buses: [{ bus: 'B_el', port: 'bus1' }, { bus: 'B_gas', port: 'bus0' }, { bus: 'B_heat', port: 'bus2' }] }
    const { container } = renderNode(chp)
    const ids = [...container.querySelectorAll('[data-handleid]')].map(h => h.getAttribute('data-handleid')).filter(Boolean)
    expect(ids.sort()).toEqual(['bus0', 'bus1', 'bus2'])
  })
})

// UX 37 (04a condition 4): the legend never disagrees with the nodes. Each
// canvas below is drawn node by node; a dashed node needs the Candidate row and
// a hatched one the Out of service row, and a row with no such node is absent.
describe('AssetStateLegend', () => {
  const canvases: AssetNodeDescriptor[][] = [
    [BESS],
    [BESS, { ...BESS, id: 'asset-StorageUnit:new', name: 'new', candidate: true }],
    [BESS, { ...BESS, id: 'asset-StorageUnit:off', name: 'off', outOfService: true }],
    [{ ...BESS, candidate: true, outOfService: true }],
    [],
  ]
  it.each(canvases.map((c, i) => [i, c] as const))('canvas %i: a row for each state a node draws', (_i, descs) => {
    const drawn = descs.map(d => (renderNode(d).container.querySelector('[data-asset-node]') as HTMLElement).style)
    const dashed = drawn.some(st => st.borderStyle === 'dashed')
    const hatched = drawn.some(st => st.backgroundImage.includes('var(--color-state-hatch)'))
    const { queryByTestId } = render(<AssetStateLegend descs={descs} />)
    expect(queryByTestId('legend-state-candidate') !== null).toBe(dashed)
    expect(queryByTestId('legend-state-out-of-service') !== null).toBe(hatched)
    if (dashed) expect(queryByTestId('legend-state-candidate')?.textContent).toBe('Candidate: sized by the study')
    if (hatched) expect(queryByTestId('legend-state-out-of-service')?.textContent).toBe('Out of service')
  })
  it('the canvases cover both states', () => {
    expect(canvases.some(c => c.some(d => d.candidate))).toBe(true)
    expect(canvases.some(c => c.some(d => d.outOfService))).toBe(true)
  })
})

// UX GO 6, 7: the lens dims (readable, still a node) and the needs-input triangle carries its words.
describe('AssetNode marks', () => {
  const marked = (mark: AssetMark) => render(
    <ReactFlowProvider>
      <CanvasMarksContext.Provider value={{ byAsset: new Map([['StorageUnit:BESS', mark]]), lensName: 'Load flow', shown: {} }}>
        <AssetNode {...({ id: BESS.id, data: BESS, selected: false } as unknown as NodeProps)} />
      </CanvasMarksContext.Provider>
    </ReactFlowProvider>,
  )
  it('a dimmed node draws at the lens opacity and stays a node', () => {
    const el = marked({ needs: null, dimmed: true }).container.querySelector('[data-asset-node]') as HTMLElement
    expect(el.style.opacity).toBe(String(LENS_DIM_OPACITY))
    expect(el.dataset.lensDimmed).toBe('true')
  })
  it('a need draws the triangle, red only when it blocks a run, its words in the tooltip', () => {
    const lensNeed = { blocking: false, names: ['Reactance'], kind: 'k', words: 'Load flow needs 1 more: Reactance' }
    const { container, getByTestId, unmount } = marked({ needs: lensNeed, dimmed: false })
    expect(getByTestId('asset-needs').getAttribute('aria-label')).toBe(lensNeed.words)
    expect(getByTestId('asset-needs').querySelector('[data-needs]')?.getAttribute('data-needs')).toBe('lens')
    expect((container.querySelector('[data-asset-node]') as HTMLElement).title).toContain(lensNeed.words)
    expect((container.querySelector('[data-asset-node]') as HTMLElement).style.opacity).toBe('')
    unmount()
    const block = marked({ needs: { ...lensNeed, blocking: true }, dimmed: false })
    expect(block.getByTestId('asset-needs').querySelector('path')?.getAttribute('fill')).toBe('var(--color-state-blocks)')
  })
  it('an Assumed value draws the round dot, its field names in its name and the node tooltip (exp-cat 04c)', () => {
    const assumed = { names: ['Energy capacity', 'Round-trip efficiency'], words: 'Assumed: Energy capacity, Round-trip efficiency' }
    const { container, getByTestId, unmount } = marked({ needs: null, dimmed: false, assumed })
    expect(getByTestId('asset-assumed').getAttribute('aria-label')).toBe(assumed.words)
    expect(getByTestId('asset-assumed').querySelector('circle')?.getAttribute('fill')).toBe('var(--color-state-assumed)')
    expect((container.querySelector('[data-asset-node]') as HTMLElement).title).toContain(assumed.words)
    unmount()
    expect(marked({ needs: null, dimmed: true }).queryByTestId('asset-assumed')).toBeNull()
  })
})

// UX 37 GO 1: a lens never hides a placed asset. Under no lens and under every
// lens, each asset still draws (SLD node, map marker), at worst dimmed.
describe('the lens never hides an asset', () => {
  const types = [
    { id: 'bess', functions: ['dispatch', 'load_flow'], only_for: [] },
    { id: 'load', functions: ['dispatch'], only_for: [] },
    { id: 'shunt', functions: [], only_for: ['load_flow'] },
  ]
  const assets = types.map(t => ({ ...BESS, id: `asset-StorageUnit:${t.id}`, name: t.id, typeId: t.id }))
  it.each(['all', 'dispatch', 'load_flow', 'adequacy'])('lens %s', lens => {
    const byAsset = new Map(types.map(t => [`StorageUnit:${t.id}`, { needs: null, dimmed: lensDims(t, lens) }]))
    for (const d of assets) {
      const { container, unmount } = render(
        <ReactFlowProvider>
          <CanvasMarksContext.Provider value={{ byAsset, lensName: lens, shown: {} }}>
            <AssetNode {...({ id: d.id, data: d, selected: false } as unknown as NodeProps)} />
          </CanvasMarksContext.Provider>
        </ReactFlowProvider>,
      )
      const el = container.querySelector('[data-asset-node]') as HTMLElement
      expect(el).not.toBeNull()
      expect(Number(el.style.opacity || 1)).toBeGreaterThanOrEqual(LENS_DIM_OPACITY)
      unmount()
      expect(assetMarkerHtml(d.typeId, 1, '', byAsset.get(`StorageUnit:${d.typeId}`))).toContain(`data-asset-type="${d.typeId}"`)
    }
  })
})
