// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import client from '../../../api/client'
import type { LibraryItem } from '../../../api/commercial'
import { libraryApi } from '../../../api/commercial'
import type { ReferenceApplied, ReferenceDetail, ReferencePreview } from '../../../api/libraryReferences'
import { libraryReferencesApi } from '../../../api/libraryReferences'
import { networkApi } from '../../../api/network'
import { useUIStore } from '../../../store/uiStore'
import type { Entry as ShelfEntry, Shelves } from '../api'
import { shelvesApi } from '../api'
import { Entry } from './Entry'
import { safeSource } from './entryApi'
// Captured from the actual onshore wind preview route in test_library_reference_apply.py.
// The example project identifier and digest are the only replacement fields.
import nativeConfirmed from './wind-preview-confirmed.fixture.json'
import nativeUnconfirmed from './wind-preview-unconfirmed.fixture.json'

const windConfirmed = nativeConfirmed as ReferencePreview
const windUnconfirmed = nativeUnconfirmed as ReferencePreview

vi.mock('../api', { spy: true })
vi.mock('../../../api/libraryReferences', { spy: true })
vi.mock('../../../api/network', { spy: true })
vi.mock('../../../api/commercial', { spy: true })
vi.mock('./entryApi', { spy: true })
import { readItem, readReference } from './entryApi'

const id = 'reference:example-reference:example:2045'
const project = 'Example project'
const entry: ShelfEntry = {
  id, shelf: 'prices', kind: 'Cost reference', name: 'Example benchmark', figures: [
    { label: 'Investment cost', value: 1.23456789, unit: 'EUR/MW', money_year: 2030, low: 0.55, high: 2.1, source: 'Example publisher', source_year: 2027, assumed: true, pack_key: 'example.investment.overnight' },
    { label: 'Failure rate', value: null, unit: '1/year' },
  ],
  size: null, voltages_kv: [], source: null, source_year: null, mark: 'assumed', missing: [],
  origin_version: 1, assumed_because: ['Example estimate'], country: null, pack_technology: null, unreadable: false,
}
const reference: ReferenceDetail = {
  scope: 'common', pack: null, comparison: [], reference: {
    scope: 'common', reference_id: 'example-reference', technology: 'example', projection_year: 2045,
    currency: 'EUR', currency_year: 2030, capacity_basis: 'per MW', capacity_basis_code: 'output_electric',
    includes_grid_connection: false, applicability: 'Example applicability', publisher: 'Example publisher',
    licence: '<b>Example licence</b>', attribution: '<i>Example attribution</i>', source_url: 'https://example.test/data',
    source_sheet: 'Example', source_cells: {}, included_costs: 'Example costs', unmapped_terms: [],
  },
}
const itemEntry: ShelfEntry = { ...entry, id: 'item:tariff:Example tariff', kind: 'Tariff', name: 'Example tariff', mark: 'yours' }

const card = (digest: string, name = 'Example A', confirm: ReferencePreview['missing'] = []): ReferencePreview => ({
  card: {
    version: 1, kind: 'reference', tool: 'apply_library_reference', complete: true, digest, says: 'Example change',
    rows: [{ component_class: 'Generator', name, field: 'overnight_cost', label: 'Investment cost', old: null, new: 1.23456789,
      unit: 'EUR/MW', role: 'typed', money: { currency: 'EUR', money_year: 2030 } }],
  },
  rows: [], notes: [], needs: confirm.map(confirmation => ({ confirmation, text: 'Example question' })),
  missing: [], pack: null, licence: 'Example licence', attribution: 'Example attribution',
})
const applied = (digest: string): ReferenceApplied => ({
  component_class: 'Generator', name: 'Example A', written: { overnight_cost: 1.23456789 },
  source: 'Example source', currency: 'EUR', currency_year: 2030, licence: 'Example licence',
  attribution: 'Example attribution', notes: [], receipt: {
    version: 1, digest, outcome: 'verified', rows: [], says: 'Example receipt', results_stale: true,
    undo: { tool: 'undo_last', available: true },
  },
})

