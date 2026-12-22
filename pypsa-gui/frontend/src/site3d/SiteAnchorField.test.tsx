import { AxiosError, AxiosHeaders } from 'axios'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/siteScene', async (orig) => ({
  ...(await orig<typeof import('../api/siteScene')>()),
  siteSceneApi: { getAnchor: vi.fn(), putAnchor: vi.fn() },
}))

import { siteSceneApi } from '../api/siteScene'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import SiteAnchorField, { anchorInputErrors, anchorSummary, outcomeNote } from './SiteAnchorField'

const conflict = () => {
  const headers = new AxiosHeaders()
  return new AxiosError('c', 'ERR_BAD_REQUEST', { headers }, null, { status: 409, statusText: '', headers: {}, config: { headers },
    data: { detail: { error_kind: 'revision_conflict', message: 'Site coordinates changed since you opened them: reload them and try again', current_revision: 3 } } })
}
const view = () => render(<QueryClientProvider client={new QueryClient()}><SiteAnchorField /></QueryClientProvider>)
const type = (id: string, v: string) => fireEvent.change(screen.getByTestId(id), { target: { value: v } })

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ currentProject: 'p', readOnly: false, readOnlyReason: 'writable', siteAnchorRequest: false })
  vi.mocked(siteSceneApi.getAnchor).mockResolvedValue({ version: 1, revision: 2, anchor: null })
})

