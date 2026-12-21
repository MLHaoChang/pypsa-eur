import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { EditCardTable, editCardHeader, editCardWords, HEADLINE_CAP, type EditCard } from './EditCard'
import { ConfirmationCard } from './ConfirmationCard'
import AssistantResultCard from './AssistantResultCard'
import { useChatStore } from '../store/chatStore'
import { useUIStore } from '../store/uiStore'
import { postChatConfirm } from '../api/chat'

vi.mock('../api/chat', () => ({ postChatConfirm: vi.fn().mockResolvedValue({ ok: true }) }))

const typed = { component_class: 'Line', name: 'L2', field: 's_nom', label: 'Rating', old: 300, new: 400,
  unit: 'MVA', role: 'typed' }
const card = { version: 1, kind: 'parameter_edit', tool: 'update_component', complete: true,
  says: 'L2 s_nom 300 → 400 MVA', digest: 'd'.repeat(64), rows: [typed, { component_class: 'Line', name: 'L2',
    field: 'capital_cost', label: 'Capital cost', old: 10, new: 12, unit: 'EUR/MVA/yr', role: 'derived' }] }

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ assistantDockOpen: true, uiMode: 'expert', projectMismatch: null })
  useChatStore.setState({ sessionId: 'session-1', pending: {
    tool_use_id: 'call-1', tool_name: 'update_component',
    args: { component_class: 'Line', name: 'L2', attrs: { s_nom: 400 } }, safety_tier: 'write',
    confirmation_token: 'token-1', ttl_seconds: 300, expires_at_epoch_ms: Date.now() + 300_000, edit_card: card,
  } })
})
afterEach(cleanup)

it.each([['expert', 'Rating'], ['guided', 'Rating']] as const)('shows old → new in %s mode', async (uiMode, field) => {
  useUIStore.setState({ uiMode })
  render(<ConfirmationCard />)
  const rows = within(screen.getByRole('table', { name: 'Changes to apply' })).getAllByRole('row')
  expect(within(rows[1]).getAllByRole('cell').map(c => c.textContent)).toEqual(["Line “L2”", field, '300', '400', 'MVA'])
  expect(rows[2].textContent).toContain('Follows from the change, read-only')
  expect(screen.getByTestId('chat-edit-header').textContent).toBe("Line “L2”")
  await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
  expect(postChatConfirm).toHaveBeenCalledWith('session-1', { token: 'token-1', decision: 'approve' })
})

it('the project token is bound, not shown (LG-17a)', () => {
  const pending = useChatStore.getState().pending!
  const token = 'a1b2c3d4e5f60718'
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, project: token } } })
  render(<ConfirmationCard />)
  const rows = within(screen.getByRole('table', { name: 'Changes to apply' })).getAllByRole('row')
  expect(rows).toHaveLength(3)
  expect(document.body.textContent).not.toContain(token)
  expect(document.body.textContent?.toLowerCase()).not.toContain('project')
})

it('a malformed card cannot be approved but can be denied', async () => {
  const pending = useChatStore.getState().pending!
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows: [] } } })
  render(<ConfirmationCard />)
  expect(screen.getByRole('alert').textContent).toContain('old and new values of this change are unavailable')
  expect((screen.getByRole('button', { name: 'Approve' }) as HTMLButtonElement).disabled).toBe(true)
  await userEvent.click(screen.getByRole('button', { name: 'Deny' }))
  expect(postChatConfirm).toHaveBeenCalledWith('session-1', { token: 'token-1', decision: 'deny' })
})

it('the receipt says read back, stale results and offers undo', async () => {
  const onRequest = vi.fn()
  const receipt = { version: 1, digest: card.digest, outcome: 'verified', says: card.says, results_stale: true,
    rows: [{ ...typed, readback: 400 }], undo: { tool: 'undo_last', available: true } }
  render(<AssistantResultCard result={{ name: 'L2', _edit_receipt: receipt }} disabled={false} onRequest={onRequest} />)
  expect(screen.getByTestId('chat-edit-receipt').textContent).toContain('L2 s_nom 300 → 400 MVA. Read back')
  expect(screen.getByTestId('chat-edit-stale').textContent)
    .toBe('Results are now out of date: they were computed before this change.')
  await userEvent.click(screen.getByTestId('chat-edit-undo'))
  expect(onRequest).toHaveBeenCalledWith('Undo that change with undo_last.')
})