function mount(overrides: Partial<Parameters<typeof Entry>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  let props = { id, scope: 'example scope', projectId: project, from: 'library', ...overrides }
  const node = () => <QueryClientProvider client={client}><Entry {...props} /></QueryClientProvider>
  const view = render(node())
  return { ...view, update: (next: typeof overrides) => { props = { ...props, ...next }; view.rerender(node()) } }
}
function click(name: string) { fireEvent.click(screen.getByRole('button', { name })) }
async function choose(unit = 'Example A') {
  fireEvent.change(await screen.findByLabelText('Unit'), { target: { value: unit } })
}
function fail(status: number, kind: string, message: string) {
  return { response: { status, data: { detail: { error_kind: kind, message } } } }
}

beforeEach(() => {
  vi.resetAllMocks()
  useUIStore.setState({ currentProject: project, readOnlyReason: 'writable', readOnly: false, projectMismatch: null, projectSwitchInProgress: false })
  const empty = { assumed: 0, sourced: 0, yours: 0, missing: 0, total: 0 }
  const shelf: Shelves = {
    entries: [entry, itemEntry], unreadable: 0,
    counts: { equipment: empty, prices: { ...empty, assumed: 1, yours: 1, total: 2 }, series: empty, rules: empty },
  }
  vi.mocked(shelvesApi.read).mockResolvedValue(shelf)
  vi.mocked(readReference).mockResolvedValue(reference)
  vi.mocked(readItem).mockResolvedValue({ ref: { id: 'Example tariff', kind: 'tariff', version: 1, hash: 'example' },
    payload: { id: 'Example tariff', currency: 'EUR' }, meta: {} } as LibraryItem)
  vi.mocked(networkApi.getGenerators).mockResolvedValue([{ name: 'Example A' }, { name: 'Example B' }] as Awaited<ReturnType<typeof networkApi.getGenerators>>)
  vi.mocked(libraryReferencesApi.preview).mockResolvedValue(card('first'))
  vi.mocked(libraryReferencesApi.apply).mockResolvedValue(applied('first'))
})
afterEach(cleanup)