describe('site coordinates', () => {
  it('Confirm is off with a visible reason while a field is empty', async () => {
    view()
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    expect((screen.getByTestId('site-anchor-confirm') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('site-anchor-confirm-reason').textContent).toBe('Enter latitude and longitude to confirm')
    type('site-anchor-lat', '47.3'); type('site-anchor-lng', '8.5')
    expect((screen.getByTestId('site-anchor-confirm') as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByTestId('site-anchor-confirm-reason')).toBeNull()
  })

  it('checks the range before sending and names a swapped pair', () => {
    expect(anchorInputErrors(8.5, 47.3)).toEqual({ lat: null, lng: null })
    expect(anchorInputErrors(120, 47).lat).toBe('Latitude must be between −90 and 90: did you swap latitude and longitude?')
    expect(anchorInputErrors(0, 0)).toEqual({ lat: null, lng: null })     // confirmed (0, 0) is valid
    expect(anchorInputErrors(NaN, 200).lng).toBe('Longitude: enter a number between −180 and 180')
  })

  it('summarises the stored anchor', () => {
    expect(anchorSummary(undefined)).toBe('Not set')
    expect(anchorSummary({ version: 1, revision: 1, anchor: { lat: 47.3769, lng: 8.5417, source: 'manual', confirmed: true } }))
      .toBe('47.3769, 8.5417 · confirmed')
  })

  it('confirms with the revision it read (compare-and-swap)', async () => {
    vi.mocked(siteSceneApi.putAnchor).mockResolvedValue({ version: 1, revision: 3, anchor: { lat: 47.3, lng: 8.5, source: 'manual', confirmed: true } })
    view()
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    type('site-anchor-lat', '47.3'); type('site-anchor-lng', '8.5')
    fireEvent.click(screen.getByTestId('site-anchor-confirm'))
    await waitFor(() => expect(siteSceneApi.putAnchor).toHaveBeenCalledWith('p', { lat: 47.3, lng: 8.5, source: 'manual', confirmed: true }, 2))
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('47.3, 8.5 · confirmed'))
  })

  it('re-reads the bus table when confirming placed buses (DC COH 06)', async () => {
    vi.mocked(siteSceneApi.putAnchor).mockResolvedValue({ version: 1, revision: 3,
      anchor: { lat: 47.3, lng: 8.5, source: 'manual', confirmed: true },
      site_location: { anchor: 'saved', buses: 'placed', ambient: 'not_applicable' } })
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries')
    render(<QueryClientProvider client={qc}><SiteAnchorField /></QueryClientProvider>)
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    type('site-anchor-lat', '47.3'); type('site-anchor-lng', '8.5')
    fireEvent.click(screen.getByTestId('site-anchor-confirm'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: nk('p', 'buses') }))
  })

  it('shows the derived time zone and names a part that failed (DC COH 06)', async () => {
    vi.mocked(siteSceneApi.putAnchor).mockResolvedValue({ version: 1, revision: 3,
      anchor: { lat: 47.3, lng: 8.5, source: 'manual', confirmed: true, timezone: 'Europe/Zurich' },
      site_location: { anchor: 'saved', buses: 'failed', ambient: 'not_applicable', timezone: 'set' } })
    view()
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    type('site-anchor-lat', '47.3'); type('site-anchor-lng', '8.5')
    fireEvent.click(screen.getByTestId('site-anchor-confirm'))
    await waitFor(() => expect(screen.getByTestId('site-anchor-note').textContent).toContain('Placing the buses failed.'))
    expect(screen.getByText('Placing the buses failed.').className).toContain('text-warn')
    type('site-anchor-lat', '48')
    expect(screen.queryByTestId('site-anchor-note')).toBeNull()
    expect(screen.getByTestId('site-anchor-timezone').textContent).toContain('Europe/Zurich')
  })

  it('stale, newer anchor confirmed: a muted note, no action asked', () => {
    const stale = { anchor: 'saved', buses: 'placed', ambient: 'unchanged', timezone: 'stale' }
    const lines = outcomeNote(stale, { lat: 1, lng: 2, source: 'manual', confirmed: true })
    expect(lines.map(l => l.text)).toEqual(['Coordinates saved.', 'The location changed during this save. The time zone follows the newer location.'])
    expect(lines[1].warn).toBe(false)
    expect(outcomeNote({ ...stale, timezone: 'set' })).toEqual([])
    expect(outcomeNote({ anchor: 'saved', buses: 'placed', ambient: 'updated', critical_bus: { before_mw: 34.49, after_mw: 34.42, short_mw: 0 } }))
      .toEqual([{ text: 'Coordinates saved.', warn: false }, { text: 'The critical bus now carries the IT load with its losses: peak 34.5 MW before, 34.4 MW now. Undo restores it.', warn: false }])
    expect(outcomeNote({ anchor: 'saved', buses: 'placed', ambient: 'skipped', ambient_reason: 'a study is running on this project.' }).map(l => l.text))
      .toContain('The ambient temperature was not re-derived: a study is running on this project.')
  })

  it('stale, newer anchor not confirmed: a warning that points at Confirm coordinates', () => {
    const stale = { anchor: 'saved', buses: 'placed', ambient: 'unchanged', timezone: 'stale' }
    for (const current of [{ lat: 1, lng: 2, source: 'manual' as const, confirmed: false }, null]) {
      const lines = outcomeNote(stale, current)
      expect(lines[1].text).toBe('The location changed during this save, so the time zone was not updated. Confirm coordinates to update it.')
      expect(lines[1].warn).toBe(true)
    }
  })

  it('stale and the re-read fails: the warning, never "follows the newer location"', async () => {
    vi.mocked(siteSceneApi.putAnchor).mockResolvedValue({ version: 1, revision: 3,
      anchor: { lat: 47.3, lng: 8.5, source: 'manual', confirmed: true },
      site_location: { anchor: 'saved', buses: 'placed', ambient: 'unchanged', timezone: 'stale' } })
    view()
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    vi.mocked(siteSceneApi.getAnchor).mockRejectedValue(new Error('offline'))
    type('site-anchor-lat', '47.3'); type('site-anchor-lng', '8.5')
    fireEvent.click(screen.getByTestId('site-anchor-confirm'))
    const warn = await screen.findByText(/so the time zone was not updated\. Confirm coordinates to update it\./)
    expect(warn.className).toContain('text-warn')
    expect(screen.queryByText(/follows the newer location/)).toBeNull()
  })

  it('a refused write shows the server conflict text and Reload', async () => {
    vi.mocked(siteSceneApi.putAnchor).mockRejectedValue(conflict())
    view()
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    type('site-anchor-lat', '47.3'); type('site-anchor-lng', '8.5')
    fireEvent.click(screen.getByTestId('site-anchor-confirm'))
    const err = await screen.findByTestId('site-anchor-error')
    expect(err.textContent).toContain('Site coordinates changed since you opened them: reload them and try again')
    expect(screen.getByText('Reload')).toBeTruthy()
  })

  it('an out-of-range value is not sent', async () => {
    view()
    await waitFor(() => expect(screen.getByTestId('site-anchor-state').textContent).toBe('Not set'))
    type('site-anchor-lat', '120'); type('site-anchor-lng', '47')
    fireEvent.click(screen.getByTestId('site-anchor-confirm'))
    expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
    expect(screen.getByRole('alert').textContent).toContain('did you swap')
  })

  it('read-only: inputs disabled with the visible reason', async () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'locked-by-user' })
    view()
    expect((screen.getByTestId('site-anchor-lat') as HTMLInputElement).disabled).toBe(true)
    expect(screen.getByTestId('site-anchor-blocked').textContent).toMatch(/\w/)
  })
})
