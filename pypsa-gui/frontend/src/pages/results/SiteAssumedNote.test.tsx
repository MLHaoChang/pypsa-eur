// E4-14: the note under a reliability figure whose site side was assumed, and the click that settles it.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { networkApi } from '../../api/network'
import type { SiteAssumed } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { EditedSinceStudyBanner } from './EditedSinceStudyBanner'
import { SiteAssumedNote, siteTakenText } from './SiteAssumedNote'

// Mocked as a module: the write chokepoint takes the api functions when it loads.
vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, getBuses: vi.fn(), updateBus: vi.fn() } }
})

const ROW: SiteAssumed = {
  link: 'tie', site_bus: 'hub', grid_bus: 'grid', site_mark: 'hub', grid_mark: 'grid', site_critical: [], grid_critical: [], hub_study_differs: false,
  text: 'This figure takes “hub” as the site and “grid” as the grid side, because the link “tie” is drawn from '
    + '“grid” to “hub”. If that is wrong, the figure is wrong too.',
}

function show(rows: SiteAssumed[] | undefined, settled: string[] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidated = vi.spyOn(qc, 'invalidateQueries')
  render(<QueryClientProvider client={qc}><SiteAssumedNote rows={rows} settled={settled} /></QueryClientProvider>)
  return invalidated
}

const button = (bus: string) => screen.getByRole('button', { name: `“${bus}” is the site` })

beforeEach(() => {
  useUIStore.setState({ currentProject: 'p1', readOnly: false, readOnlyReason: undefined })
  vi.mocked(networkApi.getBuses).mockResolvedValue([
    { name: 'hub', v_nom: 110 }, { name: 'grid', v_nom: 380 }, { name: 'hall', v_nom: 20 }] as never)
  vi.mocked(networkApi.updateBus).mockResolvedValue({ name: 'hub', rescale: [] })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('SiteAssumedNote', () => {
  it('shows nothing when no side was assumed', () => {
    show(undefined)
    expect(screen.queryByTestId('site-assumed')).toBeNull()
  })

  it('says what was assumed, asks which one is the site, and says what a click changes', () => {
    show([ROW])
    expect(screen.getByText(`${ROW.text} Which one is the site?`)).toBeTruthy()
    expect(screen.getByTestId('site-assumed').textContent).toContain(
      'This marks the bus as critical. The hub study then also keeps the load on it supplied when the grid is lost.')
    expect(screen.queryByText(/The hub study takes/)).toBeNull()
  })

  it.each([['hub', 110], ['grid', 380]])('marks %s as critical and keeps the rest of the bus', async (bus, v_nom) => {
    const invalidated = show([ROW])
    await userEvent.click(button(bus))
    await waitFor(() => expect(networkApi.updateBus).toHaveBeenCalledWith(bus, { name: bus, v_nom, eh_critical: true }))
    await waitFor(() => expect(invalidated).toHaveBeenCalledWith({ queryKey: ['results', 'p1'] }))
    expect(button('hub')).toHaveProperty('disabled', true)
  })

  it('marks the bus that carries the load, and names it', async () => {
    show([{ ...ROW, site_mark: 'hall' }])
    expect(screen.getByText(/For “hub” it marks “hall”, the bus with the largest load on that side\./)).toBeTruthy()
    await userEvent.click(button('hub'))
    await waitFor(() => expect(networkApi.updateBus).toHaveBeenCalledWith('hall', expect.objectContaining({ eh_critical: true })))
  })

  it('warns when the hub study takes the other side', () => {
    show([{ ...ROW, hub_study_differs: true }])
    expect(screen.getByText('The hub study takes “grid” as the site.').className).toContain('text-warn')
  })

  it('shows a refused write and lets the user try again', async () => {
    vi.mocked(networkApi.updateBus).mockRejectedValue(new Error('no room'))
    show([ROW])
    await userEvent.click(button('hub'))
    expect((await screen.findByRole('alert')).textContent).toContain('no room')
    expect(button('hub')).toHaveProperty('disabled', false)
  })

  it('offers no second mark once a bus is marked, and still asks about a link it does not settle', () => {
    show([ROW, { ...ROW, link: 'tie2', site_bus: 'mill', site_mark: 'mill', text: 'Other.' }], ['tie'])
    expect(screen.getByText('Other. Which one is the site?')).toBeTruthy()
    expect(screen.getAllByRole('button')).toHaveLength(2)
    cleanup()
    show([ROW], ['tie'])
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText(`${ROW.text} Only one side has a critical bus now: run again to use it.`)).toBeTruthy()
  })

  it('with a critical bus on both sides it names them and offers no mark', () => {
    const both = { ...ROW, site_critical: ['hub'], grid_critical: ['grid', 't1', 't2', 't3', 't4', 't5', 't6'] }
    show([both])
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.queryByText(/Which one is the site/)).toBeNull()
    expect(screen.getByText('Critical buses on the “hub” side: “hub”. On the “grid” side: '
      + '“grid”, “t1”, “t2”, “t3”, “t4” and 2 more. Take the critical mark off the buses on the side that is not the '
      + 'site, then run again.')).toBeTruthy()
    cleanup()
    show([both], ['tie'])
    expect(screen.queryByText(/Take the critical mark off/)).toBeNull()
    expect(screen.getByText(/run again to use it/)).toBeTruthy()
  })

  it('a viewer cannot click', () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' })
    show([ROW])
    expect(button('hub')).toHaveProperty('disabled', true)
  })

  it('shows five links at most and counts the rest', () => {
    show(Array.from({ length: 7 }, (_, i) => ({ ...ROW, link: `tie${i}` })))
    expect(screen.getAllByText(/Which one is the site/)).toHaveLength(5)
    expect(screen.getByText('and 2 more links like these')).toBeTruthy()
  })
})

it('the verdict line names each bus taken as the site once', () => {
  expect(siteTakenText(undefined)).toBe('')
  expect(siteTakenText([ROW, { ...ROW, link: 'tie2' }])).toBe(', with “hub” taken as the site')
})

it('the out-of-date line names the edit', () => {
  render(<EditedSinceStudyBanner edited marksChanged testId="b" />)
  expect(screen.getByTestId('b').textContent).toContain('Since then, the critical buses have changed.')
})
