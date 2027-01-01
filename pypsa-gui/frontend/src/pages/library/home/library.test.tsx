// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, expect, describe, it, vi } from 'vitest'
import type { DataTableProps } from '../../../ui/contracts'
import { libraryKeys, shelvesApi, type Entry, type Hit, type Shelves } from '../api'
import client from '../../../api/client'
import { LibraryHome } from './LibraryHome'
import { Shelf, type LibraryParts } from '../shelf/Shelf'
import { useLibraryStore, safeReturnPath } from '../libraryStore'

const parts: LibraryParts = {
  Empty: ({ text, action }) => <p>{text}{action && <button onClick={action.onClick}>{action.label}</button>}</p>,
  Loading: p => <p>{p.state === 'loading' && 'Loading '}{p.what}{p.state === 'unreadable' && <button onClick={p.onRetry}>Try again</button>}</p>,
  DataTable: <Row,>({ label, rows, rowId, columns, select, onOpenRow }: DataTableProps<Row>) => (
    <table aria-label={label}>
      <thead><tr>{columns.map(c => <th key={c.id}>{c.label}</th>)}<th /></tr></thead>
      <tbody>{rows.map(row => (
      <tr key={rowId(row)} data-row-id={rowId(row)}>
        {columns.map(c => <td key={c.id}>{c.show ? c.show(row) : String(c.value(row))}</td>)}
        <td><button onClick={() => onOpenRow?.(rowId(row))}>{rowId(row)}</button>
          <input aria-label={rowId(row)} type="checkbox" checked={select?.ids.includes(rowId(row)) ?? false}
            onChange={() => select?.onSelect(select.ids.includes(rowId(row)) ? select.ids.filter(id => id !== rowId(row)) : [...select.ids, rowId(row)])} /></td>
      </tr>
    ))}</tbody></table>
  ),
}

const figure = { label: 'Investment cost', value: 25, unit: 'EUR', money_year: 2021, source: 'Example catalogue', source_year: 2024 }
const makeEntry = (id: string, changes: Partial<Entry> = {}): Entry => ({
  id, name: `Example ${id}`, kind: 'Transformer', shelf: 'equipment',
  figures: [figure], size: [40, 'MVA'], voltages_kv: [110],
  source: 'Example catalogue', source_year: 2024, mark: 'sourced', missing: [],
  origin_version: null, assumed_because: [], country: 'DE', pack_technology: null,
  unreadable: false, ...changes,
})
const entries = [
  makeEntry('first', { mark: 'assumed' }),
  makeEntry('second', { size: null, voltages_kv: [33], figures: [{ ...figure, value: null }] }),
  makeEntry('third', { kind: 'Cable', mark: 'yours', voltages_kv: [33] }),
]
const empty = { total: 0, sourced: 0, assumed: 0, yours: 0, missing: 0 }
const data: Shelves = {
  counts: { equipment: { ...empty, total: 3, sourced: 1, assumed: 1, yours: 1 }, prices: empty, series: empty, rules: empty },
  entries, unreadable: 2,
}
const hits: Hit[] = entries.map((entry, i) => ({ entry, score: 100 - i, why: ['Example match'] }))
const targets = { newer: vi.fn(), quality: vi.fn(), add: vi.fn() }
const project = { id: 'p', fits: { first: 'no', third: 'yes' } as const }

const shelfIds = ['equipment', 'prices', 'series', 'rules'] as const