describe('entry reads', () => {
  it('opens an entry from the second page of its shelf without reading other shelves', async () => {
    const api = await vi.importActual<typeof import('../api')>('../api')
    vi.mocked(shelvesApi.read).mockImplementation(api.shelvesApi.read)
    const counts = { assumed: 0, sourced: 0, yours: 0, missing: 0, total: 0 }
    const data = { counts: { equipment: counts, prices: { ...counts, total: 51 }, series: counts, rules: counts }, unreadable: 0 }
    const first = Array.from({ length: 50 }, (_, index) => ({ ...entry, id: `reference:other-${index}:example:2045` }))
    const get = vi.spyOn(client, 'get')
      .mockResolvedValueOnce({ data: { ...data, entries: first, page: 1, total: 51, left_out: 1 } })
      .mockResolvedValueOnce({ data: { ...data, entries: [entry], page: 2, total: 51, left_out: 0 } })
    try {
      mount()
      expect(await screen.findByRole('heading', { name: entry.name })).toBeTruthy()
      const signal = get.mock.calls[0][1]?.signal
      expect(signal).toBeInstanceOf(AbortSignal)
      expect(shelvesApi.read).toHaveBeenCalledTimes(1)
      expect(shelvesApi.read).toHaveBeenCalledWith(signal, 'prices')
      expect(get).toHaveBeenNthCalledWith(1, '/library/shelves', {
        signal, params: { shelf: 'prices', page: 1 }, skipErrorToast: true,
      })
      expect(get).toHaveBeenNthCalledWith(2, '/library/shelves', {
        signal, params: { shelf: 'prices', page: 2 }, skipErrorToast: true,
      })
      expect(get).toHaveBeenCalledTimes(2)
    } finally {
      get.mockRestore()
    }
  })

  it('displays exact, assumed and unknown figures as text with source and attribution', async () => {
    mount()
    await screen.findByRole('heading', { name: entry.name })
    expect(screen.getAllByText('Assumed').length).toBeGreaterThan(0)
    expect(screen.getAllByText(/1\.23456789/).length).toBeGreaterThan(0)
    await screen.findByText('<b>Example licence</b>')
    expect(screen.getByText('<i>Example attribution</i>')).toBeTruthy()
    expect(document.querySelector('i')).toBeNull()
    expect(screen.getAllByText('Not known').length).toBeGreaterThan(0)
    const link = screen.getByRole('link', { name: /example\.test/ })
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    expect(libraryReferencesApi.preview).not.toHaveBeenCalled()
    expect(libraryReferencesApi.apply).not.toHaveBeenCalled()
  })

  it('passes an item name to the shared read states and retries without exposing details', async () => {
    let reject!: (error: unknown) => void
    vi.mocked(readReference).mockImplementationOnce(() => new Promise((_, failRead) => { reject = failRead }))
    mount({ parts: { Loading: props => props.state === 'loading'
      ? <p>Loading {props.what}</p>
      : props.state === 'unreadable' ? <div><p>{props.what}</p><p>This could not be read.</p>
        <button onClick={props.onRetry}>Try again</button></div> : null } })
    await screen.findByText('Loading the library entry')
    await waitFor(() => expect(reject).toBeTypeOf('function'))
    reject(fail(503, 'example_unavailable', 'Example private detail'))
    await screen.findByText('The library entry')
    expect(screen.getByText('This could not be read.')).toBeTruthy()
    expect(screen.queryByText('Example private detail')).toBeNull()
    click('Try again')
    await screen.findByRole('heading', { name: entry.name })
  })

  it.each([403, 404])('uses the same unavailable wording and hides the detail for %s', async status => {
    vi.mocked(readReference).mockRejectedValue(fail(status, 'refused', 'Example private identifier'))
    mount({ id, from: 'javascript:alert(1)' })
    await screen.findByText('This library entry is unavailable.')
    expect(screen.queryByText('Example private identifier')).toBeNull()
    expect(screen.queryByText(id)).toBeNull()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it.each(['javascript:alert(1)', 'data:text/html,x', '//example.test', 'https:\\example.test',
    'https://someone@example.test/a', ' https://example.test/a', 'http://example.test/a'])('rejects source %s', async address => {
    const { reference: original } = reference
    vi.mocked(readReference).mockResolvedValue({ ...reference, reference: { ...original!, source_url: address } })
    mount()
    expect(safeSource(address)).toBeNull()
    await screen.findByText((_text, element) => element?.tagName === 'SPAN' && element.textContent === address)
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('keeps a display-only entry readable and omits the apply control', async () => {
    vi.mocked(readReference).mockResolvedValue({ ...reference, reference: null })
    mount()
    await screen.findByText('This entry cannot be applied to a project.')
    expect(screen.queryByRole('button', { name: 'Use in this project' })).toBeNull()
  })

  it('opens value provenance without offering a check mark that cannot be stored', async () => {
    mount({ projectValues: {
      'example.investment.overnight': { project: { label: 'Example project price', value: 44, unit: 'EUR/MW' } },
    } })
    click((await screen.findByRole('button', { name: 'Investment cost' })).textContent!)
    expect(screen.getByRole('dialog', { name: 'Where this value comes from' })).toBeTruthy()
    expect(screen.getByText('44 EUR/MW')).toBeTruthy()
    expect(screen.getByText('Your value')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'I checked this' })).toBeNull()
    expect(libraryReferencesApi.apply).not.toHaveBeenCalled()
  })

  it('does not reuse an authorized read across library scopes', async () => {
    vi.mocked(readReference).mockResolvedValueOnce(reference)
      .mockRejectedValueOnce(fail(403, 'forbidden', 'Example private detail'))
    const view = mount()
    await screen.findByRole('heading', { name: entry.name })
    view.update({ scope: 'Example other user scope' })
    expect(screen.queryByRole('heading', { name: entry.name })).toBeNull()
    await screen.findByText('This library entry is unavailable.')
    expect(screen.queryByText('Example private detail')).toBeNull()
  })

  it('keeps each figure’s provenance even when the entry includes an assumed figure', async () => {
    vi.mocked(shelvesApi.read).mockImplementation(async () => {
      const mixed = { ...entry, figures: [...entry.figures, { label: 'Example efficiency', value: 0.99, unit: 'per unit', source: 'Example publication' }] }
      const empty = { assumed: 0, sourced: 0, yours: 0, missing: 0, total: 0 }
      return { entries: [mixed], unreadable: 0, counts: {
        equipment: empty, prices: { ...empty, assumed: 1, total: 1 }, series: empty, rules: empty,
      } }
    })
    mount()
    click((await screen.findByRole('button', { name: 'Example efficiency' })).textContent!)
    const value = within(screen.getByRole('dialog', { name: 'Where this value comes from' }))
    expect(value.getByText('Source')).toBeTruthy()
    expect(value.queryByText('Assumed')).toBeNull()
  })

  it('does not attach a different reference’s attribution to the selected shelf entry', async () => {
    vi.mocked(readReference).mockResolvedValue({
      ...reference, reference: { ...reference.reference!, reference_id: 'other-example-release', attribution: 'Other release credit' },
    })
    mount()
    await screen.findByText('This library entry is unavailable.')
    expect(screen.queryByText('Other release credit')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Use in this project' })).toBeNull()
  })

  it('hides saved data when the returned version does not match the selected entry', async () => {
    vi.mocked(readItem).mockResolvedValue({
      ref: { id: 'Example tariff', kind: 'tariff', version: 2, hash: 'unmatched-version' },
      payload: {}, meta: { attribution: 'Other version credit' },
    })
    mount({ id: itemEntry.id })
    await screen.findByText('This library entry is unavailable.')
    expect(screen.queryByText('Other version credit')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Copy and change' })).toBeNull()
  })

  it('preserves saved item licence and attribution as literal text', async () => {
    vi.mocked(readItem).mockResolvedValue({
      ref: { id: 'Example tariff', kind: 'tariff', version: 1, hash: 'example' },
      payload: {}, meta: { licence: '<u>Example stored licence</u>', attribution: 'Example stored attribution',
        source_url: 'javascript:alert(2)' },
    })
    mount({ id: itemEntry.id })
    await screen.findByText('<u>Example stored licence</u>')
    expect(screen.getByText('Example stored attribution')).toBeTruthy()
    expect(screen.queryByRole('link')).toBeNull()
    expect(document.querySelector('u')).toBeNull()
  })

  it('omits Copy and change when there is no atomic create-only handler', async () => {
    mount({ id: itemEntry.id })
    await screen.findByRole('heading', { name: itemEntry.name })
    expect(screen.queryByRole('button', { name: 'Copy and change' })).toBeNull()
  })

  it('copies a supported saved kind only after explicit confirmation', async () => {
    const createCopy = vi.fn(async () => ({ id: 'Example copy', kind: 'tariff' as const, version: 1, hash: 'copy' }))
    vi.mocked(readItem).mockResolvedValue({
      ref: { id: 'Example tariff', kind: 'tariff', version: 1, hash: 'example' },
      payload: { id: 'Example tariff', currency: 'EUR' }, meta: { scope: 'common', licence: 'Example licence' },
    })
    mount({ id: itemEntry.id, targets: { createCopy } })
    click((await screen.findByRole('button', { name: 'Copy and change' })).textContent!)
    fireEvent.change(await screen.findByLabelText('Name of copy'), { target: { value: 'Example copy' } })
    expect(createCopy).not.toHaveBeenCalled()
    click('Save copy')
    await screen.findByText('Copy saved.')
    expect(createCopy).toHaveBeenCalledExactlyOnceWith({
      scope: 'example scope',
      source: { id: 'Example tariff', kind: 'tariff', version: 1, hash: 'example' },
      name: 'Example copy',
      payload: { id: 'Example tariff', name: 'Example copy', currency: 'EUR' },
      meta: { scope: 'org', licence: 'Example licence' },
    })
    expect(libraryApi.putItem).not.toHaveBeenCalled()
  })
})

describe('project application', () => {
  it('blocks writing with no project, view-only access and a held lock', async () => {
    const view = mount({ projectId: null })
    await screen.findByText('Open a project first.')
    expect(screen.queryByRole('button', { name: 'Use in this project' })).toBeNull()
    act(() => useUIStore.setState({ readOnlyReason: 'viewer', readOnly: true }))
    view.update({ projectId: project })
    await screen.findByText('You can view this project. Ask its owner for edit access.')
    expect(screen.queryByRole('button', { name: 'Use in this project' })).toBeNull()
    act(() => useUIStore.setState({ readOnlyReason: 'locked-by-user', readOnly: true }))
    await screen.findByText('Another user is editing this project.')
    expect(screen.queryByRole('button', { name: 'Use in this project' })).toBeNull()
  })

  it('cannot apply before the preview and uses exactly one displayed digest and unit', async () => {
    let show!: (x: ReferencePreview) => void
    vi.mocked(libraryReferencesApi.preview).mockReturnValue(new Promise(resolve => { show = resolve }))
    mount()
    await screen.findByRole('button', { name: 'Use in this project' })
    click('Use in this project')
    await choose()
    click('Use these values')
    expect(libraryReferencesApi.apply).not.toHaveBeenCalled()
    await waitFor(() => expect(libraryReferencesApi.preview).toHaveBeenCalledTimes(1))
    show(card('first'))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    expect(screen.getAllByText(/1\.23456789/).length).toBeGreaterThan(0)
    const submit = screen.getByRole('button', { name: 'Use these values' })
    act(() => { submit.click(); submit.click() })
    await screen.findByText('Example receipt')
    expect(libraryReferencesApi.apply).toHaveBeenCalledTimes(1)
    expect(libraryReferencesApi.apply).toHaveBeenCalledWith({
      component_class: 'Generator', name: 'Example A', technology: 'example', projection_year: 2045, confirm: [], digest: 'first',
    })
    expect(screen.getAllByText('Assumed').length).toBeGreaterThan(0)
  })

  it('waits for the new unit’s preview when the unit changes', async () => {
    let show!: (x: ReferencePreview) => void
    vi.mocked(libraryReferencesApi.preview).mockResolvedValueOnce(card('first'))
      .mockReturnValueOnce(new Promise(resolve => { show = resolve }))
    mount()
    await screen.findByRole('button', { name: 'Use in this project' })
    click('Use in this project')
    await choose()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    await choose('Example B')
    click('Use these values')
    expect(libraryReferencesApi.apply).not.toHaveBeenCalled()
    show(card('unit-b', 'Example B'))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    await waitFor(() => expect(libraryReferencesApi.apply).toHaveBeenCalledWith(expect.objectContaining({ name: 'Example B', digest: 'unit-b' })))
  })

  it('re-previews an answered question and stale digest without applying automatically', async () => {
    const needs = card('unconfirmed', 'Example A', ['money_year'])
    vi.mocked(libraryReferencesApi.preview).mockResolvedValueOnce({ ...needs, card: null, missing: ['money_year'] })
      .mockResolvedValueOnce(card('answered', 'Example A', ['money_year'])).mockResolvedValueOnce(card('fresh'))
    vi.mocked(libraryReferencesApi.apply).mockRejectedValueOnce(fail(409, 'edit_preview_stale', 'Example values changed'))
    mount({ unitId: 'Example A' })
    click((await screen.findByRole('button', { name: 'Use in this project' })).textContent!)
    fireEvent.click(await screen.findByLabelText('Example question'))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    await screen.findByText('Example values changed')
    expect(libraryReferencesApi.preview).toHaveBeenCalledTimes(3)
    expect(libraryReferencesApi.apply).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    await waitFor(() => expect(libraryReferencesApi.apply).toHaveBeenLastCalledWith(expect.objectContaining({ digest: 'fresh' })))
  })

  it('shows native reference values and puts note rows below the changes table', async () => {
    vi.mocked(libraryReferencesApi.preview).mockResolvedValueOnce(windUnconfirmed).mockResolvedValueOnce(windConfirmed)
    mount({ unitId: 'Example A' })
    click((await screen.findByRole('button', { name: 'Use in this project' })).textContent!)
    fireEvent.click(await screen.findByLabelText(windUnconfirmed.needs[0].text))
    const table = await screen.findByRole('table', { name: 'Changes to the project' })
    expect(within(table).getAllByRole('row')).toHaveLength(4)
    expect(within(table).getByRole('row', { name: /Overnight cost/ }).textContent).toContain('Money year: 2020')
    for (const row of windConfirmed.card!.rows.filter(row => row.role === 'note')) {
      expect(screen.getByText(row.note!)).toBeTruthy()
      expect(within(table).queryByText(row.note!)).toBeNull()
    }
    expect(within(screen.getByRole('dialog')).getAllByText(/CC-BY-4\.0/)).toHaveLength(1)
  })

  it('clears the previous confirmation before requesting a new preview after refusal', async () => {
    const changed = windUnconfirmed.needs[0].text.replace(/2025/g, '2035')
    vi.mocked(libraryReferencesApi.preview).mockResolvedValueOnce(windUnconfirmed)
      .mockResolvedValueOnce(windConfirmed)
      .mockResolvedValueOnce({ ...windUnconfirmed, needs: [{ ...windUnconfirmed.needs[0], text: changed }] })
    vi.mocked(libraryReferencesApi.apply).mockRejectedValueOnce(fail(409, 'edit_preview_stale', 'Example values changed'))
    mount({ unitId: 'Example A' })
    click((await screen.findByRole('button', { name: 'Use in this project' })).textContent!)
    fireEvent.click(await screen.findByLabelText(windUnconfirmed.needs[0].text))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    const checkbox = await screen.findByRole('checkbox', { name: changed })
    expect((checkbox as HTMLInputElement).checked).toBe(false)
    expect(libraryReferencesApi.preview).toHaveBeenLastCalledWith(expect.objectContaining({ confirm: [] }))
    expect(screen.getByRole('button', { name: 'Use these values' }).getAttribute('aria-disabled')).toBe('true')
    expect(libraryReferencesApi.apply).toHaveBeenCalledTimes(1)
  })

  it('cannot submit the old preview during the handoff to another project', async () => {
    mount({ unitId: 'Example A' })
    click((await screen.findByRole('button', { name: 'Use in this project' })).textContent!)
    const submit = screen.getByRole('button', { name: 'Use these values' })
    await waitFor(() => expect(submit.hasAttribute('aria-disabled')).toBe(false))
    act(() => {
      useUIStore.setState({ projectSwitchInProgress: true })
      submit.click()
    })
    expect(libraryReferencesApi.apply).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('clears the modal and discards the old preview when the project switches', async () => {
    const view = mount({ unitId: 'Example A' })
    await screen.findByRole('button', { name: 'Use in this project' })
    click('Use in this project')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    act(() => useUIStore.setState({ currentProject: 'Example other project' }))
    view.update({ projectId: 'Example other project' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(libraryReferencesApi.apply).not.toHaveBeenCalled()
  })

  it('hands the exact receipt to the guarded undo owner after an explicit click', async () => {
    const undoReceipt = vi.fn(async () => {})
    mount({ unitId: 'Example A', targets: { undoReceipt } })
    click((await screen.findByRole('button', { name: 'Use in this project' })).textContent!)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    await screen.findByRole('button', { name: 'Undo' })
    expect(undoReceipt).not.toHaveBeenCalled()
    click('Undo')
    await screen.findByText('The library change was undone.')
    expect(undoReceipt).toHaveBeenCalledExactlyOnceWith(project, applied('first').receipt)
  })

  it('preserves the verified result when a caller’s follow-up fails', async () => {
    const onApplied = vi.fn(() => { throw Error('Example private callback error') })
    mount({ unitId: 'Example A', targets: { onApplied } })
    click((await screen.findByRole('button', { name: 'Use in this project' })).textContent!)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    await screen.findByText('Values applied')
    expect(screen.queryByText('Example private callback error')).toBeNull()
  })

  it('shows the server’s permission refusal and does not retry it', async () => {
    vi.mocked(libraryReferencesApi.apply).mockRejectedValue(fail(403, 'viewer_read_only', 'Example viewer refusal'))
    mount({ unitId: 'Example A' })
    await screen.findByRole('button', { name: 'Use in this project' })
    click('Use in this project')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use these values' }).hasAttribute('aria-disabled')).toBe(false))
    click('Use these values')
    await screen.findByText('Example viewer refusal')
    expect(libraryReferencesApi.apply).toHaveBeenCalledTimes(1)
  })
})
