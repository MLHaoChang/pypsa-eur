// "Save to Library" for contracts and connection agreements (SCU 05, L1).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { libraryApi } from '../../../api/commercial'
import { PLACEHOLDER_MARK } from './contractModel'
import { SaveToLibrary, libraryMeta, libraryPayload } from './SaveToLibrary'
import { refusalWords, savedWords } from './libraryWords'

vi.mock('../../../api/commercial', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/commercial')>()
  return { ...actual, libraryApi: { ...actual.libraryApi, putItem: vi.fn(), listItems: vi.fn() } }
})
const put = vi.mocked(libraryApi.putItem)
const list = vi.mocked(libraryApi.listItems)
afterEach(() => { cleanup(); vi.clearAllMocks() })

const PPA = { type: 'ppa', id: 'ppa1', price: 60, tenor_years: 15, asset_ids: ['pv'],
  library_ref: { kind: 'contract', id: 'x', version: 1, hash: 'h' } }
const show = () => render(
  <QueryClientProvider client={new QueryClient()}>
    <SaveToLibrary kind="contract" what="PPA ppa1" item={PPA} suggest="ppa1" />
  </QueryClientProvider>)
const button = () => screen.getByRole('button', { name: 'Save PPA ppa1 to the Library' }) as HTMLButtonElement
const REF = (version: number) => ({ kind: 'contract', id: 'My PPA', version, hash: 'h2' }) as never

describe('SaveToLibrary', () => {
  it('leaves the pin out and turns this project\'s assets into the fill-in marker', () => {
    expect(libraryPayload(PPA)).toEqual({ type: 'ppa', id: 'ppa1', price: 60, tenor_years: 15,
      asset_ids: [`${PLACEHOLDER_MARK}asset`] })
    expect(libraryPayload({ ...PPA, asset_ids: [] }).asset_ids).toEqual([])
    expect(libraryPayload({ type: 'dr', load_ids: ['l1', 'l2'] })).toEqual({ type: 'dr', load_ids: [`${PLACEHOLDER_MARK}load`] })
  })
  it('saves a new item under the user\'s name and says so', async () => {
    list.mockResolvedValue([]); put.mockResolvedValue(REF(1))
    show()
    fireEvent.change(screen.getByLabelText('Library name for PPA ppa1'), { target: { value: ' My PPA ' } })
    fireEvent.click(button())
    await waitFor(() => expect(screen.getByRole('status').textContent)
      .toBe('Saved to the Library as “My PPA”, version 1. Everyone in your organisation can use it.'))
    expect(put.mock.calls[0].slice(0, 2)).toEqual(['contract', 'My PPA'])
  })
  it('says a changed re-save made a new version, and an unchanged one changed nothing', async () => {
    list.mockResolvedValue([{ kind: 'contract', id: 'ppa1', version: 1, hash: 'a' }] as never)
    put.mockResolvedValue({ kind: 'contract', id: 'ppa1', version: 2, hash: 'b' } as never)
    show(); fireEvent.click(button())
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('version 2 (a new version of an existing item)'))
    expect(screen.getByRole('status').textContent).toContain('. Projects that picked an earlier version keep it until you update them.')
    expect(savedWords('ppa1', { version: 2 }, 2)).toBe(
      'Nothing changed: “ppa1” is already in the Library as version 2. Everyone in your organisation can use it.')
  })
  it('shows the server refusal as an error and saves nothing', async () => {
    list.mockResolvedValue([]); put.mockRejectedValue({ response: { data: { detail: 'invalid contract: price: Field required' } } })
    show(); fireEvent.click(button())
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('Not saved to the Library: give PPA ppa1 its price first.'))
  })
  it('refuses a name with a slash in words, before any request', async () => {
    show()
    fireEvent.change(screen.getByLabelText('Library name for PPA ppa1'), { target: { value: 'a/b' } })
    fireEvent.click(button())
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('no “/”, “?” or “#”'))
    expect(put).not.toHaveBeenCalled()
  })
  it('words other refusals as plain sentences with no key and no server text', () => {
    const f = (k: string) => ({ import_cap_mw: { label: 'import cap' }, tenor_years: { label: 'tenor (years)', hint: '1 or more' } } as Record<string, { label: string; hint?: string }>)[k] ?? null
    expect(refusalWords('invalid connection_agreement: import_cap_mw: Field required', 'the connection agreement', f))
      .toBe('Not saved to the Library: give the connection agreement its import cap first.')
    expect(refusalWords('invalid contract: tenor_years: Input should be greater than 0', 'PPA ppa1', f))
      .toBe('Not saved to the Library: the tenor of PPA ppa1 is not valid. It must be 1 or more.')
    const generic = 'Not saved to the Library: the Library refused it. Check the fields and save again.'
    expect(refusalWords('invalid contract: some_internal_key: Field required', 'PPA ppa1', f)).toBe(generic)
    expect(refusalWords('boom', 'PPA ppa1', f)).toBe(generic)
  })
  it('carries the illustrative label when an untouched illustrative value is saved, and not otherwise', () => {
    expect(libraryMeta([])).toEqual({})
    const m = libraryMeta(['price', 'strike'])
    expect(m.source).toBe('illustrative')
    expect(m.notes).toContain('illustrative:true')
    expect(String((m.notes as string[])[1])).toContain('price, strike')
  })
  it('sends that meta with the save', async () => {
    list.mockResolvedValue([]); put.mockResolvedValue(REF(1))
    render(<QueryClientProvider client={new QueryClient()}>
      <SaveToLibrary kind="contract" what="PPA ppa1" item={PPA} suggest="ppa1" illustrative={['price']} /></QueryClientProvider>)
    fireEvent.click(button())
    await waitFor(() => expect(put).toHaveBeenCalled())
    expect((put.mock.calls[0][3] as { source: string }).source).toBe('illustrative')
  })
  it('needs a name', () => {
    show()
    fireEvent.change(screen.getByLabelText('Library name for PPA ppa1'), { target: { value: '  ' } })
    expect(button().disabled).toBe(true)
  })
})

// Parity (UX standing rule): the connection agreement's refusal words are the editor's own, "kind" included.
describe('connection agreement words', () => {
  it('SaveToLibrary uses the very labels the editor renders', async () => {
    const { CONNECTION_LABELS } = await import('./contractModel')
    expect(CONNECTION_LABELS.kind).toBe('kind')
    put.mockRejectedValue({ response: { data: { detail: 'invalid connection_agreement: kind: Field required' } } })
    list.mockResolvedValue([])
    render(<QueryClientProvider client={new QueryClient()}>
      <SaveToLibrary kind="connection_agreement" what="the connection agreement" item={{ import_cap_mw: 5 }} suggest="c" /></QueryClientProvider>)
    fireEvent.click(screen.getByRole('button', { name: 'Save the connection agreement to the Library' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent)
      .toBe('Not saved to the Library: give the connection agreement its kind first.'))
  })
})