function mount({ initial = '/library', openProject = project, read = vi.fn().mockResolvedValue(data),
  search = vi.fn().mockResolvedValue({ hits }), onCompare = vi.fn(), viewer = false }:
  { initial?: string; openProject?: typeof project | null; read?: () => Promise<Shelves>;
    search?: (q: string, fits: boolean, signal?: AbortSignal) => Promise<{ hits: Hit[] }>;
    onCompare?: (ids: string[]) => void; viewer?: boolean } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const user = userEvent.setup()
  const contexts = {
    scope: 'example', parts, read, project: openProject ?? undefined, onCompare, viewOnly: viewer ? 'Example viewer' : undefined,
  }
  function Pages() {
    const location = useLocation()
    const navigate = useNavigate()
    const onOpenEntry = (id: string) => navigate(`/entry/${id}`)
    const shelf = location.pathname.split('/').pop() as typeof shelfIds[number]
    return (
      <>
        <output aria-label="Address">{location.pathname}{location.search}</output>
        <Routes>
          <Route path="/library" element={<LibraryHome {...contexts} onOpenEntry={onOpenEntry}
            onOpenShelf={shelf => navigate(`/library/${shelf}`)} search={search} targets={targets} />} />
          <Route path="/library/:shelf" element={<Shelf {...contexts} shelf={shelf} onOpenEntry={onOpenEntry}
            onNavigate={navigate} unit={new URLSearchParams(location.search).has('from')
              ? { name: 'Example unit', kind: 'Transformer' } : undefined} />} />
          <Route path="/entry/:id" element={<button onClick={() => navigate(-1)}>Back</button>} />
          <Route path="/project/number" element={<p>Example unit open</p>} />
        </Routes>
      </>
    )
  }
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[initial]}><Pages /></MemoryRouter></QueryClientProvider>)
  return { user, read, search, onCompare }
}

afterEach(() => {
  cleanup()
  useLibraryStore.getState().clear()
  vi.clearAllMocks()
})

const guided = () => within(screen.getByRole('group', { name: 'Library entries' }))
const expertTable = () => screen.getByRole('table', { name: 'Library entries' })
const expert = () => within(expertTable().getElementsByTagName('tbody')[0])

describe('Library home and search', () => {
  it('shows four shelves with server counts, an unreadable notice and authorized next destinations', async () => {
    const { user } = mount({ viewer: true, openProject: null })
    expect((await screen.findAllByRole('heading', { level: 1 })).map(h => h.textContent)).toEqual(['Library'])
    expect(await screen.findByText('3 entries · 1 sourced · 1 assumed · 1 yours')).toBeTruthy()
    expect(screen.getByText('2 entries could not be read.')).toBeTruthy()
    for (const name of ['Equipment', 'Prices and contracts', 'Time series', 'Rules and templates']) {
      expect(screen.getByRole('button', { name })).toBeTruthy()
    }
    expect(screen.getByRole('checkbox', { name: /Fits this project/ })).toHaveProperty('ariaDisabled', 'true')
    expect(screen.queryByText('Add your own')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'A newer value is out' }))
    expect(targets.newer).toHaveBeenCalledOnce()
  })

  it('restores search selection and focus on Back', async () => {
    const search = vi.fn().mockResolvedValue({ hits })
    const { user } = mount({ search })
    screen.getByRole('textbox', { name: /Search/ }).focus()
    await user.paste('transformer')
    await user.keyboard('{Enter}')
    expect(await screen.findByText('3 shown, best first')).toBeTruthy()
    expect(screen.getByLabelText('Address').textContent).toBe('/library?q=transformer')
    expect(search).toHaveBeenLastCalledWith('transformer', false, expect.any(AbortSignal))
    expect(guided().getAllByText('Example match')).toHaveLength(3)
    expect(expert().getAllByText('Example match')).toHaveLength(3)
    guided().getByRole('button', { name: 'Example first' }).focus()
    await user.tab()
    expect(document.activeElement).toBe(guided().getByRole('checkbox', { name: 'Compare Example first' }))
    await user.keyboard(' ')
    guided().getByRole('button', { name: 'Example first' }).focus()
    await user.keyboard('{Enter}')
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() => expect(document.activeElement).toBe(guided().getByRole('button', { name: 'Example first' })))
    expect(guided().getByRole('checkbox', { name: /Compare Example first/ })).toHaveProperty('checked', true)
  })

  it('offers comparison after two ticks on a bookmarked search', async () => {
    const { user, onCompare } = mount({ initial: '/library?q=transformer' })
    await screen.findByText('3 shown, best first')
    await user.click(guided().getByRole('checkbox', { name: 'Compare Example first' }))
    expect(screen.queryByRole('button', { name: /Compare \d entries/ })).toBeNull()
    await user.click(guided().getByRole('checkbox', { name: 'Compare Example second' }))
    await user.click(screen.getByRole('button', { name: 'Compare 2 entries' }))
    expect(onCompare).toHaveBeenCalledWith(['first', 'second'])
  })

  it('reports unreadable entries on a direct search link', async () => {
    mount({ initial: '/library?q=example' })
    expect(await screen.findByText('3 shown, best first')).toBeTruthy()
    expect(await screen.findByText('2 entries could not be read.')).toBeTruthy()
  })

  it('reads a bookmarked search and sends fit to the caller before receiving hits', async () => {
    const search = vi.fn().mockResolvedValueOnce({ hits }).mockResolvedValueOnce({ hits: hits.slice(1) })
    const { user } = mount({ initial: '/library?q=example', search })
    expect(await screen.findByText('3 shown, best first')).toBeTruthy()
    await user.click(screen.getByRole('checkbox', { name: 'Fits this project' }))
    expect(await screen.findByText('2 shown, best first')).toBeTruthy()
    expect(search.mock.calls.map(c => c.slice(0, 2))).toEqual([['example', false], ['example', true]])
    expect(guided().getByText('Fit not known')).toBeTruthy()
  })


  it('shows loading and search-specific failure, then retries without losing the search', async () => {
    let reject!: (error: Error) => void
    const search = vi.fn()
      .mockReturnValueOnce(new Promise((_, fail) => { reject = fail }))
      .mockResolvedValueOnce({ hits })
    const { user } = mount({ initial: '/library?q=example', search })
    expect(await screen.findByText('Loading the library')).toBeTruthy()
    reject(new Error('Example read failure'))
    expect(await screen.findByText('The library search could not be read.')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('3 shown, best first')).toBeTruthy()
    expect(screen.getByLabelText('Address').textContent).toBe('/library?q=example')
  })

  it('retries a failed shelves read and distinguishes empty search', async () => {
    const read = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(data)
    const { user } = mount({ read, search: vi.fn().mockResolvedValue({ hits: [] }) })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('button', { name: 'Equipment' })).toBeTruthy()
    await user.type(screen.getByRole('textbox', { name: /Search/ }), 'missing{Enter}')
    expect(await screen.findByText('Nothing found. Try other words.')).toBeTruthy()
  })
})

