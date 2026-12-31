// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, expect, describe, it, vi } from 'vitest'
import type { DataTableProps } from '../../../ui/contracts'
import type { Entry, Hit, Shelves } from '../api'
import { LibraryHome } from './LibraryHome'
import { Shelf, type LibraryParts } from '../shelf/Shelf'
import { useLibraryStore, safeReturnPath } from '../libraryStore'

const parts: LibraryParts = {
  CheckBox: ({ label, detail, checked, onChange, disabled }) => (
    <label><input type="checkbox" checked={checked} disabled={!!disabled} onChange={e => onChange(e.target.checked)} />
      {label}{detail && <span>{detail}</span>}{disabled && <span>{disabled}</span>}</label>
  ),
  SelectBox: ({ label, value, options, onChange }) => (
    <select aria-label={label} value={value ?? ''} onChange={e => onChange(e.target.value)}>
      {options.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
    </select>
  ),
  Empty: ({ text, action }) => <p>{text}{action && <button onClick={action.onClick}>{action.label}</button>}</p>,
  Loading: p => <p>{p.what}{p.state === 'unreadable' && <button onClick={p.onRetry}>Try again</button>}</p>,
  DataTable: <Row,>({ label, rows, rowId, columns, select, onOpenRow }: DataTableProps<Row>) => (
    <table aria-label={label}><tbody>{rows.map(row => (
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

function mount({ initial = '/library', openProject = project, read = vi.fn().mockResolvedValue(data),
  search = vi.fn().mockResolvedValue({ hits }), onCompare = vi.fn(), viewer = false }:
  { initial?: string; openProject?: typeof project | null; read?: () => Promise<Shelves>;
    search?: (q: string, fits: boolean, signal?: AbortSignal) => Promise<{ hits: Hit[] }>;
    onCompare?: (ids: string[]) => void; viewer?: boolean } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const user = userEvent.setup()
  const contexts = {
    parts, read, project: openProject ?? undefined, onCompare, viewOnly: viewer ? 'Example viewer' : undefined,
  }
  function Pages() {
    const location = useLocation()
    const navigate = useNavigate()
    const onOpenEntry = (id: string) => navigate(`/entry/${id}`)
    return (
      <>
        <output aria-label="Address">{location.pathname}{location.search}</output>
        <Routes>
          <Route path="/library" element={<LibraryHome {...contexts} onOpenEntry={onOpenEntry}
            onOpenShelf={shelf => navigate(`/library/${shelf}`)} search={search} targets={targets} />} />
          <Route path="/library/equipment" element={<Shelf {...contexts} shelf="equipment" onOpenEntry={onOpenEntry}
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
const expert = () => within(screen.getByRole('table', { name: 'Library entries' }))

describe('Library home and search', () => {
  it('shows four shelves with server counts, an unreadable notice and authorized next destinations', async () => {
    const { user } = mount({ viewer: true, openProject: null })
    expect((await screen.findAllByRole('heading', { level: 1 })).map(h => h.textContent)).toEqual(['Library'])
    expect(await screen.findByText('3 entries · 1 sourced · 1 assumed · 1 yours')).toBeTruthy()
    expect(screen.getByText('2 entries could not be read.')).toBeTruthy()
    for (const name of ['Equipment', 'Prices and contracts', 'Time series', 'Rules and templates']) {
      expect(screen.getByRole('button', { name })).toBeTruthy()
    }
    expect(screen.getByRole('checkbox', { name: /Fits this project/ })).toHaveProperty('disabled', true)
    expect(screen.queryByText('Add your own')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'A newer value is out' }))
    expect(targets.newer).toHaveBeenCalledOnce()
  })

  it('preserves search in the address and selection across entry and back, restoring focus', async () => {
    const search = vi.fn().mockResolvedValue({ hits })
    const { user, onCompare } = mount({ search })
    await user.type(screen.getByRole('textbox', { name: /Search/ }), 'transformer{Enter}')
    expect(await screen.findByText('3 shown, best first')).toBeTruthy()
    expect(screen.getByLabelText('Address').textContent).toBe('/library?q=transformer')
    expect(search).toHaveBeenLastCalledWith('transformer', false, expect.any(AbortSignal))
    expect(guided().getAllByText('Example match')).toHaveLength(3)
    await user.click(guided().getByRole('checkbox', { name: /Compare Example first/ }))
    await user.click(guided().getByRole('checkbox', { name: /Compare Example second/ }))
    await user.click(screen.getByRole('button', { name: 'Compare 2 entries' }))
    expect(onCompare).toHaveBeenCalledWith(['first', 'second'])
    await user.click(guided().getByRole('button', { name: 'Example first' }))
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() => expect(document.activeElement).toBe(guided().getByRole('button', { name: 'Example first' })))
    expect(guided().getByRole('checkbox', { name: /Compare Example first/ })).toHaveProperty('checked', true)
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
  it('uses the same ordered rows, filters and figures for cards and table', async () => {
    const { user } = mount({ initial: '/library/equipment' })
    await screen.findByRole('group', { name: 'Library entries' })
    expect(guided().getAllByRole('button').map(b => b.textContent?.includes('Example first'))).toEqual([true, false, false])
    const cardboard = () => guided().getAllByRole('button').map(b => b.getAttribute('aria-labelledby'))
    expect(cardboard()).toHaveLength(expert().getAllByRole('row').length)
    await user.selectOptions(screen.getByRole('combobox', { name: 'Voltage' }), '33')
    expect(guided().queryByRole('button', { name: 'Example first' })).toBeNull()
    expect(expert().getAllByRole('row').map(row => row.getAttribute('data-row-id'))).toEqual(['second', 'third'])
    expect(guided().getByRole('button', { name: 'Example second' })).toBeTruthy()
    expect(guided().getByText('Not known', { exact: false })).toBeTruthy()
    expect(expert().getByText('25 EUR')).toBeTruthy()
    expect(expert().getByText('2021')).toBeTruthy()
    expect(expert().getAllByText('2024')).toHaveLength(2)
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
