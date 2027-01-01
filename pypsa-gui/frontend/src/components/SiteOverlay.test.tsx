import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import SiteOverlay from './SiteOverlay'
import { useUIStore } from '../store/uiStore'
import type { Site } from '../site3d/types'
import { confirmToast } from '../utils/toasts'

// `<Toaster/>` lives in App.tsx, so a confirmToast never renders under this
// harness — the assertion is on the call (as BottomPanel.test does).
vi.mock('../utils/toasts', () => ({ confirmToast: vi.fn() }))

const site: Site = { id: 'a', name: 'Campus', buses: ['B1'], boundary: [[0, 0], [0.01, 0], [0.01, 0.01]], origin: { lng: 0.005, lat: 0.003 }, placements: {} }
const fit = { landM2: 178_000, plotM2: 113_000, over: true, awayM2: 0, outside: ['Generator:PV field'] }

beforeEach(() => { useUIStore.setState({ readOnly: false, readOnlyReason: 'writable', siteSizing: 'installed' }) })

describe('SiteOverlay', () => {
  it('shows the fit check in red when over, the outside count, and enables Arrange / Reset', () => {
    const onArrange = vi.fn(), onReset = vi.fn()
    render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={5} fit={fit} unplacedMembers={[]} selectedPlacedKey="Generator:PV field" canArrange onArrange={onArrange} onResetPlacement={onReset} />)
    expect(screen.getByTestId('fit-status').textContent).toBe('land 17.8 ha · plot 11.3 ha · does not fit')
    expect(screen.getByTestId('fit-status').className).toContain('text-accent')
    expect(screen.getByText('· 1 outside')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Arrange' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reset placement' }))
    expect(onArrange).toHaveBeenCalledTimes(1)
    expect(onReset).toHaveBeenCalledTimes(1)
  })

  it('says in words when the library drew a component generically, and nothing when every type is specific (S4)', () => {
    const base = { sites: [site], site, onPickSite: () => {}, assetCount: 1, fit: { ...fit, over: false, outside: [] }, unplacedMembers: [], selectedPlacedKey: null, canArrange: true, onArrange: () => {}, onResetPlacement: () => {} }
    const { rerender } = render(<SiteOverlay {...base} libraryGaps="'tidal' Generator drawn as a generic block" />)
    expect(screen.getByTestId('library-gaps').textContent).toContain("'tidal' Generator drawn as a generic block")
    expect(screen.getByTestId('library-gaps').title).toMatch(/library/)
    rerender(<SiteOverlay {...base} libraryGaps={null} />)
    expect(screen.queryByTestId('library-gaps')).toBeNull()
  })

  it('Snapshot captures on click, is absent without a project to store to, and disabled read-only (S5)', () => {
    const base = { sites: [site], site, onPickSite: () => {}, assetCount: 1, fit: { ...fit, over: false, outside: [] }, unplacedMembers: [], selectedPlacedKey: null, canArrange: true, onArrange: () => {}, onResetPlacement: () => {} }
    const onSnapshot = vi.fn()
    const { rerender } = render(<SiteOverlay {...base} onSnapshot={onSnapshot} />)
    fireEvent.click(screen.getByTestId('site-snapshot'))
    expect(onSnapshot).toHaveBeenCalledTimes(1)
    rerender(<SiteOverlay {...base} />)
    expect(screen.queryByTestId('site-snapshot')).toBeNull()
    useUIStore.setState({ readOnly: true, readOnlyReason: 'solving' })
    rerender(<SiteOverlay {...base} onSnapshot={onSnapshot} />)
    expect((screen.getByTestId('site-snapshot') as HTMLButtonElement).disabled).toBe(true)
  })

  it('Walk toggles the first-person mode, reads as pressed while walking, and is offered read-only too (S5)', () => {
    const base = { sites: [site], site, onPickSite: () => {}, assetCount: 1, fit: { ...fit, over: false, outside: [] }, unplacedMembers: [], selectedPlacedKey: null, canArrange: true, onArrange: () => {}, onResetPlacement: () => {} }
    const onToggleWalk = vi.fn()
    const { rerender } = render(<SiteOverlay {...base} onToggleWalk={onToggleWalk} />)
    const btn = screen.getByTestId('site-walk') as HTMLButtonElement
    expect(btn.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(btn)
    expect(onToggleWalk).toHaveBeenCalledTimes(1)
    useUIStore.setState({ readOnly: true, readOnlyReason: 'solving' })
    rerender(<SiteOverlay {...base} onToggleWalk={onToggleWalk} walking />)
    expect((screen.getByTestId('site-walk') as HTMLButtonElement).disabled).toBe(false)
    expect(screen.getByTestId('site-walk').getAttribute('aria-pressed')).toBe('true')
    rerender(<SiteOverlay {...base} />)
    expect(screen.queryByTestId('site-walk')).toBeNull()
  })

  it('Reset is disabled without a placed selection', () => {
    render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={1} fit={{ ...fit, over: false, outside: [] }} unplacedMembers={['B2']} selectedPlacedKey={null} canArrange onArrange={() => {}} onResetPlacement={() => {}} />)
    expect((screen.getByRole('button', { name: 'Reset placement' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/1 member bus not placed/)).toBeTruthy()
  })

  it('read-only disables Arrange and Reset with the reason as their title, and nothing fires', () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'locked-by-user' })
    const onArrange = vi.fn()
    render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={1} fit={fit} unplacedMembers={[]} selectedPlacedKey="x" canArrange onArrange={onArrange} onResetPlacement={() => {}} />)
    const arrange = screen.getByRole('button', { name: 'Arrange' }) as HTMLButtonElement
    expect(arrange.disabled).toBe(true)
    expect(arrange.title.length).toBeGreaterThan(0)
    expect(arrange.title).not.toContain('packed position')
    fireEvent.click(arrange)
    expect(onArrange).not.toHaveBeenCalled()
  })

  it('picking a site reports its id', () => {
    const other: Site = { ...site, id: 'b', name: 'Other' }
    const onPick = vi.fn()
    render(<SiteOverlay sites={[site, other]} site={site} onPickSite={onPick} assetCount={0} fit={{ ...fit, over: false, outside: [] }} unplacedMembers={[]} selectedPlacedKey={null} canArrange onArrange={() => {}} onResetPlacement={() => {}} />)
    fireEvent.change(screen.getByRole('combobox', { name: 'Site' }), { target: { value: 'b' } })
    expect(onPick).toHaveBeenCalledWith('b')
  })
})

