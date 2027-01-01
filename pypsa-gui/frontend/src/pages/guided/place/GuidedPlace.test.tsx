// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { AxiosError, AxiosHeaders } from 'axios'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { campusApi } from '../../../api/campusElectrical'
import { getProjectFlow, type ProjectFlow } from '../../../api/flow'
import { networkApi } from '../../../api/network'
import { profilesApi } from '../../../api/profiles'
import { geocodeApi } from '../../../api/geocode'
import { siteSceneApi, type SiteAnchorDoc } from '../../../api/siteScene'
import { GuidedPlace, type GuidedPlaceProps } from './GuidedPlace'
import { useSitesStore } from '../../../site3d/sitesStore'
import { useUIStore } from '../../../store/uiStore'

vi.mock('../../../api/siteScene', async original => ({
  ...await original<typeof import('../../../api/siteScene')>(),
  siteSceneApi: { getAnchor: vi.fn(), putAnchor: vi.fn() },
}))
vi.mock('../../../api/geocode', () => ({
  geocodeApi: { status: vi.fn(), search: vi.fn() },
}))

vi.mock('../../../api/campusElectrical', async original => {
  const api = await original<typeof import('../../../api/campusElectrical')>()
  return { ...api, campusApi: { ...api.campusApi, gridCodeSetting: vi.fn(), setGridCodeSetting: vi.fn(), gridCodes: vi.fn() } }
})

vi.mock('../../../api/flow', async original => ({
  ...await original<typeof import('../../../api/flow')>(), getProjectFlow: vi.fn(),
}))
vi.mock('../../../api/profiles', async original => {
  const api = await original<typeof import('../../../api/profiles')>()
  return { ...api, profilesApi: { ...api.profilesApi, weather: vi.fn(), saveWeather: vi.fn() } }
})
const weather = { source: 'synthetic', year: 2020, year_source: 'snapshots', time_basis: { value: 'Example', assumed: true } } as const
const flow = (freshness: 'stale' | 'fresh'): ProjectFlow => ({
  sections: [{ section: 'results', freshness, label: 'Results', state: null, required: false, items: [], summary: null }],
  deferred: false,
  deferred_reason: null,
  run_ready: true,
  run_blocker: null,
  run_request: { optimisation: true, study: false, loadflow: false },
  verdicts: { optimisation: { ready: true, blocker: null }, study: null },
  notes: [],
  scope: {
    version: 1, groups: [], source: 'preset', preset_id: 'Example',
    options: { capacity: [], grid: [], control: [], reliability: [], commercial: [], handoff: [] },
  },
})

const exampleCode = { id: 'example', title: 'Example code', source: 'default', missing: false, unreadable: null, process: null, trgc: false } as const

const original: SiteAnchorDoc = {
  version: 1, revision: 7, anchor: { lat: 41, lng: -112, confirmed: true, source: 'manual' },
}
const saved: SiteAnchorDoc = {
  version: 1, revision: 8, anchor: { lat: 42, lng: -112, confirmed: true, source: 'manual' },
}

function view(props: Partial<GuidedPlaceProps> = {}) {
  const next = vi.fn()
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}>
    <GuidedPlace project="Example" anchorSource="template" {...props} onNext={next} />
  </QueryClientProvider>)
  return next
}

function latitude() {
  return screen.getByLabelText(/^Latitude/i) as HTMLInputElement
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(getProjectFlow).mockResolvedValue(flow('fresh'))
  vi.mocked(profilesApi.weather).mockResolvedValue(weather)
  vi.mocked(profilesApi.saveWeather).mockResolvedValue({ ...weather, source: 'atlite', year_source: 'saved' })
  useUIStore.setState({ currentProject: 'Example', readOnly: false, readOnlyReason: 'writable', projectMismatch: null })
  vi.mocked(siteSceneApi.getAnchor).mockResolvedValue(original)
  vi.mocked(siteSceneApi.putAnchor).mockResolvedValue(saved)
  vi.mocked(campusApi.gridCodeSetting).mockResolvedValue(exampleCode)
  vi.mocked(campusApi.gridCodes).mockResolvedValue({ shipped: { example: 'Example code', other: 'Example alternative' }, published: [], drafts: [], documents: [], extraction_available: false })
  vi.mocked(geocodeApi.status).mockResolvedValue({ configured: false, setting: '' })
})

