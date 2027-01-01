import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ExampleSiteNotice from './ExampleSiteNotice'
import { siteSceneApi } from '../api/siteScene'
import { networkApi } from '../api/network'
import { useUIStore } from '../store/uiStore'

const record = { place: 'Frankfurt-Griesheim', buses: { grid: [8.5, 50.1] as [number, number] } }

function show(source: 'example' | 'manual' | null, bus: [number, number]) {
  vi.spyOn(siteSceneApi, 'getAnchor').mockResolvedValue({
    version: 1, revision: 2, example: record,
    anchor: source ? { lat: 36, lng: 27, source, confirmed: true } : null,
  })
  const buses = vi.spyOn(networkApi, 'getBuses').mockResolvedValue([{ name: 'hall', x: bus[0], y: bus[1] }] as never)
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ExampleSiteNotice /></QueryClientProvider>)
  return buses
}

beforeEach(() => useUIStore.setState({ currentProject: 'dc' }))
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('ExampleSiteNotice', () => {
  it('marks a new project', async () => {
    show('example', [8.5, 50.1])
    expect(await screen.findByText('Example location: Frankfurt-Griesheim, not your site.')).toBeTruthy()
  })

  it.each([null, 'manual' as const])('stays while a bus still stands at the example place (source %s)', async source => {
    show(source, [8.5, 50.1])
    expect(await screen.findByText('The layout is still at the example location: Frankfurt-Griesheim.')).toBeTruthy()
  })

  it('goes once no bus stands there', async () => {
    const buses = show('manual', [27, 36])
    await vi.waitFor(() => expect(buses).toHaveBeenCalled())
    await Promise.resolve()
    expect(screen.queryByTestId('example-site-notice')).toBeNull()
  })
})