it('an uncertain receipt never reads as success', () => {
  const receipt = { version: 1, digest: card.digest, outcome: 'uncertain', says: card.says, results_stale: false,
    rows: [{ ...typed, readback: 300 }], undo: { tool: 'undo_last', available: false } }
  render(<AssistantResultCard result={{ _edit_receipt: receipt }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('chat-edit-receipt').textContent).toContain('does not show the expected values')
  expect(screen.queryByTestId('chat-edit-undo')).toBeNull()
})

it('a note row states the rule without inventing values', () => {
  const pending = useChatStore.getState().pending!
  const note = { component_class: 'Store', name: 'H2 tank', field: 'overnight_cost', label: 'overnight_cost',
    old: null, new: null, unit: '', role: 'note', note: 'Annualised by PyPSA at solve time: overnight_cost × annuity' }
  const stored = { ...typed, component_class: 'Store', name: 'H2 tank', field: 'overnight_cost', old: null,
    new: 150000, unit: 'EUR/MWh', display: { old: null, new: 150, unit: 'EUR/kWh' } }
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows: [stored, note] } } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-edit-display').textContent).toBe('stored as 150000 EUR/MWh')
  // The display unit leads; an unset old value reads in words, an unbounded one as "no limit".
  expect(screen.getAllByTestId('chat-edit-row-typed')[0].textContent).toContain('not set150EUR/kWh')
  expect(screen.getByTestId('chat-edit-row-note').textContent).toContain('Annualised by PyPSA at solve time')
  expect(screen.getByTestId('chat-edit-row-note').textContent).not.toContain('Empty')
})

it('a Settings row names the unit alone and shows the rounded value without a stored-as line', () => {
  const pending = useChatStore.getState().pending!
  const gfm = { component_class: 'Settings', name: 'BESS_NEW', field: 'tau_f_s', label: 'Frequency filter time τ_f',
    old: 0.1, new: 0.526130756579, unit: 's', role: 'typed', display: { old: 0.1, new: 0.526, unit: 's' } }
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows: [gfm] } } })
  render(<ConfirmationCard />)
  const row = screen.getAllByTestId('chat-edit-row-typed')[0]
  expect(row.textContent).toContain('BESS_NEW')
  expect(row.textContent).not.toMatch(/Settings|0\.5261/)
  expect(screen.getByTestId('chat-edit-header').textContent).toBe('BESS_NEW')
  expect(screen.queryByTestId('chat-edit-display')).toBeNull()
})

it.each([['expert', 'full', 'rolling'], ['guided', 'Full LP', 'Rolling horizon']] as const)(
  'a solver card (OJ-44) in %s mode: values, a "—" old value that did not apply, the note under the table',
  (uiMode, oldWord, newWord) => {
    useUIStore.setState({ uiMode })
    const pending = useChatStore.getState().pending!
    const strategy = { component_class: 'Settings', name: 'Solver settings', field: 'solve_strategy',
      label: 'Solve strategy', old: 'full', new: 'rolling', unit: '', role: 'typed',
      words: { old: 'Full LP', new: 'Rolling horizon' } }
    const horizon = { component_class: 'Settings', name: 'Solver settings', field: 'rolling_horizon',
      label: 'Horizon', old: 168, new: 24, unit: 'snapshots', role: 'typed', old_applies: false }
    const note = { component_class: '', name: '', field: 'solve_strategy', label: 'solve_strategy', old: null,
      new: null, unit: '', role: 'note', note: 'Rolling dispatch solves the horizon in windows.' }
    useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows: [strategy, horizon, note] } } })
    render(<ConfirmationCard />)
    const [s, h] = screen.getAllByTestId('chat-edit-row-typed').map(r => within(r).getAllByRole('cell').map(c => c.textContent))
    expect(s.slice(2, 4)).toEqual([oldWord, newWord])
    expect(h.slice(2, 5)).toEqual(['\u2014', '24', 'snapshots'])
    expect(screen.queryByTestId('chat-edit-row-note')).toBeNull()
    expect(screen.getByTestId('chat-edit-card-note').textContent).toBe('Rolling dispatch solves the horizon in windows.')
  })