describe('Library shelf', () => {
  const priceEntries = [2025, 2050, null].map(year => makeEntry(`price-${year}`, {
    name: 'Electrolysis aec 100mw', kind: 'Electrolysis', shelf: 'prices',
    figures: [
      { ...figure, label: 'Fixed O&M', projection_year: 2030 },
      { ...figure, value: 652362, unit: 'EUR/MW', money_year: 2020, projection_year: year },
    ],
  }))
  const readPrices = async () => ({ ...data, entries: priceEntries })

  it('distinguishes otherwise identical prices by projection year in both modes', async () => {
    mount({ initial: '/library/prices', read: readPrices })
    await screen.findByRole('table', { name: 'Library entries' })
    expect(within(expertTable()).getByRole('columnheader', { name: 'Expected for' })).toBeTruthy()
    for (const year of [2025, 2050]) {
      expect(guided().getByText(`652362 EUR/MW · Expected for ${year} · Prices of 2020`)).toBeTruthy()
      const row = expert().getByRole('row', { name: new RegExp(`Electrolysis aec 100mw .* ${year}( |$)`) })
      expect(within(row).getByRole('cell', { name: String(year) })).toBeTruthy()
      expect(within(row).getByRole('cell', { name: '2020' })).toBeTruthy()
    }
    expect(guided().getByText('652362 EUR/MW · Prices of 2020')).toBeTruthy()
  })

  it('filters both modes by the displayed projection year and clears a bookmarked year with no matches', async () => {
    const { user } = mount({ initial: '/library/prices?projectionYear=2030', read: readPrices })
    await user.click(await screen.findByRole('button', { name: 'Show all' }))
    const filter = screen.getByRole('combobox', { name: 'Expected for' })
    expect(within(filter).queryByRole('option', { name: '2030' })).toBeNull()
    await user.selectOptions(filter, '2050')
    expect(screen.getByLabelText('Address').textContent).toBe('/library/prices?projectionYear=2050')
    expect(guided().getAllByRole('button', { name: 'Electrolysis aec 100mw' })).toHaveLength(1)
    expect(guided().getByText(/Expected for 2050/)).toBeTruthy()
    expect(expert().getAllByRole('row').map(row => row.getAttribute('data-row-id'))).toEqual(['price-2050'])
  })

  it('uses the same ordered rows, filters and figures for cards and table', async () => {
    const { user } = mount({ initial: '/library/equipment' })
    await screen.findByRole('group', { name: 'Library entries' })
    const ordered = () => guided().getAllByRole('button').map(b => b.closest<HTMLElement>('[data-library-entry]')?.dataset.libraryEntry)
    const tableOrder = () => expert().getAllByRole('row').map(row => row.getAttribute('data-row-id'))
    expect(ordered()).toEqual(['first', 'second', 'third'])
    expect(ordered()).toEqual(tableOrder())
    await user.selectOptions(screen.getByRole('combobox', { name: 'Voltage' }), '33')
    expect(guided().queryByRole('button', { name: 'Example first' })).toBeNull()
    expect(tableOrder()).toEqual(['second', 'third'])
    expect(ordered()).toEqual(tableOrder())
    expect(guided().getByRole('button', { name: 'Example second' })).toBeTruthy()
    expect(guided().getAllByText('Not known', { exact: false }).length).toBeGreaterThan(0)
    expect(expert().getByText('25 EUR')).toBeTruthy()
    expect(expert().getAllByText('2021')).toHaveLength(2)
    expect(expert().getAllByText('2024')).toHaveLength(2)
  })

  it('keeps the origin of each expert figure and filters by the displayed primary source year', async () => {
    const reliability = { label: 'Failures a year', value: 0.02, unit: '/year', source: 'Example reliability study', source_year: 2018 }
    const life = { label: 'Life', value: 32, unit: 'years', source: 'Example equipment manual', source_year: 2020 }
    const price = { ...figure, source: 'Example price catalogue', source_year: 2025 }
    const entry = makeEntry('independent', { figures: [price, reliability, life], source_year: 2019 })
    const { user } = mount({ initial: '/library/equipment', read: vi.fn().mockResolvedValue({ ...data, entries: [entry, entries[1]] }) })
    await screen.findByRole('table', { name: 'Library entries' })
    expect(expert().getByText('Example price catalogue')).toBeTruthy()
    expect(expert().getByText('2025')).toBeTruthy()
    expect(expert().getByText('Example reliability study · 2018')).toBeTruthy()
    expect(expert().getByText('Example equipment manual · 2020')).toBeTruthy()
    await user.selectOptions(screen.getByRole('combobox', { name: 'Source year' }), '2025')
    expect(expert().getAllByRole('row').map(row => row.getAttribute('data-row-id'))).toEqual(['independent'])
    expect(guided().getByText('Example price catalogue · 2025')).toBeTruthy()
  })

  it('shows its true provenance and keeps unknown-fit entries', async () => {
    const { user } = mount({ initial: '/library/equipment' })
    await screen.findByRole('group', { name: 'Library entries' })
    expect(guided().getByText('Assumed')).toBeTruthy()
    await user.click(screen.getByRole('checkbox', { name: 'Fits this project' }))
    expect(guided().queryByRole('button', { name: 'Example first' })).toBeNull()
    expect(guided().getByText('Fit not known')).toBeTruthy()
    await user.selectOptions(screen.getByRole('combobox', { name: 'Mark' }), 'assumed')
    expect(screen.getByText('Nothing fits.')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Show all' }))
    expect(guided().getByRole('button', { name: 'Example first' })).toBeTruthy()
  })


  it('separates an unreadable shelf from a truly empty shelf', async () => {
    const read = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(data)
    const { user } = mount({ initial: '/library/rules', read })
    expect(await screen.findByText('The library could not be read.')).toBeTruthy()
    expect(screen.queryByText('No entries in this shelf yet.')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('No entries in this shelf yet.')).toBeTruthy()
    expect(screen.getByText('2 entries could not be read.')).toBeTruthy()
  })

  it('uses the unit kind and returns to the named unit in this app', async () => {
    const { user } = mount({ initial: '/library/equipment?from=%2Fproject%2Fnumber' })
    expect(await screen.findByText('For: Example unit')).toBeTruthy()
    await screen.findByRole('group', { name: 'Library entries' })
    expect(guided().queryByRole('button', { name: 'Example third' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Back to Example unit' }))
    expect(screen.getByText('Example unit open')).toBeTruthy()
  })

  it.each(['https://example.org', '//example.org/x', '/\\example.org', '/%2fexample.org', '/\n/evil'])('rejects the return address %s', address => {
    expect(safeReturnPath(address)).toBeNull()
    expect(safeReturnPath('/project/number?unit=1#card')).toBe('/project/number?unit=1#card')
  })

  it('takes a bad return address back to the Library', async () => {
    const { user } = mount({ initial: '/library/equipment?from=https%3A%2F%2Fexample.org' })
    await user.click(await screen.findByRole('button', { name: 'Back to the library' }))
    expect(screen.getByLabelText('Address').textContent).toBe('/library')
  })
})

it('uses the shipped client and does not add a fit parameter to the search route', async () => {
  const get = vi.spyOn(client, 'get').mockResolvedValue({ data })
  try {
    const signal = new AbortController().signal
    expect(await shelvesApi.read(signal)).toEqual(data)
    expect(get).toHaveBeenNthCalledWith(1, '/library/shelves', { signal, skipErrorToast: true })
    await shelvesApi.search('a & b', signal)
    expect(get).toHaveBeenNthCalledWith(2, '/library/shelves/search', {
      params: { q: 'a & b' }, signal, skipErrorToast: true,
    })
    expect(libraryKeys.search('org-1', 'a', 'p', true)).not.toEqual(libraryKeys.search('org-1', 'a', 'p', false))
  } finally {
    get.mockRestore()
  }
})

const manyEntries = Array.from({ length: 51 }, (_, index) => makeEntry(`part ${index + 1}`))
const firstPage = {
  ...data,
  counts: { ...data.counts, equipment: { ...empty, total: 51, sourced: 51 } },
  entries: manyEntries.slice(0, 50), page: 1, total: 51, left_out: 1,
}

it('shows full counts at Library home with only the first request', async () => {
  const get = vi.spyOn(client, 'get').mockResolvedValueOnce({ data: firstPage })
  try {
    mount({ read: shelvesApi.read })
    expect(await screen.findByText('51 entries · 51 sourced · 0 assumed · 0 yours')).toBeTruthy()
    expect(get).toHaveBeenCalledExactlyOnceWith('/library/shelves', {
      signal: expect.any(AbortSignal), skipErrorToast: true,
    })
  } finally {
    get.mockRestore()
  }
})

it('opens the shelf from home with all matching pages and one signal', async () => {
  const get = vi.spyOn(client, 'get')
    .mockResolvedValueOnce({ data: firstPage })
    .mockResolvedValueOnce({ data: firstPage })
    .mockResolvedValueOnce({ data: { ...firstPage, entries: manyEntries.slice(50), page: 2, left_out: 0 } })
  try {
    const { user } = mount({ read: shelvesApi.read })
    await user.click(await screen.findByRole('button', { name: 'Equipment' }))
    const lastRows = await screen.findAllByText('Example part 51')
    expect(lastRows.map(row => row.closest('[data-library-mode]')?.getAttribute('data-library-mode')))
      .toEqual(['guided', 'expert'])
    expect(screen.getAllByText('Example part 1')).toHaveLength(2)
    const signal = get.mock.calls[1][1]?.signal
    expect(signal).toBeInstanceOf(AbortSignal)
    expect(get).toHaveBeenNthCalledWith(2, '/library/shelves', {
      signal, params: { shelf: 'equipment', page: 1 }, skipErrorToast: true,
    })
    expect(get).toHaveBeenNthCalledWith(3, '/library/shelves', {
      signal, params: { shelf: 'equipment', page: 2 }, skipErrorToast: true,
    })
    expect(get).toHaveBeenCalledTimes(3)
  } finally {
    get.mockRestore()
  }
})

it('keeps the failure from a later page and shows a retry for the entire shelf', async () => {
  const problem = new Error('Example network failure')
  const get = vi.spyOn(client, 'get')
    .mockResolvedValueOnce({ data: firstPage })
    .mockRejectedValueOnce(problem)
    .mockResolvedValueOnce({ data: firstPage })
    .mockRejectedValueOnce(problem)
  try {
    const signal = new AbortController().signal
    await expect(shelvesApi.read(signal, 'equipment')).rejects.toBe(problem)
    mount({ initial: '/library/equipment', read: shelvesApi.read })
    expect(await screen.findByText('The library could not be read.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Example part 1' })).toBeNull()
  } finally {
    get.mockRestore()
  }
})

it('isolates library reads and comparison selections between authenticated scopes', async () => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const readFirst = vi.fn().mockResolvedValue(data)
  const readSecond = vi.fn().mockResolvedValue({ ...data, entries: [makeEntry('private')] })
  const { rerender } = render(<QueryClientProvider client={queryClient}><MemoryRouter>
    <Shelf scope="example-1" parts={parts} read={readFirst} shelf="equipment"
      onCompare={vi.fn()} onNavigate={vi.fn()} onOpenEntry={vi.fn()} />
  </MemoryRouter></QueryClientProvider>)
  await userEvent.click(await screen.findByRole('checkbox', { name: 'Compare Example first' }))
  await userEvent.click(screen.getByRole('checkbox', { name: 'Compare Example second' }))
  expect(screen.getByRole('button', { name: 'Compare 2 entries' })).toBeTruthy()
  rerender(<QueryClientProvider client={queryClient}><MemoryRouter>
    <Shelf scope="example-2" parts={parts} read={readSecond} shelf="equipment"
      onCompare={vi.fn()} onNavigate={vi.fn()} onOpenEntry={vi.fn()} />
  </MemoryRouter></QueryClientProvider>)
  expect(screen.queryByRole('button', { name: 'Compare 2 entries' })).toBeNull()
  expect(screen.queryByRole('checkbox', { name: 'Compare Example first' })).toBeNull()
  expect(await screen.findByRole('checkbox', { name: 'Compare Example private' })).toBeTruthy()
  expect(readFirst).toHaveBeenCalledOnce()
  expect(readSecond).toHaveBeenCalledOnce()
})

it.each([
  { firstReturned: true, leftOut: 1 },
  { firstReturned: false, leftOut: 1 },
  { firstReturned: true, leftOut: 0 },
])('rejects a shelf page that makes no progress ($firstReturned, $leftOut)', async ({ firstReturned, leftOut }) => {
  const get = vi.spyOn(client, 'get')
  if (firstReturned) get.mockResolvedValueOnce({ data: firstPage })
  get.mockResolvedValueOnce({ data: { ...firstPage, entries: [], left_out: leftOut } })
    .mockResolvedValueOnce({ data: { ...firstPage, entries: manyEntries.slice(50), left_out: 0 } })
  try {
    const signal = new AbortController().signal
    await expect(shelvesApi.read(signal, 'equipment')).rejects.toThrow('A Library shelf page returned no entries.')
    expect(get).toHaveBeenCalledTimes(firstReturned ? 2 : 1)
  } finally {
    get.mockRestore()
  }
})

it('matches all global fit pages to shelf IDs and leaves unreported answers unknown', async () => {
  const displayed = [...entries, makeEntry('absent')]
  const counts = { ...data.counts, equipment: { ...empty, total: 4 }, prices: { ...empty, total: 100 } }
  const get = vi.spyOn(client, 'get')
    .mockResolvedValueOnce({ data: { counts, entries: displayed, unreadable: 0, left_out: 0 } })
    .mockResolvedValueOnce({ data: { fits: { first: 'no', 'other-price-1': 'yes' }, why: {} } })
    .mockResolvedValueOnce({ data: { fits: { second: 'yes', 'other-price-2': 'no' }, why: {} } })
    .mockResolvedValueOnce({ data: { fits: { third: 'yes', 'other-price-3': 'unknown' }, why: {} } })
  try {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={queryClient}><MemoryRouter>
      <Shelf scope="example" parts={parts} shelf="equipment" project={{ id: 'Example project' }}
        onNavigate={vi.fn()} onOpenEntry={vi.fn()} />
    </MemoryRouter></QueryClientProvider>)
    const row = (id: string) => within(expertTable().querySelector(`[data-row-id="${id}"]`)!)
    await waitFor(() => expect(row('third').getByText('Fits this project')).toBeTruthy())
    expect(row('first').getByText('Does not fit this project')).toBeTruthy()
    expect(row('second').getByText('Fits this project')).toBeTruthy()
    expect(row('absent').getByText('Fit not known')).toBeTruthy()

    const signal = get.mock.calls[1][1]?.signal
    expect(signal).toBeInstanceOf(AbortSignal)
    for (const page of [1, 2, 3]) {
      expect(get).toHaveBeenNthCalledWith(page + 1, '/library/shelves/fit/Example%20project', {
        signal, skipErrorToast: true, params: { page },
      })
    }
    expect(get).toHaveBeenCalledTimes(4)
  } finally {
    get.mockRestore()
  }
})

it('announces fit reads, explains transient failure and lets the user retry', async () => {
  let rejectFit!: (reason: Error) => void
  const fit = vi.spyOn(shelvesApi, 'fit')
    .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectFit = reject }))
    .mockResolvedValueOnce({ first: 'yes' })
  try {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const read = vi.fn().mockResolvedValue(data)
    render(<QueryClientProvider client={queryClient}><MemoryRouter>
      <Shelf scope="example" parts={parts} shelf="equipment" project={{ id: 'example-project' }}
        read={read} onNavigate={vi.fn()} onOpenEntry={vi.fn()} />
    </MemoryRouter></QueryClientProvider>)
    expect(await screen.findByText('Checking which entries fit this project…')).toBeTruthy()
    rejectFit(new Error('Example fit failure'))
    expect(await screen.findByText('What fits this project could not be read.')).toBeTruthy()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(fit).toHaveBeenCalledTimes(2))
    expect((await screen.findAllByText('Fits this project')).length).toBeGreaterThan(1)
    expect(guided().getAllByText('Fit not known')).toHaveLength(2)
  } finally {
    fit.mockRestore()
  }
})

