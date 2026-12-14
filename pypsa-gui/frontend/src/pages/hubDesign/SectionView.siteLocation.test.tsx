// DC COH 06: the site-location blocker names "Site location", and its Guided
// "Open here ›" opens the site-coordinate field itself (the site_anchor drawer), not the bus drawer over it.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { FlowSection } from '../../api/flow'
import { useUIStore } from '../../store/uiStore'
import { SITE_ANCHOR_TARGET } from '../../layout/flowNavigation'
import { SectionView } from './SectionView'

const row = {
  code: 'site_location_missing', severity: 'error' as const, source: 'validation' as const,
  blocking: true, acknowledged: false, card: null, in_scope: true,
  message: 'The site has no location: set its latitude and longitude before running.',
  target: { section: 'project' as const, panel: 'horizon', component: null, entity: null, field: 'site_anchor' },
}
const rows: Record<string, Partial<FlowSection>> = { project: { state: 'incomplete', summary: null, items: [row] } }
vi.mock('../../hooks/useProjectFlow', () => ({
  useProjectFlow: () => ({ isError: false, flow: null, section: (id: string) => rows[id] ?? null }),
}))
vi.mock('../../components/flowScope/NotInScopeGroup', () => ({ SectionNotInScope: () => null }))

afterEach(cleanup)

describe('the site-location blocker row', () => {
  it('names the input, not a bus field path', () => {
    render(<QueryClientProvider client={new QueryClient()}><SectionView id="project" /></QueryClientProvider>)
    const text = screen.getByTestId('section-item').textContent ?? ''
    expect(text).toContain('Site location')
    expect(text).not.toContain('Bus')
    expect(text).not.toContain('Longitude')
  })
  it('Guided: Open here opens the site-coordinate field, not the bus drawer', () => {
    useUIStore.setState({ uiMode: 'guided', fieldDrawer: { section: 'project', panel: 'overview', component: 'Bus', entity: 'b', field: 'x' } })
    render(<QueryClientProvider client={new QueryClient()}><SectionView id="project" /></QueryClientProvider>)
    fireEvent.click(screen.getByTestId('section-item-open'))
    const ui = useUIStore.getState()
    expect(ui.fieldDrawer).toEqual(SITE_ANCHOR_TARGET)
    expect(ui.siteAnchorRequest).toBe(true)
  })
})