it('leaves the example provenance and server records alone when proceeding with defaults', async () => {
  const next = view()
  await waitFor(() => expect(latitude().value).toBe('41'))
  expect(screen.getAllByText('Template').length).toBeGreaterThan(0)
  fireEvent.click(screen.getByRole('button', { name: 'Use the defaults and go on' }))
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
  expect(campusApi.setGridCodeSetting).not.toHaveBeenCalled()
  expect(profilesApi.saveWeather).not.toHaveBeenCalled()
  expect(next).toHaveBeenCalledTimes(1)
  expect(geocodeApi.search).not.toHaveBeenCalled()
})

it('marks a server example as Template without a frame provider', async () => {
  vi.mocked(siteSceneApi.getAnchor).mockResolvedValue({
    ...original, anchor: { ...original.anchor!, source: 'example' },
  })
  const next = view({ anchorSource: undefined })
  await waitFor(() => expect(latitude().value).toBe('41'))
  expect(screen.getAllByText('Template')).toHaveLength(2)
  fireEvent.click(screen.getByRole('button', { name: 'Use the defaults and go on' }))
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
  expect(next).toHaveBeenCalledTimes(1)
})

it('refreshes buses and the 3D site when confirmation moves a template layout', async () => {
  const invalidate = vi.spyOn(QueryClient.prototype, 'invalidateQueries')
  const loadSites = vi.spyOn(useSitesStore.getState(), 'ensureLoaded').mockResolvedValue(undefined)
  try {
    vi.mocked(siteSceneApi.getAnchor).mockResolvedValue({
      ...original, anchor: { ...original.anchor!, source: 'example' },
    })
    vi.mocked(siteSceneApi.putAnchor).mockResolvedValue({
      ...saved, anchor: original.anchor, site_location: { anchor: 'saved', buses: 'unchanged', ambient: 'unchanged',
        example: { state: 'done', moved: ['Example bus'], site: 'moved' } },
    })
    const next = view()
    await waitFor(() => expect(latitude().value).toBe('41'))
    fireEvent.change(latitude(), { target: { value: '41.0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(next).toHaveBeenCalledTimes(1))
    expect(siteSceneApi.putAnchor).toHaveBeenCalledExactlyOnceWith('Example', original.anchor, 7)
    expect(invalidate).toHaveBeenCalledWith(expect.objectContaining({ queryKey: ['buses', 'Example'] }))
    expect(loadSites).toHaveBeenCalledExactlyOnceWith('Example', true)
  } finally {
    invalidate.mockRestore()
    loadSites.mockRestore()
  }
})

it('reconfirms the saved coordinates when buses still stand at the template location', async () => {
  const getBuses = vi.spyOn(networkApi, 'getBuses').mockResolvedValue([{
    name: 'Example bus', x: -113, y: 40, v_nom: 110, carrier: 'AC',
    country: '', unit: '', control: '', sub_network: '',
  }])
  try {
    vi.mocked(siteSceneApi.getAnchor).mockResolvedValue({
      ...original, example: { place: 'Example place', buses: { 'Example bus': [-113, 40] } },
    })
    vi.mocked(siteSceneApi.putAnchor).mockResolvedValue({ ...saved, anchor: original.anchor })
    const next = view({ anchorSource: undefined })
    await screen.findByText('The layout is still at the example location: Example place.')
    fireEvent.change(latitude(), { target: { value: '41.0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(next).toHaveBeenCalledTimes(1))
    expect(siteSceneApi.putAnchor).toHaveBeenCalledExactlyOnceWith('Example', original.anchor, 7)
  } finally {
    getBuses.mockRestore()
  }
})

it('saves the value still being typed before keyboard Next, with no map service', async () => {
  const back = vi.fn()
  const next = view({ onBack: back })
  const user = userEvent.setup()
  await waitFor(() => expect(latitude().value).toBe('41'))
  await user.click(latitude())
  await user.clear(latitude())
  await user.type(latitude(), '42')
  let resolve!: (value: SiteAnchorDoc) => void
  vi.mocked(siteSceneApi.putAnchor).mockImplementationOnce(() => new Promise(r => { resolve = r }))
  const nextButton = screen.getByRole('button', { name: 'Next' })
  while (document.activeElement !== nextButton) {
    await user.tab()
    if (document.activeElement === document.body) throw new Error('Next is outside the tab order')
  }
  await user.keyboard('{Enter}')
  expect(siteSceneApi.putAnchor).toHaveBeenCalledExactlyOnceWith('Example', saved.anchor, 7)
  expect(next).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Back' }))
  expect(back).not.toHaveBeenCalled()
  await act(async () => resolve(saved))
  expect(next).toHaveBeenCalledTimes(1)
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
})

it('keeps a refused draft and blocks navigation and stale retries', async () => {
  const next = view()
  await waitFor(() => expect(latitude().value).toBe('41'))
  const headers = new AxiosHeaders()
  const config = { headers }
  const data = { detail: { error_kind: 'revision_conflict', message: 'Coordinates changed in another tab', current_revision: 8 } }
  vi.mocked(siteSceneApi.putAnchor).mockRejectedValueOnce(
    new AxiosError('conflict', 'ERR_BAD_REQUEST', config, null, { status: 409, statusText: '', headers, config, data }),
  )
  fireEvent.change(latitude(), { target: { value: '42' } })
  const button = screen.getByRole('button', { name: 'Next' })
  fireEvent.click(button)
  expect(await screen.findByText('Coordinates changed in another tab')).toBeTruthy()
  expect(latitude().value).toBe('42')
  expect(next).not.toHaveBeenCalled()
  fireEvent.click(button)
  expect(siteSceneApi.putAnchor).toHaveBeenCalledTimes(1)
  expect(screen.queryByText(/^Coordinates saved/i)).toBeNull()

  const latest = { ...saved, revision: 11, anchor: { ...original.anchor!, lng: -113 } }
  vi.mocked(siteSceneApi.getAnchor).mockResolvedValue(latest)
  fireEvent.click(screen.getByRole('button', { name: 'Read the latest coordinates' }))
  expect(await screen.findByText(/The latest coordinates are loaded/)).toBeTruthy()
  expect(latitude().value).toBe('42')
  expect((screen.getByLabelText(/^Longitude/i) as HTMLInputElement).value).toBe('-113')
  fireEvent.click(button)
  await waitFor(() => expect(next).toHaveBeenCalledTimes(1))
  expect(siteSceneApi.putAnchor).toHaveBeenLastCalledWith('Example', { ...latest.anchor, lat: 42 }, 11)
})

it('refuses an out-of-range latitude at that field without sending the pair', async () => {
  const next = view()
  await waitFor(() => expect(latitude().value).toBe('41'))
  fireEvent.change(latitude(), { target: { value: '-112' } })
  fireEvent.change(screen.getByLabelText(/^Longitude/i), { target: { value: '41' } })
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  expect(await screen.findByText(/did you swap latitude and longitude/i)).toBeTruthy()
  expect(latitude().getAttribute('aria-invalid')).toBe('true')
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
  expect(next).not.toHaveBeenCalled()
})

it('sends just the latest address text after a pause and saves nothing by searching', async () => {
  vi.mocked(geocodeApi.status).mockResolvedValue({ configured: true, setting: 'Example' })
  vi.mocked(geocodeApi.search).mockResolvedValue([{ display_name: 'Example place', lat: 42, lon: -113 }])
  view()
  const search = await screen.findByRole('searchbox', { name: 'Search for an address' })
  fireEvent.change(search, { target: { value: 'Example' } })
  fireEvent.change(search, { target: { value: 'Example place' } })
  expect(geocodeApi.search).not.toHaveBeenCalled()
  await waitFor(() => expect(geocodeApi.search).toHaveBeenCalledExactlyOnceWith('Example place'))
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
})

it('saves only the changed grid code and waits for the server on Next', async () => {
  const next = view()
  const alt = { ...exampleCode, id: 'other', title: 'Example alternative', source: 'set' } as const
  let resolve!: (code: typeof alt) => void
  vi.mocked(campusApi.setGridCodeSetting).mockImplementationOnce(() => new Promise(r => { resolve = r }))
  fireEvent.click(await screen.findByRole('button', { name: /climate and grid rules/i }))
  fireEvent.change(screen.getByLabelText('Grid code'), { target: { value: 'other' } })
  expect(campusApi.setGridCodeSetting).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  expect(campusApi.setGridCodeSetting).toHaveBeenCalledExactlyOnceWith('Example', 'other')
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
  expect(next).not.toHaveBeenCalled()
  await act(async () => resolve(alt))
  expect(next).toHaveBeenCalledTimes(1)
})

it('identifies a valid pair outside the supplied example country without making a write', async () => {
  view({ exampleCountry: { name: 'Example country', contains: ({ lat }) => lat >= 40 && lat <= 45 } })
  await waitFor(() => expect(latitude().value).toBe('41'))
  fireEvent.change(latitude(), { target: { value: '21' } })
  expect(screen.getByText(/outside the example's country \(Example country\)/i)).toBeTruthy()
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
})

it('shows server-reported freshness without making a write', async () => {
  view({ resultOutOfDate: true })
  expect(screen.getByText('Result out of date')).toBeTruthy()
  await waitFor(() => expect(latitude().value).toBe('41'))
  expect(siteSceneApi.putAnchor).not.toHaveBeenCalled()
})

it('requires both weather choices and writes them in one request', async () => {
  view()
  fireEvent.click(await screen.findByRole('button', { name: /climate and grid rules/i }))
  await screen.findByText(/2020.*Assumed/i)
  const save = screen.getByRole('button', { name: 'Save weather' })
  fireEvent.change(screen.getByLabelText('Weather source'), { target: { value: 'atlite' } })
  fireEvent.click(save)
  expect(profilesApi.saveWeather).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('Weather year'), { target: { value: '2020' } })
  fireEvent.click(save)
  await waitFor(() => expect(profilesApi.saveWeather).toHaveBeenCalledExactlyOnceWith('Example', { source: 'atlite', year: 2020 }))
})

it('review: counts the assumed weather and grid choices together', async () => {
  view()
  expect(await screen.findByRole('button', { name: /climate and grid rules.*2 assumed/i })).toBeTruthy()
})

it.each([['manual', 'Yours'], ['geocode', 'Source'], ['example', 'Template']] as const)(
  'review: renders stored %s provenance from a fresh read',
  async (source, badge) => {
    vi.mocked(siteSceneApi.getAnchor).mockResolvedValue({ ...original, anchor: { lat: 41, lng: -112, confirmed: true, source } })
    view({ anchorSource: undefined })
    expect(await screen.findAllByText(badge, { exact: true })).toHaveLength(2)
  },
)

it.each(['deferred', 'unavailable', 'pending'] as const)('review: saves grid and proceeds with %s flow', async state => {
  if (state === 'deferred') vi.mocked(getProjectFlow).mockResolvedValue({ ...flow('fresh'), deferred: true })
  else if (state === 'unavailable') vi.mocked(getProjectFlow).mockRejectedValue(new Error('Example offline'))
  else vi.mocked(getProjectFlow).mockImplementation(() => new Promise(() => {}))
  vi.mocked(campusApi.setGridCodeSetting).mockResolvedValue({ ...exampleCode, id: 'other', source: 'set' })
  const next = view()
  fireEvent.click(await screen.findByRole('button', { name: /climate and grid rules/i }))
  fireEvent.change(await screen.findByLabelText('Grid code'), { target: { value: 'other' } })
  fireEvent.change(latitude(), { target: { value: '42' } })
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(campusApi.setGridCodeSetting).toHaveBeenCalledExactlyOnceWith('Example', 'other'))
  expect(siteSceneApi.putAnchor).toHaveBeenCalledTimes(1)
  expect(siteSceneApi.putAnchor.mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(campusApi.setGridCodeSetting).mock.invocationCallOrder[0])
  await waitFor(() => expect(next).toHaveBeenCalledTimes(1))
})

it('checks freshness after an accepted edit without displaying the old result verdict', async () => {
  let resolve!: (value: ProjectFlow) => void
  vi.mocked(getProjectFlow).mockImplementationOnce(() => new Promise(r => { resolve = r }))
  const next = view({ resultOutOfDate: true })
  await waitFor(() => expect(latitude().value).toBe('41'))
  fireEvent.change(latitude(), { target: { value: '42' } })
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  expect(await screen.findByText('Checking whether the result still fits')).toBeTruthy()
  expect(screen.queryByText('Result out of date')).toBeNull()
  expect(next).not.toHaveBeenCalled()
  await act(async () => resolve(flow('fresh')))
  expect(next).toHaveBeenCalledTimes(1)
  expect(screen.queryByText('Result out of date')).toBeNull()
})

it('retries a failed freshness read without sending the accepted coordinates again', async () => {
  vi.mocked(getProjectFlow).mockRejectedValueOnce(new Error('Example offline')).mockResolvedValueOnce(flow('stale'))
  const next = view()
  await waitFor(() => expect(latitude().value).toBe('41'))
  fireEvent.change(latitude(), { target: { value: '42' } })
  const button = screen.getByRole('button', { name: 'Next' })
  fireEvent.click(button)
  expect(await screen.findByText(/The result could not be checked/)).toBeTruthy()
  expect(screen.queryByText('Result out of date')).toBeNull()
  expect(next).not.toHaveBeenCalled()
  fireEvent.click(button)
  await waitFor(() => expect(next).toHaveBeenCalledTimes(1))
  expect(await screen.findByText('Result out of date')).toBeTruthy()
  expect(siteSceneApi.putAnchor).toHaveBeenCalledTimes(1)
})
