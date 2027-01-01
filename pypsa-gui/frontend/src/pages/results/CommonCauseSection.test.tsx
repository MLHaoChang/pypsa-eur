// DC chain 72: the Expert common-cause groups editor (UX 50's layout).
import { DIAGRAM_NEEDS_WORDS } from './diagramRefusal'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CommonCauseSection, {
  BETA_LABEL, CC_LINK_LABEL, ccFixAction, ccRefusal, cannotJoinLines, NO_DIAGRAM_WORDS, openCommonCause, STALE_WORDS, summaryWords,
} from './CommonCauseSection'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getCommonCause: vi.fn(), putCommonCause: vi.fn() } }
})

const KINDS = ['gas_supply', 'shared_switchgear', 'shared_cooling']
const gas = { name: 'gas', kind: 'gas_supply', members: ['genset_1', 'genset_2'], beta: 0.1 }
const payload = (o: Record<string, unknown> = {}) => ({
  version: 3, groups: [gas], kinds: KINDS, max_groups: 10, saved: true, unknown_members: {},
  candidates: [{ name: 'genset_1', why: null }, { name: 'genset_2', why: null },
    { name: 'ups_1', why: 'is in a standby block' }],
  ...o,
})
const refusal = (status: number, error_kind: string, message = 'm') =>
  new AxiosError('x', String(status), undefined, undefined,
    { status, data: { detail: { error_kind, message } }, statusText: '', headers: {}, config: { headers: new AxiosHeaders() } })

function renderIt() {
  useUIStore.setState({ uiMode: 'expert', currentProject: 'P' } as never)
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <CommonCauseSection /></QueryClientProvider>)
}
async function openIt() {
  fireEvent.click(await screen.findByRole('button', { name: /Common-cause groups/ }))
}
beforeEach(() => {
  vi.mocked(resultsApi.getCommonCause).mockReset()
  vi.mocked(resultsApi.putCommonCause).mockReset()
})
afterEach(cleanup)

