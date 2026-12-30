// The empty site's notice: what it may say while the buses are unread, and
// when adding the equipment does not reach the server.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import { QueryClient, QueryClientProvider, type UseQueryResult } from '@tanstack/react-query'
import type { Bus } from '../api/types'
import type { Site } from '../site3d/types'

const flush = vi.hoisted(() => vi.fn())
const upsert = vi.hoisted(() => vi.fn())
vi.mock('../site3d/sitesStore', () => ({
  flushPendingSitesToServer: flush,
  useSitesStore: Object.assign((f: (s: unknown) => unknown) => f({ docFor: () => ({ version: 1, sites: [] }) }),
    { getState: () => ({ upsertSite: upsert }) }),
}))
vi.mock('../site3d/sceneActions', () => ({ sceneKey: () => ['scene'] }))

import SiteEmptyNotice, { useSiteFill } from './SiteEmptyNotice'
import { useUIStore } from '../store/uiStore'

const site = { id: 's', name: 'S', buses: [] as string[], origin: { lng: 8, lat: 50 },
  boundary: [[7.999, 49.999], [8.001, 49.999], [8.001, 50.001], [7.999, 50.001]] } as unknown as Site
const read = (data?: Partial<Bus>[], isError = false) =>
  ({ data, isError, refetch: vi.fn() }) as unknown as UseQueryResult<Bus[]>
const view = (q: UseQueryResult<Bus[]>) =>
  render(<QueryClientProvider client={new QueryClient()}><SiteEmptyNotice site={site} query={q} /></QueryClientProvider>)

describe('SiteEmptyNotice', () => {
  beforeEach(() => {
    cleanup(); flush.mockReset(); upsert.mockReset()
    useSiteFill.setState({ adding: null, failed: null })
    useUIStore.setState({ currentProject: 'p', readOnly: false, readOnlyReason: 'writable' })
  })

  it('claims nothing about the buses until they are read', () => {
    view(read())
    expect(screen.getByRole('status').textContent).toContain('Reading the project’s buses')
    expect(screen.getByRole('status').textContent).not.toContain('No bus')
    cleanup()
    view(read(undefined, true))
    expect(screen.getByRole('status').textContent).toContain('could not be read')
    expect(screen.getByRole('status').textContent).not.toContain('No bus')
  })

  it('adds the inside buses to the site and changes nothing else', async () => {
    flush.mockResolvedValue({ status: 'server', sites: 1 })
    view(read([{ name: 'a', x: 8, y: 50 }, { name: 'far', x: 9, y: 50 }]))
    fireEvent.click(screen.getByRole('button', { name: 'Add the equipment' }))
    await waitFor(() => expect(useSiteFill.getState().adding).toBeNull())
    expect(upsert.mock.calls).toEqual([['p', { ...site, buses: ['a'] }]])
  })

  it('is off in a read-only project, with the reason in words', () => {
    useUIStore.setState({ readOnly: true, readOnlyReason: 'viewer' })
    view(read([{ name: 'a', x: 8, y: 50 }]))
    expect(screen.getByRole('button', { name: 'Add the equipment' })).toHaveProperty('disabled', true)
    expect(screen.getByRole('status').textContent?.length).toBeGreaterThan(80)
  })

  it('offers no add button without a bus inside the boundary', () => {
    view(read([{ name: 'far', x: 9, y: 50 }]))
    expect(screen.queryByRole('button', { name: 'Add the equipment' })).toBeNull()
  })

  it('keeps the site empty and says so when the write does not reach the server', async () => {
    flush.mockResolvedValue({ status: 'local', sites: 1 })
    view(read([{ name: 'a', x: 8, y: 50 }]))
    fireEvent.click(screen.getByRole('button', { name: 'Add the equipment' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('was not added'))
    expect(upsert).toHaveBeenLastCalledWith('p', site)
  })
})