it('a component the change creates reads as created, not as true/false', () => {
  const pending = useChatStore.getState().pending!
  const created = { component_class: 'Carrier', name: 'AC', field: 'exists', label: 'exists', old: false, new: true,
    unit: '', role: 'follows' }
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows: [typed, created] } } })
  render(<ConfirmationCard />)
  const row = screen.getAllByTestId('chat-edit-row-follows')[0]
  expect(row.textContent).toContain('Created by this change')
  expect(row.textContent).toContain('absent')
  expect(row.textContent).toContain('present')
  expect(row.textContent).not.toContain('true')
})

it('names the flow section and shows the field in Properties without leaving the chat (PR-2)', async () => {
  const pending = useChatStore.getState().pending!
  const target = { section: 'connection', panel: null, component: 'Line', entity: 'L2', field: 's_nom' }
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card,
    section: { id: 'connection', label: 'Connection & grid' }, rows: [{ ...typed, target }] } } })
  useUIStore.setState({ selectedComponent: null, activeSlidePanel: null, assistantDockOpen: true })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-edit-header').textContent).toBe("Connection & grid \u203a Line “L2”")
  await userEvent.click(screen.getByTestId('chat-edit-show'))
  expect(useUIStore.getState().selectedComponent).toEqual({ type: 'Line', name: 'L2' })
  expect(useUIStore.getState().activeSlidePanel).toBeNull()
  expect(useUIStore.getState().assistantDockOpen).toBe(true)
})

it('the receipt says the section state only when it changed (PR-2)', () => {
  const base = { version: 1, digest: card.digest, outcome: 'verified', says: card.says, results_stale: false,
    rows: [{ ...typed, readback: 400 }], undo: { tool: 'undo_last', available: false } }
  const { rerender } = render(<AssistantResultCard result={{ _edit_receipt: { ...base,
    section: { id: 'connection', label: 'Connection & grid', state: 'complete', changed: true } } }}
    disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('chat-edit-section').textContent).toBe('Connection & grid: complete.')
  rerender(<AssistantResultCard result={{ _edit_receipt: { ...base,
    section: { id: 'connection', label: 'Connection & grid', state: 'complete', changed: false } } }}
    disabled={false} onRequest={vi.fn()} />)
  expect(screen.queryByTestId('chat-edit-section')).toBeNull()
})

it.each([['complete', 'complete'], ['warning', 'to check'], ['incomplete', 'to do'], ['not_needed', 'not needed'],
  ['unknown', 'not known yet']])('the receipt words section state %s as the rail does', (state, words) => {
  const receipt = { version: 1, digest: card.digest, outcome: 'verified', says: card.says, results_stale: false,
    rows: [{ ...typed, readback: 400 }], undo: { tool: 'undo_last', available: false },
    section: { id: 'assets', label: 'Assets & sizing', state, changed: true } }
  render(<AssistantResultCard result={{ _edit_receipt: receipt }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('chat-edit-section').textContent).toBe(`Assets & sizing: ${words}.`)
})

it('an unbounded old value reads as "no limit", never "inf"', () => {
  const pending = useChatStore.getState().pending!
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows: [{ ...typed, old: 'inf' }] } } })
  render(<ConfirmationCard />)
  const row = screen.getAllByTestId('chat-edit-row-typed')[0].textContent!
  expect(row).toContain('no limit')
  expect(row).not.toContain('inf')
})