describe('CommonCauseSection', () => {
  it('is folded with a counted summary', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    renderIt()
    const head = await screen.findByRole('button', { name: 'Common-cause groups · 1 group' })
    expect(head.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByTestId('cc-groups')).toBeNull()
    expect(summaryWords(payload({ groups: [] }) as never)).toBe('Common-cause groups · 0 groups')
  })
  it('shows the beta label, kinds in words and a membership grid with the element column fixed', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    renderIt(); await openIt()
    expect(screen.getByRole('columnheader', { name: BETA_LABEL })).toBeTruthy()
    expect(BETA_LABEL).toBe('Beta (0 to below 1)')
    expect((screen.getByLabelText('Group 1 kind') as HTMLSelectElement).selectedOptions[0].textContent).toBe('Gas supply')
    const grid = screen.getByTestId('cc-grid')
    expect(grid.className).toContain('overflow-auto')
    const rowHead = within(grid).getByRole('rowheader', { name: /Genset 1/ })
    expect(rowHead.className).toContain('sticky')
    expect(rowHead.className).toContain('left-0')
    expect((screen.getByLabelText(/genset.1 in gas/i) as HTMLInputElement).checked).toBe(true)
    const ups = screen.getByLabelText(/ups.1 in gas/i) as HTMLInputElement
    expect(ups.disabled).toBe(true)
    // UX (51) 1: the reason is visible text, not a tooltip.
    expect(within(grid).getByRole('rowheader', { name: /Ups 1/ }).getAttribute('title')).toBeNull()
    expect(screen.getByTestId('cc-cannot-join').textContent).toBe('Cannot join: Ups 1. It is in a standby block.')
  })
  it('disables Add at the cap and says so', async () => {
    const ten = Array.from({ length: 10 }, (_, i) => ({ ...gas, name: `g${i}` }))
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload({ groups: ten }) as never)
    renderIt(); await openIt()
    expect((screen.getByTestId('cc-add') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('Up to 10 groups.')).toBeTruthy()
  })
  it('saves against the version it read', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload({ groups: [] }) as never)
    vi.mocked(resultsApi.putCommonCause).mockResolvedValue({ version: 4, groups: [] } as never)
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('cc-add'))
    fireEvent.change(screen.getByLabelText(`Group 1 ${BETA_LABEL}`), { target: { value: '0.25' } })
    fireEvent.click(screen.getByLabelText(/genset.1 in group 1/i))
    fireEvent.click(screen.getByLabelText(/genset.2 in group 1/i))
    fireEvent.click(screen.getByTestId('cc-save'))
    await waitFor(() => expect(resultsApi.putCommonCause).toHaveBeenCalledWith(3, [
      { name: 'Group 1', kind: 'gas_supply', members: ['genset_1', 'genset_2'], beta: 0.25 }], false))
  })
  it('a 409 asks for a reload, and the reload clears it', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putCommonCause).mockRejectedValue(refusal(409, 'cc_version_changed'))
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('cc-save'))
    expect((await screen.findByTestId('cc-stale')).textContent).toContain(STALE_WORDS)
    expect(STALE_WORDS).toBe('The groups changed since you opened them. Reload shows them and drops your unsaved changes.')
    expect((screen.getByTestId('cc-save') as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }))
    await waitFor(() => expect(screen.queryByTestId('cc-stale')).toBeNull())
  })
  it('a 422 shows the backend message', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putCommonCause).mockRejectedValue(
      refusal(422, 'cc_beta_out_of_range', 'group gas: beta 1 must be in [0, 1)'))
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('cc-save'))
    expect((await screen.findByTestId('cc-problem')).textContent).toBe('group gas: beta 1 must be in [0, 1)')
  })
  it('an unreadable file offers a replacement', async () => {
    vi.mocked(resultsApi.getCommonCause).mockRejectedValue(
      refusal(422, 'cc_sidecar_unreadable', 'The saved common-cause groups cannot be read (not JSON).'))
    vi.mocked(resultsApi.putCommonCause).mockResolvedValue({ version: 1, groups: [] } as never)
    renderIt(); await openIt()
    expect((await screen.findByTestId('cc-unreadable')).textContent).toContain('cannot be read (not JSON)')
    fireEvent.click(screen.getByRole('button', { name: 'Replace with no groups' }))
    // UX (51) 3: a confirm naming what goes; Cancel leaves the file alone.
    expect(screen.getByTestId('cc-replace-confirm').textContent).toContain('deletes the saved groups file')
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(resultsApi.putCommonCause).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Replace with no groups' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete and start empty' }))
    await waitFor(() => expect(resultsApi.putCommonCause).toHaveBeenCalledWith(0, [], true))
  })
  it('an unsaved project cannot save', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload({ saved: false, version: 0, groups: [] }) as never)
    renderIt(); await openIt()
    expect(screen.getByTestId('cc-not-saved')).toBeTruthy()
    expect((screen.getByTestId('cc-save') as HTMLButtonElement).disabled).toBe(true)
  })
  it('reads only cc_ kinds as group refusals', () => {
    expect(ccRefusal(refusal(422, 'cc_member_refused', 'x'))).toEqual({ kind: 'cc_member_refused', message: 'x' })
    expect(ccRefusal(refusal(422, 'network_busy'))).toBeNull()
    expect(ccRefusal(new Error('x'))).toBeNull()
  })
  it('names members no longer in the diagram, and Remove them drops only those', async () => {
    const g = { ...gas, members: ['genset_1', 'genset_9'] }
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(
      payload({ groups: [g], unknown_members: { gas: ['genset_9'] } }) as never)
    vi.mocked(resultsApi.putCommonCause).mockResolvedValue({ version: 4, groups: [] } as never)
    renderIt()
    expect(await screen.findByRole('button', { name: /1 group · 1 needs fixing/ })).toBeTruthy()
    await openIt()
    const box = await screen.findByTestId('cc-unknown')
    // UX (51) 2: the alert is the sentence only; the button sits outside it.
    const alert = within(box).getByRole('alert')
    expect(alert.textContent).toContain('“gas” names elements no longer in the diagram: Genset 9.')
    expect(within(alert).queryByRole('button')).toBeNull()
    fireEvent.click(within(box).getByRole('button', { name: 'Remove them' }))
    expect(screen.queryByTestId('cc-unknown')).toBeNull()
    fireEvent.click(screen.getByTestId('cc-save'))
    await waitFor(() => expect(resultsApi.putCommonCause).toHaveBeenCalledWith(
      3, [{ ...gas, members: ['genset_1'] }], false))
  })
  it('a renamed draft still names its missing members', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(
      payload({ groups: [{ ...gas, members: ['genset_9'] }], unknown_members: { gas: ['genset_9'] } }) as never)
    renderIt(); await openIt()
    fireEvent.change(await screen.findByLabelText('Group 1 name'), { target: { value: 'Gas A' } })
    expect(screen.getByTestId('cc-unknown').textContent).toContain('“Gas A” names elements no longer in the diagram: Genset 9.')
  })
  it.each([
    ['cc_no_diagram', `${NO_DIAGRAM_WORDS} ${DIAGRAM_NEEDS_WORDS}`],
    ['cc_diagram_invalid', 'the diagram has two critical loads'],
  ])('a %s read shows the diagram state, with no replace', async (kind, words) => {
    vi.mocked(resultsApi.getCommonCause).mockRejectedValue(refusal(422, kind, 'the diagram has two critical loads'))
    renderIt(); await openIt()
    expect(await screen.findByText(words)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Replace with no groups' })).toBeNull()
  })
  it.each(['cc_lock_unsafe', 'cc_no_project_folder'])('a %s read shows its message and offers no replace', async kind => {
    vi.mocked(resultsApi.getCommonCause).mockRejectedValue(refusal(409, kind, 'The lock file links outside the folder.'))
    renderIt(); await openIt()
    expect((await screen.findByTestId('cc-refused')).textContent).toBe('The lock file links outside the folder.')
    expect(screen.queryByRole('button', { name: 'Replace with no groups' })).toBeNull()
  })
  it('an unknown-schema file offers a replacement', async () => {
    vi.mocked(resultsApi.getCommonCause).mockRejectedValue(refusal(409, 'cc_sidecar_schema_unknown', 'schema 2'))
    renderIt(); await openIt()
    expect(await screen.findByRole('button', { name: 'Replace with no groups' })).toBeTruthy()
  })
  it.each([
    ['cc_name_repeated', 'group Gas: name used twice'],
    ['cc_member_repeated', 'group gas: genset_1 listed twice'],
  ])('a %s save shows the backend message', async (kind, msg) => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putCommonCause).mockRejectedValue(refusal(422, kind, msg))
    renderIt(); await openIt()
    fireEvent.click(await screen.findByTestId('cc-save'))
    expect((await screen.findByTestId('cc-problem')).textContent).toBe(msg)
  })
  it('points FMECA and RBD refusals to the editor only when the editor can fix them', () => {
    expect(ccFixAction({ kind: 'cc_member_not_in_diagram' })?.label).toBe(CC_LINK_LABEL)
    expect(ccFixAction({ kind: 'cc_sidecar_unreadable' })?.label).toBe('Common-cause groups ›')
    expect(ccFixAction({ kind: 'cc_lock_unsafe' })).toBeUndefined()
    expect(ccFixAction({ kind: 'cc_no_project_folder' })).toBeUndefined()
  })
  it('a refetch never overwrites unsaved drafts; a newer version marks them stale', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    useUIStore.setState({ uiMode: 'expert', currentProject: 'P' } as never)
    render(<QueryClientProvider client={client}><CommonCauseSection /></QueryClientProvider>)
    await openIt()
    fireEvent.change(await screen.findByLabelText('Group 1 name'), { target: { value: 'gas mine' } })
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload({ version: 5, groups: [{ ...gas, beta: 0.4 }] }) as never)
    await act(() => client.invalidateQueries())
    await waitFor(() => expect(screen.getByTestId('cc-stale')).toBeTruthy())
    expect((screen.getByLabelText('Group 1 name') as HTMLInputElement).value).toBe('gas mine')
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }))
    await waitFor(() => expect((screen.getByLabelText('Group 1 name') as HTMLInputElement).value).toBe('gas'))
    expect((screen.getByLabelText(`Group 1 ${BETA_LABEL}`) as HTMLInputElement).value).toBe('0.4')
  })
  it('saves against the version the drafts were read at', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putCommonCause).mockRejectedValue(refusal(409, 'cc_version_changed'))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    useUIStore.setState({ uiMode: 'expert', currentProject: 'P' } as never)
    render(<QueryClientProvider client={client}><CommonCauseSection /></QueryClientProvider>)
    await openIt()
    fireEvent.change(await screen.findByLabelText('Group 1 name'), { target: { value: 'gas mine' } })
    fireEvent.click(screen.getByTestId('cc-save'))
    await waitFor(() => expect(resultsApi.putCommonCause).toHaveBeenCalledWith(3, [{ ...gas, name: 'gas mine' }], false))
  })
  it('the pointer unfolds the box and scrolls to it', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    renderIt()
    const head = await screen.findByRole('button', { name: /Common-cause groups/ })
    expect(head.getAttribute('aria-expanded')).toBe('false')
    act(() => openCommonCause())
    await waitFor(() => expect(head.getAttribute('aria-expanded')).toBe('true'))
    expect(scroll).toHaveBeenCalled()
  })
  it('a link from another page unfolds the box and scrolls to it once it is on screen', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    useUIStore.setState({ resultsSectionRequest: 'common_cause' } as never)
    renderIt()
    const head = await screen.findByRole('button', { name: /Common-cause groups/ })
    await waitFor(() => expect(head.getAttribute('aria-expanded')).toBe('true'))
    expect(scroll).toHaveBeenCalled()
    expect(useUIStore.getState().resultsSectionRequest).toBeNull()
  })
  it('folds a long list of missing members behind Show all', async () => {
    const lost = Array.from({ length: 7 }, (_, k) => `old_${k}`)
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(
      payload({ groups: [{ ...gas, members: lost }], unknown_members: { gas: lost } }) as never)
    renderIt(); await openIt()
    const alert = within(await screen.findByTestId('cc-unknown')).getByRole('alert')
    expect(alert.textContent).toContain('Old 4 (2 more).')
    expect(alert.textContent).not.toContain('Old 5')
    fireEvent.click(screen.getByRole('button', { name: 'Show all' }))
    expect(within(screen.getByTestId('cc-unknown')).getByRole('alert').textContent).toContain('Old 6.')
  })
  it('says Saved. after a save, without a version, until the next edit', async () => {
    vi.mocked(resultsApi.getCommonCause).mockResolvedValue(payload() as never)
    vi.mocked(resultsApi.putCommonCause).mockResolvedValue({ version: 4, groups: [gas] } as never)
    renderIt(); await openIt()
    fireEvent.click(screen.getByTestId('cc-save'))
    expect((await screen.findByTestId('cc-saved')).textContent).toBe('Saved.')
    expect(screen.getByTestId('cc-section').textContent).not.toMatch(/version|\b4\b/i)
    fireEvent.change(screen.getByLabelText('Group 1 name'), { target: { value: 'gas b' } })
    expect(screen.queryByTestId('cc-saved')).toBeNull()
  })
  it('one visible line per distinct cannot-join reason', () => {
    expect(cannotJoinLines([
      { name: 'ups_1', why: 'is in a standby block' }, { name: 'ups_2', why: 'is in a standby block' },
      { name: 'bus_a', why: 'is not a failure element.' }, { name: 'g', why: null },
    ])).toEqual(['Cannot join: Ups 1, Ups 2. Each is in a standby block.', 'Cannot join: Bus a. It is not a failure element.'])
  })
})