describe('SiteOverlay — Arrange all (S2)', () => {
  beforeEach(() => { vi.mocked(confirmToast).mockReset() })
  it('is offered only when the canvas provides it, asks first naming the moved positions, and runs on confirm', () => {
    const onArrangeAll = vi.fn()
    const { unmount } = render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={1} fit={fit} unplacedMembers={[]} selectedPlacedKey={null} canArrange onArrange={() => {}} onResetPlacement={() => {}} />)
    expect(screen.queryByRole('button', { name: 'Arrange all' })).toBeNull()
    unmount()
    render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={1} fit={fit} unplacedMembers={[]} selectedPlacedKey={null} canArrange onArrange={() => {}} onArrangeAll={onArrangeAll} placedCount={3} onResetPlacement={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Arrange all' }))
    expect(onArrangeAll).not.toHaveBeenCalled()
    expect(confirmToast).toHaveBeenCalledTimes(1)
    const [message, onConfirm, opts] = vi.mocked(confirmToast).mock.calls[0]
    expect(message).toMatch(/3 positions you moved/)
    expect(opts).toMatchObject({ confirmLabel: 'Arrange all', danger: true })
    onConfirm()
    expect(onArrangeAll).toHaveBeenCalledTimes(1)
  })
  it('is disabled while read-only and while the network loads', () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'locked-by-user' })
    render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={1} fit={fit} unplacedMembers={[]} selectedPlacedKey={null} canArrange onArrange={() => {}} onArrangeAll={() => {}} onResetPlacement={() => {}} />)
    const b = screen.getByRole('button', { name: 'Arrange all' }) as HTMLButtonElement
    expect(b.disabled).toBe(true)
    fireEvent.click(b)
    expect(confirmToast).not.toHaveBeenCalled()
  })
})

