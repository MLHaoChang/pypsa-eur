import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render as rtlRender, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { useUIStore } from '../store/uiStore'
import { FieldDrawer } from './FieldDrawer'
import { FlowReturnButton } from '../layout/FlowReturnButton'
import { openFlowTargetInPlace, returnToOrigin } from '../layout/flowNavigation'
import { useGuideStore } from '../catalogue/guideStore'
import * as catalogueApi from '../catalogue/api'
import { CATALOGUE } from '../catalogue/guideFixture'

const render = (ui: ReactElement) => rtlRender(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

const target = { section: 'connection', panel: null, component: 'Link', entity: 'grid_import', field: 'p_nom' } as const

beforeEach(() => useUIStore.setState({ fieldDrawer: null, uiMode: 'guided', selectedComponent: null, activeSlidePanel: null }))

describe('FieldDrawer', () => {
  it('renders nothing until an item opens a field', () => {
    render(<FieldDrawer>{() => <p>editor</p>}</FieldDrawer>)
    expect(screen.queryByTestId('field-drawer')).toBeNull()
  })

  it('opens a component target in place, names it in words, and closes', () => {
    render(<FieldDrawer>{t => <p>editor for {t.entity}</p>}</FieldDrawer>)
    act(() => openFlowTargetInPlace(target))
    expect(screen.getByTestId('field-drawer').textContent).toContain("Connection & grid › Link “grid_import” › Capacity")
    expect(screen.getByText('editor for grid_import')).toBeTruthy()
    expect(useUIStore.getState().uiMode).toBe('guided')
    // The item's section stays active, not the Link class's own (Assets).
    expect(useUIStore.getState().activeSection).toBe('connection')
    fireEvent.click(screen.getByTestId('field-drawer-close'))
    expect(screen.queryByTestId('field-drawer')).toBeNull()
  })

  it('"Also in Expert ›" focuses the field once the cold Expert form has drawn it', async () => {
    render(<FieldDrawer>{() => <p>editor</p>}</FieldDrawer>)
    act(() => openFlowTargetInPlace(target))
    HTMLElement.prototype.scrollIntoView = () => {}
    fireEvent.click(screen.getByTestId('field-drawer-expert'))
    // The form arrives after the click, as a freshly opened edit form does.
    const wrap = document.createElement('div')
    wrap.dataset.field = 'p_nom'
    wrap.innerHTML = '<input id="late-p-nom" />'
    document.body.appendChild(wrap)
    await waitFor(() => expect(document.activeElement?.id).toBe('late-p-nom'))
    wrap.remove()
  })

  it('"Also in Expert ›" opens the same asset in Expert on click, and Back returns to the drawer', () => {
    render(<FieldDrawer>{() => <p>editor</p>}</FieldDrawer>)
    act(() => openFlowTargetInPlace(target))
    // Guided never switches on its own: only the click does.
    expect(useUIStore.getState().uiMode).toBe('guided')
    expect(screen.getByTestId('field-drawer-expert').textContent).toBe('Also in Expert ›')
    fireEvent.click(screen.getByTestId('field-drawer-expert'))
    expect(useUIStore.getState().uiMode).toBe('expert')
    expect(useUIStore.getState().activeSection).toBe('connection')
    expect(useUIStore.getState().selectedComponent).toEqual({ type: 'Link', name: 'grid_import' })
    expect(useUIStore.getState().fieldDrawer).toBeNull()
    expect(useUIStore.getState().flowReturn?.label).toBe("Connection & grid › Link “grid_import” › Capacity")
    act(() => returnToOrigin())
    expect(useUIStore.getState().uiMode).toBe('guided')
    expect(useUIStore.getState().fieldDrawer).toMatchObject(target)
  })

  it('"Also in Expert ›" keeps the Back pill once the cold Expert view has settled (template-e2e 38)', async () => {
    render(<><FieldDrawer>{() => <p>editor</p>}</FieldDrawer><FlowReturnButton /></>)
    act(() => openFlowTargetInPlace(target))
    fireEvent.click(screen.getByTestId('field-drawer-expert'))
    await new Promise(r => setTimeout(r, 100))
    expect(screen.getByTestId('flow-return').textContent).toContain('Back to Connection & grid')
  })

  it('"Also in Expert ›" opens the edit form at the field, for any asset class', () => {
    render(<FieldDrawer>{() => <p>editor</p>}</FieldDrawer>)
    const gen = { section: 'assets', panel: null, component: 'Generator', entity: 'genset', field: 'committable' } as const
    act(() => openFlowTargetInPlace(gen))
    // The title wraps rather than cutting a long plain name off.
    expect(screen.getByTestId('field-drawer-title').className).not.toContain('truncate')
    fireEvent.click(screen.getByTestId('field-drawer-expert'))
    expect(useUIStore.getState().propertiesEditRequest).toMatchObject({ type: 'Generator', name: 'genset', field: 'committable' })
  })

  it('a target with no field opens its section in Expert (the only way to reach it)', () => {
    openFlowTargetInPlace({ section: 'loads', panel: null, component: null, entity: null, field: null })
    expect(useUIStore.getState().uiMode).toBe('expert')
    expect(useUIStore.getState().fieldDrawer).toBeNull()
  })
})

describe('FieldDrawer — the Parameter guide inside it (expert-catalogue §6.1)', () => {
  beforeEach(() => {
    vi.spyOn(catalogueApi, 'fetchCatalogue').mockResolvedValue(CATALOGUE)
    useGuideStore.setState({ view: null, history: [], opener: null })
  })
  afterEach(() => { vi.restoreAllMocks(); useGuideStore.setState({ view: null, history: [], opener: null }) })

  it('no "Open on" for the field the drawer is already on; another field of the same asset keeps it', async () => {
    const gen = { section: 'assets', panel: null, component: 'Generator', entity: 'PV roof', field: 'p_nom' } as const
    render(<FieldDrawer>{() => <input aria-label="Capacity input" />}</FieldDrawer>)
    act(() => openFlowTargetInPlace(gen))
    act(() => useGuideStore.getState().openGuide('generator.capacity'))
    await screen.findByTestId('guide-entry')
    expect(screen.queryByTestId('guide-open-on')).toBeNull()
    expect(screen.queryByTestId('guide-choose-asset')).toBeNull()
    act(() => useGuideStore.getState().openGuide('generator.max'))
    expect(await screen.findByRole('button', { name: 'Open on PV roof ›' })).toBeTruthy()
  })

  it('replaces the body with the guide and "Back to <field>", keeping the form and its unsaved input', async () => {
    render(<FieldDrawer>{() => <input aria-label="Capacity input" defaultValue="2.4" />}</FieldDrawer>)
    act(() => openFlowTargetInPlace(target))
    const input = screen.getByLabelText('Capacity input') as HTMLInputElement
    fireEvent.change(input, { target: { value: '7' } })
    input.focus()
    act(() => useGuideStore.getState().openGuide('generator.capacity'))
    expect(await screen.findByTestId('guide-entry')).toBeTruthy()
    // Hidden, not unmounted: one drawer, no second layer.
    expect(input.isConnected).toBe(true)
    expect(input.closest('[hidden]')).not.toBeNull()
    expect(screen.getAllByTestId('field-drawer')).toHaveLength(1)
    const back = screen.getByRole('button', { name: 'Back to Capacity' })
    expect(screen.getByTestId('guide-panel').querySelector('button')).toBe(back)
    fireEvent.click(back)
    expect(useGuideStore.getState().view).toBeNull()
    expect(input.closest('[hidden]')).toBeNull()
    expect((screen.getByLabelText('Capacity input') as HTMLInputElement).value).toBe('7')
    // Focus returns to the field it was opened from.
    await waitFor(() => expect(document.activeElement).toBe(input))
  })

  it('Esc closes the guide first and leaves the field drawer open', async () => {
    render(<FieldDrawer>{() => <p>editor</p>}</FieldDrawer>)
    act(() => openFlowTargetInPlace(target))
    act(() => useGuideStore.getState().openGuide('generator.capacity'))
    await screen.findByTestId('guide-entry')
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(useGuideStore.getState().view).toBeNull()
    expect(useUIStore.getState().fieldDrawer).not.toBeNull()
    expect(screen.getByText('editor')).toBeTruthy()
  })
})