it('shows the deterministic fit limit without offering a retry', async () => {
  const large: Shelves = { ...data, counts: { ...data.counts,
    equipment: { ...data.counts.equipment, total: 1001 } } }
  const fit = vi.spyOn(shelvesApi, 'fit')
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={queryClient}><MemoryRouter>
    <Shelf scope="example" parts={parts} shelf="equipment" project={{ id: 'example-project' }}
      read={vi.fn().mockResolvedValue(large)} onNavigate={vi.fn()} onOpenEntry={vi.fn()} />
  </MemoryRouter></QueryClientProvider>)
  expect(await screen.findByText('The library is too large to check what fits.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  expect(fit).not.toHaveBeenCalled()
  fit.mockRestore()
})

it.each([
  { entries: manyEntries.slice(50), left_out: 1 },
  { entries: manyEntries.slice(50), left_out: 2 },
  { entries: firstPage.entries, left_out: 0 },
])('rejects stalled shelf pagination (remaining $left_out)', async (page) => {
  const get = vi.spyOn(client, 'get')
    .mockResolvedValueOnce({ data: firstPage })
    .mockResolvedValueOnce({ data: { ...firstPage, ...page } })
    .mockResolvedValueOnce({ data: { ...firstPage, entries: manyEntries.slice(50), left_out: 0 } })
  try {
    await expect(shelvesApi.read(undefined, 'equipment')).rejects.toThrow('A Library shelf page did not advance.')
    expect(get).toHaveBeenCalledTimes(2)
  } finally {
    get.mockRestore()
  }
})

it('refuses an oversized fit lookup before requesting a page', async () => {
  const get = vi.spyOn(client, 'get').mockRejectedValue(new Error('Unexpected request'))
  try {
    await expect(shelvesApi.fit('project', 1001)).rejects.toThrow('Too many Library entries to read project fits.')
    expect(get).not.toHaveBeenCalled()
  } finally {
    get.mockRestore()
  }
})