describe('SiteOverlay — Arrange while loading', () => {
  it('is disabled until every component list has loaded', () => {
    render(<SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={0} fit={{ ...fit, over: false, outside: [] }} unplacedMembers={[]} selectedPlacedKey={null} canArrange={false} onArrange={() => {}} onResetPlacement={() => {}} />)
    const b = screen.getByRole('button', { name: 'Arrange' }) as HTMLButtonElement
    expect(b.disabled).toBe(true)
    expect(b.title).toMatch(/load/)
  })

  describe('Sized: as built / optimised (spec E6)', () => {
    const renderWith = (dispatchFresh: boolean) => render(
      <SiteOverlay sites={[site]} site={site} onPickSite={() => {}} assetCount={1} fit={{ ...fit, over: false, outside: [] }} unplacedMembers={[]} selectedPlacedKey={null} canArrange onArrange={() => {}} onResetPlacement={() => {}} dispatchFresh={dispatchFresh} />,
    )
    it('is shown only while dispatch is fresh', () => {
      const { unmount } = renderWith(false)
      expect(screen.queryByRole('button', { name: /optimised/i })).toBeNull()
      unmount()
      renderWith(true)
      expect(screen.getByRole('button', { name: /optimised/i })).toBeTruthy()
    })
    it('toggling sets siteSizing, and the fit line says "(optimised)" in optimised mode', () => {
      renderWith(true)
      const optimised = screen.getByRole('button', { name: /optimised/i })
      expect(optimised.getAttribute('aria-pressed')).toBe('false')
      expect(screen.getByTestId('fit-status').textContent).not.toContain('(optimised)')
      fireEvent.click(optimised)
      expect(useUIStore.getState().siteSizing).toBe('optimised')
      expect(screen.getByRole('button', { name: /optimised/i }).getAttribute('aria-pressed')).toBe('true')
      expect(screen.getByTestId('fit-status').textContent).toContain('(optimised)')
      fireEvent.click(screen.getByRole('button', { name: /as built/i }))
      expect(useUIStore.getState().siteSizing).toBe('installed')
    })
    it('a stale dispatch hides the switch and drops "(optimised)" although siteSizing is still optimised', () => {
      useUIStore.setState({ siteSizing: 'optimised' })
      renderWith(false)
      expect(screen.getByTestId('fit-status').textContent).not.toContain('(optimised)')
      expect(useUIStore.getState().siteSizing).toBe('optimised')
    })
    it('stays enabled when read-only (it changes the view, not the network)', () => {
      useUIStore.setState({ readOnly: true, readOnlyReason: 'locked-by-user' })
      renderWith(true)
      const optimised = screen.getByRole('button', { name: /optimised/i }) as HTMLButtonElement
      expect(optimised.disabled).toBe(false)
      fireEvent.click(optimised)
      expect(useUIStore.getState().siteSizing).toBe('optimised')
    })
  })
  it('Export for Blender: enabled with a revision, visible reason when there is no 3D scene, busy while exporting, offered read-only (SC-04)', () => {
    const base = { sites: [site], site, onPickSite: () => {}, assetCount: 1, fit: { ...fit, over: false, outside: [] }, unplacedMembers: [], selectedPlacedKey: null, canArrange: true, onArrange: () => {}, onResetPlacement: () => {}, onSnapshot: () => {} }
    const onExport = vi.fn()
    const { rerender } = render(<SiteOverlay {...base} sceneExport={{ available: true, reason: null, revision: 4, busy: false, onExport }} />)
    const btn = () => screen.getByTestId('site-export-blender') as HTMLButtonElement
    // Directly after Snapshot in the strip.
    expect(screen.getByTestId('site-snapshot').nextElementSibling).toBe(btn())
    expect(btn().textContent).toBe('Export for Blender')
    expect(btn().title).toContain('revision 4')
    expect(btn().title).toContain('3D model file (GLB) and a manifest')
    expect(btn().title).toMatch(/snapshot.*not a certified model.*No photos/)
    expect(screen.queryByTestId('site-export-reason')).toBeNull()
    fireEvent.click(btn())
    expect(onExport).toHaveBeenCalledTimes(1)

    rerender(<SiteOverlay {...base} sceneExport={{ available: false, reason: 'Generate the 3D buildings first (Generate tab): only a 3D site can be exported', revision: null, busy: false, onExport }} />)
    expect(btn().disabled).toBe(true)
    expect(screen.getByTestId('site-export-reason').textContent).toBe('Generate the 3D buildings first (Generate tab): only a 3D site can be exported')
    expect(btn().title).toBe(screen.getByTestId('site-export-reason').textContent)

    rerender(<SiteOverlay {...base} sceneExport={{ available: true, reason: null, revision: 4, busy: true, onExport }} />)
    expect(btn().textContent).toBe('Exporting…')
    expect(btn().disabled).toBe(true)

    useUIStore.setState({ readOnly: true, readOnlyReason: 'solving' })
    rerender(<SiteOverlay {...base} sceneExport={{ available: true, reason: null, revision: 4, busy: false, onExport }} />)
    expect(btn().disabled).toBe(false)

    rerender(<SiteOverlay {...base} />)
    expect(screen.queryByTestId('site-export-blender')).toBeNull()
  })

  it('offers the period slider with a year readout and the hidden-count line, and only with two periods', () => {
    const base = { sites: [site], site, onPickSite: () => {}, assetCount: 1, fit: { ...fit, over: false, outside: [] }, unplacedMembers: [], selectedPlacedKey: null, canArrange: false, onArrange: () => {}, onArrangeAll: () => {}, onResetPlacement: () => {} }
    const onChange = vi.fn()
    const { rerender } = render(<SiteOverlay {...base} periods={{ years: [0, 2027, 2030], value: 2027, hidden: 2, onChange }} />)
    const slider = screen.getByTestId('period-slider') as HTMLInputElement
    expect(slider.getAttribute('aria-valuetext')).toBe('2027')
    expect(screen.getByText('· Built by: 2027')).toBeTruthy()
    expect(screen.getByTestId('period-hidden').textContent).toContain('2 assets built after 2027 are hidden')
    fireEvent.change(slider, { target: { value: '0' } })
    expect(onChange).toHaveBeenCalledWith(0)
    rerender(<SiteOverlay {...base} periods={{ years: [0, 2027, 2030], value: 0, hidden: 1, onChange }} />)
    expect(screen.getByText('· Built by: Existing')).toBeTruthy()
    expect(screen.getByTestId('period-hidden').textContent).toContain('1 asset built after the existing plant is hidden')
    rerender(<SiteOverlay {...base} periods={{ years: [0, 2027, 2030], value: 2030, hidden: 0, onChange }} />)
    expect(screen.queryByTestId('period-hidden')).toBeNull()
    rerender(<SiteOverlay {...base} periods={{ years: [0], value: 0, hidden: 0, onChange }} />)
    expect(screen.queryByTestId('period-slider')).toBeNull()
  })
})