it('a table-sourced row names its file, sheet and cell, and a cost its money basis', () => {
  const pending = useChatStore.getState().pending!
  const sourced = { ...typed, source: { filename: 'lines.csv', sheet: '(csv)', cell: 'B3', raw: '400', raw_unit: 'MVA' },
    money: { currency: 'EUR', money_year: 2025 } }
  useChatStore.setState({ pending: { ...pending, tool_name: 'apply_equipment_mapping',
    edit_card: { ...card, tool: 'apply_equipment_mapping', rows: [sourced] } } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-edit-source').textContent).toBe('lines.csv \u203a B3 (400 MVA)')
  expect(screen.getByTestId('chat-edit-money').textContent).toBe('EUR, 2025 money, not adjusted for inflation')
})

it('a PDF-sourced row names its file, page and quote, a long quote clipped with the full text in the tooltip', () => {
  const pending = useChatStore.getState().pending!
  const short = { ...typed, source: { filename: 'datasheet.pdf', page: 4, quote: 'Rated power 2 500 kW',
    raw: '2 500', raw_unit: 'kW' } }
  const long = 'Rated continuous AC output power at 25 C ambient and nominal voltage, per IEC 62109: 2 500 kW'
  useChatStore.setState({ pending: { ...pending, tool_name: 'apply_document_values',
    edit_card: { ...card, tool: 'apply_document_values', rows: [short, { ...short, source: { ...short.source, quote: long } }] } } })
  render(<ConfirmationCard />)
  const [first, second] = screen.getAllByTestId('chat-edit-source')
  expect(first.textContent).toBe('datasheet.pdf \u203a p. 4 \u00b7 \u201cRated power 2 500 kW\u201d (2 500 kW)')
  expect(second.textContent).toContain('\u2026\u201d (2 500 kW)')
  expect(second.textContent).not.toContain(long)
  expect(second.getAttribute('title')).toBe(long)
})

it('a PDF-sourced row with no quote names its page alone', () => {
  const pending = useChatStore.getState().pending!
  const bare = { ...typed, source: { filename: 'datasheet.pdf', page: 4, quote: '', raw: '2 500', raw_unit: 'kW' } }
  useChatStore.setState({ pending: { ...pending, tool_name: 'apply_document_values',
    edit_card: { ...card, tool: 'apply_document_values', rows: [bare] } } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-edit-source').textContent).toBe('datasheet.pdf \u203a p. 4 (2 500 kW)')
})

it('a unitless table cell shows its raw value without a stray space', () => {
  const pending = useChatStore.getState().pending!
  const sourced = { ...typed, source: { filename: 'lines.csv', sheet: '(csv)', cell: 'D2', raw: '3', raw_unit: '' } }
  useChatStore.setState({ pending: { ...pending, tool_name: 'apply_equipment_mapping',
    edit_card: { ...card, tool: 'apply_equipment_mapping', rows: [sourced] } } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-edit-source').textContent).toBe('lines.csv \u203a D2 (3)')
})

it('a workbook row names its sheet, and a formula cell says its value was saved', () => {
  const pending = useChatStore.getState().pending!
  const sourced = { ...typed, source: { filename: 'lines.xlsx', sheet: 'Lines', cell: 'B3', raw: 450, raw_unit: 'MVA',
    formula: true } }
  useChatStore.setState({ pending: { ...pending, tool_name: 'apply_equipment_mapping',
    edit_card: { ...card, tool: 'apply_equipment_mapping', rows: [sourced] } } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-edit-source').textContent)
    .toBe('lines.xlsx \u203a Lines \u203a B3 (450 MVA, saved formula value)')
})

it('a row without a display value rounds a long number but keeps years, tiny values and no-limit', () => {
  const pending = useChatStore.getState().pending!
  const row = (field: string, old: number, nw: number) => ({ ...typed, field, old, new: nw, unit: 'x' })
  const rows = [row('a', 0.1234567891, 123456789012.3456), row('b', 2030, 2035), row('c', 1e-5, Infinity)]
  useChatStore.setState({ pending: { ...pending, edit_card: { ...card, rows } } })
  render(<ConfirmationCard />)
  const [long, year, tiny] = screen.getAllByTestId('chat-edit-row-typed').map(r => r.textContent ?? '')
  expect(long).toContain('0.123457')
  expect(long).toContain('123456789012')
  expect(year).toContain('2030')
  expect(year).not.toContain('2,030')
  expect(tiny).toContain('0.00001')
  expect(tiny).toContain('no limit')
})

it('the project change preview says "not set" and, in Guided, the field in words (LC-16 UX)', () => {
  const preview = { preview_id: 'p', valid: true, changes_total: 1, diff: [{ component_class: 'StorageUnit',
    name: 'Battery', attribute: 'inv_power_overnight', label: 'Power part: overnight cost',
    before: 'not set', after: 150, unit: 'EUR/kW' }] }
  for (const [mode, field] of [['expert', 'inv_power_overnight'], ['guided', 'Power part: overnight cost']]) {
    useUIStore.setState({ uiMode: mode as 'expert' | 'guided' })
    render(<AssistantResultCard result={preview} disabled={false} onRequest={vi.fn()} />)
    const cells = within(screen.getByRole('table', { name: 'Project change preview' })).getAllByRole('cell')
      .map(c => c.textContent)
    expect(cells).toEqual(['Battery', field, 'not set', '150', 'EUR/kW'])
    expect(screen.queryByText(/nan/)).toBeNull()
    cleanup()
  }
})

// LC-16 OJ-22: a selector or scale change shows one set line; the header names the set, not its members.
const solar = (name: string, old: number) => ({ component_class: 'Generator', name, field: 'p_nom', label: 'Capacity',
  old, new: old * 1.2, unit: 'MW', role: 'typed' })
const solarSet = { component_class: 'Generator', attribute: 'p_nom', selector: { carrier: 'solar' },
  names: ['Solar', 'Solar roof', 'Solar old'], size: 3, inactive: 1, inactive_names: ['Solar old'],
  words: 'all Generator with carrier solar, as of this preview', factor: 1.2, factor_words: '× 1.2 (+20 %)' }
const setCard = { ...card, tool: 'apply_project_changes', says: 'all Generator with carrier solar, as of this '
  + 'preview · 3 assets · p_nom × 1.2 (+20 %)', rows: [solar('Solar', 80), solar('Solar roof', 10), solar('Solar old', 5)],
  sets: [solarSet] }

function showSetCard(edit: object) {
  const pending = useChatStore.getState().pending!
  useChatStore.setState({ pending: { ...pending, tool_name: 'apply_project_changes', args: { preview_id: 'p' },
    safety_tier: 'execution', edit_card: edit } })
  render(<ConfirmationCard />)
}

it.each([
  ['guided', 'Every Generator with carrier Solar · 3 assets, 1 inactive · Capacity × 1.2 (+20 %)'],
  ['expert', 'all Generator with carrier solar, as of this preview · 3 assets, 1 inactive · p_nom × 1.2 (+20 %)'],
] as const)('a 3-asset set shows one set line and every row in %s mode', (uiMode, line) => {
  useUIStore.setState({ uiMode })
  showSetCard(setCard)
  expect(screen.getByTestId('chat-edit-set').textContent).toBe(line)
  expect(screen.getByTestId('chat-edit-header').textContent).toBe('Every Generator with carrier Solar')
  expect(screen.getAllByTestId('chat-edit-row-typed')).toHaveLength(3)
  if (uiMode === 'guided') expect(screen.getByTestId('chat-confirmation-summary').textContent).toBe(line)
})

it('the inactive member is marked in the table', () => {
  useUIStore.setState({ uiMode: 'guided' })
  showSetCard(setCard)
  const assets = screen.getAllByTestId('chat-edit-row-typed').map(r => r.querySelector('td')!.textContent)
  expect(assets).toEqual(["Generator “Solar”", "Generator “Solar roof”", "Generator “Solar old” (inactive)"])
})

it.each([
  ['guided', 'Every Generator with carrier Solar · 3 assets, 1 inactive · Capacity × 1.2 (+20 %). Read back from the project.'],
  ['expert', 'all Generator with carrier solar, as of this preview · 3 assets · p_nom × 1.2 (+20 %). Read back from the project.'],
] as const)('the %s receipt words the set as the card did', (uiMode, line) => {
  useUIStore.setState({ uiMode })
  const receipt = { version: 1, digest: 'd', outcome: 'verified', rows: setCard.rows, says: setCard.says,
    results_stale: false, undo: { tool: 'undo_last', available: false }, sets: [solarSet] }
  render(<AssistantResultCard result={{ _edit_receipt: receipt }} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('chat-edit-receipt').textContent).toBe(line)
})

it('a 1-asset set says "1 asset"; a set given a value shows the new value; a bus set on a Link says any port', () => {
  useUIStore.setState({ uiMode: 'guided' })
  showSetCard({ ...setCard, rows: [{ component_class: 'Link', name: 'HP', field: 'p_nom', label: 'Capacity',
    old: 4, new: 5, unit: 'MW', role: 'typed' }], sets: [{ ...solarSet, component_class: 'Link',
    selector: { bus: 'B2' }, names: ['HP'], size: 1, inactive: 0, factor: null, factor_words: null }] })
  expect(screen.getByTestId('chat-edit-set').textContent)
    .toBe('Every Link at bus B2 (any port) · 1 asset · Capacity → 5 MW')
})

it('a names-form scale lists its members in the set line', () => {
  useUIStore.setState({ uiMode: 'guided' })
  showSetCard({ ...setCard, rows: [solar('Solar', 80)], sets: [{ ...solarSet, selector: null, names: ['Solar'],
    size: 1, inactive: 0 }] })
  expect(screen.getByTestId('chat-edit-set').textContent).toBe("Generator “Solar” · 1 asset · Capacity × 1.2 (+20 %)")
})

it('a malformed set line cannot be approved', () => {
  showSetCard({ ...setCard, sets: [{ ...solarSet, names: 'Solar' }] })
  expect((screen.getByRole('button', { name: 'Approve' }) as HTMLButtonElement).disabled).toBe(true)
})

it('the Guided preview result shows the set line above its rows', () => {
  useUIStore.setState({ uiMode: 'guided' })
  const preview = { preview_id: 'p', valid: true, changes_total: 1, sets: [{ ...solarSet, names: ['Solar'], size: 1,
    inactive: 0 }], diff: [{ component_class: 'Generator', name: 'Solar', attribute: 'p_nom', label: 'Capacity',
    before: 80, after: 96, unit: 'MW' }] }
  render(<AssistantResultCard result={preview} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('assistant-change-set').textContent)
    .toBe('Every Generator with carrier Solar · 1 asset · Capacity × 1.2 (+20 %)')
})

it('a bus set on a Line says any port, as the server matches bus0 or bus1', () => {
  useUIStore.setState({ uiMode: 'guided' })
  showSetCard({ ...setCard, rows: [{ component_class: 'Line', name: 'L1', field: 's_nom', label: 'Rating',
    old: 100, new: 120, unit: 'MVA', role: 'typed' }], sets: [{ ...solarSet, component_class: 'Line',
    attribute: 's_nom', selector: { bus: 'B2' }, names: ['L1'], size: 1, inactive: 0 }] })
  expect(screen.getByTestId('chat-edit-header').textContent).toBe('Every Line at bus B2 (any port)')
})

it('a long card keeps its Guided headline short and the table lists every row', () => {
  const rows = Array.from({ length: 9 }, (_, i) => ({ component_class: 'Settings', name: 'Study', field: `f${i}`,
    label: `Field ${i}`, old: null, new: i, unit: '', role: 'typed' as const }))
  const words = editCardWords({ rows, sets: [] } as unknown as EditCard)
  expect(words.split('; ')).toHaveLength(HEADLINE_CAP + 1)
  expect(words.endsWith('; and 5 more changes')).toBe(true)
})

it('a card one line over the cap shows every line rather than "and 1 more"', () => {
  const rows = Array.from({ length: HEADLINE_CAP + 1 }, (_, i) => ({ component_class: 'Settings', name: 'Study',
    field: `f${i}`, label: `Field ${i}`, old: null, new: i, unit: '', role: 'typed' as const }))
  const words = editCardWords({ rows, sets: [] } as unknown as EditCard)
  expect(words.split('; ')).toHaveLength(HEADLINE_CAP + 1)
  expect(words).not.toContain('more')
})

// SC-07 S5a: a 3D site receipt names each row that read back otherwise, in both modes.
const sceneRow = (field: string, label: string, readback: string) => ({
  component_class: 'Settings', name: '3D site', field, label, old: 'not attached', new: 'attached', unit: '',
  role: 'typed', readback, check: { kind: 'attach' } })
const sceneReceipt = (outcome: 'verified' | 'uncertain', readback: string) => ({ _edit_receipt: {
  version: 1, digest: 'd', outcome, says: 'Attach model items in the 3D site (1 change)', results_stale: false,
  undo: { tool: 'undo_last', available: false },
  rows: [sceneRow('Item 1', 'Attach it · load (bus “B1”, carrier AC, MW) to Proposed building 1', readback)] } })

it.each(['guided', 'expert'] as const)('SC-07 S5a: an uncertain 3D site receipt lists the row that differs (%s)', (mode) => {
  useUIStore.setState({ uiMode: mode })
  render(<AssistantResultCard result={sceneReceipt('uncertain', 'not attached')} disabled={false} onRequest={vi.fn()} />)
  const receipt = screen.getByTestId('chat-edit-receipt')
  expect(receipt.textContent).toContain('Attach model items in the 3D site (1 change): the project does not show')
  expect(screen.getByTestId('chat-edit-receipt-differs').textContent)
    .toBe('Attach it · load (bus “B1”, carrier AC, MW) to Proposed building 1: not attached.')
  expect(receipt.textContent).not.toMatch(/;|—|Item 1/)
})

it('SC-07 S5a: a verified 3D site receipt says its one line and lists nothing', () => {
  useUIStore.setState({ uiMode: 'guided' })
  render(<AssistantResultCard result={sceneReceipt('verified', 'attached')} disabled={false} onRequest={vi.fn()} />)
  expect(screen.getByTestId('chat-edit-receipt').textContent)
    .toContain('Attach model items in the 3D site (1 change). Read back from the project.')
  expect(screen.queryByTestId('chat-edit-receipt-differs')).toBeNull()
})

it('SC-07 S5a (UX): Expert shows a 3D site card in the same words as Guided, target rows prefixed "Item N"', () => {
  const label = 'Attach it · load (bus “B1”, carrier AC, MW) to Proposed building 1'
  const rows = [
    { component_class: 'Settings', name: '3D site', field: 'change', label: 'Change', old: null, new: 'Attach model items',
      unit: '', role: 'typed' as const },
    { ...sceneRow('Item 1', label, 'attached'), role: 'typed' as const },
    { component_class: 'Settings', name: '3D site', field: 'revision', label: 'Scene revision', old: 3, new: 4,
      unit: '', role: 'typed' as const },
  ]
  render(<EditCardTable card={{ rows, sets: [] } as unknown as EditCard} guided={false} />)
  const cells = screen.getAllByRole('cell').map(c => c.textContent)
  expect(cells).toEqual(expect.arrayContaining([`Item 1: ${label}`, 'Change', 'Scene revision']))
  expect(cells).not.toContain('change')
  expect(cells).not.toContain('revision')
})

it('heads the columns of a card with typed rows, and not of one with note rows only (study harness 10a)', () => {
  const note = { role: 'note', field: 'grid_code', unit: '', note: 'Grid-code profile: SAGC data centre' }
  const { unmount } = render(<EditCardTable card={card as unknown as EditCard} guided={false} />)
  expect(screen.getAllByRole('columnheader').map(h => h.textContent)).toEqual(['Asset', 'Field', 'Old', 'New', 'Unit'])
  unmount()
  render(<EditCardTable card={{ ...card, rows: [note] } as unknown as EditCard} guided={false} />)
  expect(screen.queryByRole('columnheader')).toBeNull()
  expect(screen.getByTestId('chat-edit-card-note').textContent).toBe('Grid-code profile: SAGC data centre')
})

it.each([true, false])('RP-20 (UX #1396): a digest ending the old value is set in the mono id style (guided %s)', guided => {
  const code = '1a2b3c4d5e6f7a8b'
  const row = { component_class: 'Generator', name: 'wind_1', field: 'provenance', label: 'Series record',
    old: `no record · values ${code}`, old_code: code, new: "the network's own", unit: '', role: 'typed' }
  const plain = { ...row, name: 'wind_2', old: 'no record', old_code: code }
  render(<EditCardTable card={{ ...card, says: 'Records 2 series', rows: [row, plain] } as unknown as EditCard} guided={guided} />)
  const [first, second] = screen.getAllByTestId('chat-edit-row-typed').map(r => within(r).getAllByRole('cell')[2])
  expect(first.textContent).toBe(`no record · values ${code}`)
  expect(within(first).getByTestId('chat-edit-code').textContent).toBe(code)
  expect(within(first).getByTestId('chat-edit-code').className).toContain('font-mono')
  // A code the old value does not end with is never set apart.
  expect(second.textContent).toBe('no record')
  expect(within(second).queryByTestId('chat-edit-code')).toBeNull()
})

it('RP-20 (UX #1396): Guided heads the unrecorded-series card with its own sentence, not a line per row', () => {
  useUIStore.setState({ uiMode: 'guided' })
  const code = '1a2b3c4d5e6f7a8b'
  const row = { component_class: 'Generator', name: 'wind_1', field: 'provenance', label: 'Series record',
    old: `no record · values ${code}`, old_code: code, new: "the network's own", unit: '', role: 'typed' }
  const says = "Records 1 series as the network's own. Their values are unchanged"
  const pending = useChatStore.getState().pending!
  useChatStore.setState({ pending: { ...pending, tool_name: 'confirm_unrecorded_series',
    edit_card: { ...card, tool: 'confirm_unrecorded_series', says, rows: [row] } as unknown as EditCard } })
  render(<ConfirmationCard />)
  expect(screen.getByTestId('chat-confirmation-summary').textContent).toBe(says)
})

it('RP-20 (UX #1396): the unrecorded-series card names 5 series then "(N more)"; other cards name all', () => {
  const rows = Array.from({ length: 24 }, (_, i) => ({ component_class: 'Generator', name: `wind_${i + 1}`,
    field: 'provenance', label: 'Series record', old: 'no record', new: "the network's own", unit: '', role: 'typed',
    target: { section: 'profiles', panel: 'timeseries', component: 'Generator', entity: `wind_${i + 1}`, field: 'provenance' } }))
  const base = { ...card, section: { id: 'profiles', label: 'Profiles' }, rows }
  const names = (n: number) => Array.from({ length: n }, (_, i) => `Generator “wind_${i + 1}”`).join(', ')
  expect(editCardHeader({ ...base, tool: 'confirm_unrecorded_series' } as unknown as EditCard))
    .toBe(`Profiles › ${names(5)} (19 more)`)
  expect(editCardHeader({ ...base, tool: 'update_component' } as unknown as EditCard)).toBe(`Profiles › ${names(24)}`)
  // At the cap, no "(0 more)".
  expect(editCardHeader({ ...base, tool: 'confirm_unrecorded_series', rows: rows.slice(0, 5) } as unknown as EditCard))
    .toBe(`Profiles › ${names(5)}`)
})

it('RP-20 (GK B #1396): a 250-series card caps only its scope line; the table shows all 250 rows and digests', () => {
  const code = (i: number) => i.toString(16).padStart(16, '0')
  const rows = Array.from({ length: 250 }, (_, i) => ({ component_class: 'Generator', name: `wind_${i + 1}`,
    field: 'provenance', label: 'Series record', old: `no record · values ${code(i)}`, old_code: code(i),
    new: "the network's own", unit: '', role: 'typed',
    target: { section: 'profiles', panel: 'timeseries', component: 'Generator', entity: `wind_${i + 1}`, field: 'provenance' } }))
  const big = { ...card, tool: 'confirm_unrecorded_series', section: { id: 'profiles', label: 'Profiles' }, rows }
  render(<EditCardTable card={big as unknown as EditCard} guided />)
  expect(screen.getByTestId('chat-edit-header').textContent).toMatch(/ \(245 more\)$/)
  const shown = screen.getAllByTestId('chat-edit-row-typed')
  expect(shown).toHaveLength(250)
  expect(shown.map(r => within(r).getByTestId('chat-edit-code').textContent)).toEqual(rows.map((_, i) => code(i)))
})

it.each([true, false])('a growth input the change leaves says "unchanged", with no arrow in the headline (guided %s)', guided => {
  const rows = [
    { component_class: 'Settings', name: 'Solver settings', field: 'load_growth_pct_per_year.electrical',
      label: 'Load growth · Electrical', old: 2, new: 3, unit: '% per year', role: 'typed' as const },
    { component_class: 'Settings', name: 'Solver settings', field: 'load_growth_base_year',
      label: 'Growth from year', old: 2030, new: 2030, unit: '', role: 'typed' as const, unchanged: true },
  ]
  const card = { rows, sets: [] } as unknown as EditCard
  render(<EditCardTable card={card} guided={guided} />)
  const cells = screen.getAllByRole('cell').map(c => c.textContent)
  expect(cells).toContain('unchanged')
  expect(editCardWords(card)).not.toMatch(/2030 → 2030/)
  expect(editCardWords(card)).not.toMatch(/Growth from year/)
})
