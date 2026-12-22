// SCU 05 L4 PR4c3b: the live lookup's confirmation card and fetched-values card
// (UX (58) points 1–10, GK B (112) H1–H5).
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ConfirmationCard } from './ConfirmationCard'
import {
  FETCH_CARD_UNAVAILABLE, LiveFetchResultSlot, NOT_READ_REASONS, REFUSAL_NEXT_STEP,
  budgetWords, fetchCardOf, fetchResultOf, refusalWords, unfence, valueWords,
} from './LiveFetchCards'
import { auditWhen } from '../pages/admin/liveFetchWords'
import { useChatStore } from '../store/chatStore'
import { useUIStore } from '../store/uiStore'

vi.mock('../api/chat', () => ({ postChatConfirm: vi.fn().mockResolvedValue({ ok: true }) }))

const F = (t: string) => `<untrusted_data>${t}</untrusted_data>`
const AS_OF = '2026-12-22T09:05:00Z'
const PATH = '/netzentgelte/2026/preisblatt.html?q=sha256:0123abcd0123abcd0123abcd0123abcd0123abcd'
const DOC = '/netzentgelte/2026/preisblatt.html'
const CARD = {
  kind: 'live_fetch', host: 'tariffs.fixture.test', operator: 'Fixture DSO', country: 'DE', path: PATH,
  path_without_query: DOC, has_query: true,
  budget: { as_of: AS_OF, turn: { used: 0, left: 3 }, chat: { used: 1, left: 9 },
    org_requests: { used: 3, left: 47, max: 50 }, org_bytes: { used: 0, left: 1 } },
  budget_note: 'x', binding: { host_id: 'h' },
}
const hhmm = (iso: string) => auditWhen(iso).slice(11)

function setPending(fetch_card?: unknown) {
  useChatStore.setState({ sessionId: 'session-1', pending: {
    tool_use_id: 'call-1', tool_name: 'live_fetch_tariff',
    args: { host_id: 'h', template_id: 't', params: { year: 2026 } }, safety_tier: 'execution',
    confirmation_token: 'token-1', ttl_seconds: 300, expires_at_epoch_ms: Date.now() + 300_000, fetch_card,
  } })
}

beforeEach(() => useUIStore.setState({ assistantDockOpen: true, uiMode: 'expert', projectMismatch: null }))
afterEach(cleanup)

describe('the confirmation card (UX (58) 1–4)', () => {
  it.each(['expert', 'guided'] as const)('shows operator, host, country, the full path and the budget in %s', (uiMode) => {
    useUIStore.setState({ uiMode })
    setPending(CARD)
    render(<ConfirmationCard />)
    expect(screen.getByTestId('live-fetch-card-source').textContent).toBe('Fixture DSO · tariffs.fixture.test')
    expect(screen.getByTestId('live-fetch-card-country').textContent).toBe('Germany')
    const path = screen.getByTestId('live-fetch-card-path')
    expect(path.textContent).toBe(`${DOC}, with its query hidden`)
    expect(path.textContent).not.toContain('sha256')
    expect(path.querySelector('.font-mono')?.textContent).toBe(DOC)
    expect(path.getAttribute('title')).toBeNull()
    expect(screen.getByTestId('live-fetch-card-budget').textContent).toBe(
      `Budget left: 47 of 50 requests in the last 24 hours, as of ${hhmm(AS_OF)}. The budget can change before you approve.`)
    expect(screen.queryByRole('alert')).toBeNull()
    expect((screen.getByTestId('chat-confirm-approve') as HTMLButtonElement).disabled).toBe(false)
  })

  it.each([
    ['expert', undefined],
    ['guided', undefined],
    ['expert', { ...CARD, budget: undefined }],
    ['guided', { ...CARD, path_without_query: '' }],
    ['guided', { ...CARD, has_query: undefined }],
    ['expert', { ...CARD, host: '' }],
    ['guided', { ...CARD, operator: undefined }],
    ['expert', { ...CARD, budget: { ...CARD.budget, as_of: '' } }],
    ['guided', { ...CARD, budget: { ...CARD.budget, org_requests: undefined } }],
    ['expert', { ...CARD, budget: { ...CARD.budget, org_requests: { used: 3, max: 50 } } }],
    ['guided', { ...CARD, budget: { ...CARD.budget, org_requests: { left: 47, max: 50 } } }],
    ['expert', { ...CARD, kind: 'other' }],
  ] as const)('a lookup without its whole card in %s cannot be approved', (uiMode, card) => {
    useUIStore.setState({ uiMode })
    setPending(card)
    render(<ConfirmationCard />)
    expect(screen.getByRole('alert').textContent?.trim()).toBe(FETCH_CARD_UNAVAILABLE)
    expect((screen.getByTestId('chat-confirm-approve') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.queryByTestId('live-fetch-card')).toBeNull()
  })

  it('a malformed fetch card on another tool cannot be approved either', () => {
    setPending({ kind: 'live_fetch' })
    useChatStore.setState((st) => ({ pending: { ...st.pending!, tool_name: 'run_simulation' } }))
    render(<ConfirmationCard />)
    expect(screen.getByTestId('live-fetch-card-unavailable').textContent?.trim()).toBe(FETCH_CARD_UNAVAILABLE)
    expect((screen.getByTestId('chat-confirm-approve') as HTMLButtonElement).disabled).toBe(true)
  })

  it('reads the cap the server sends, even one an admin lowered below what is used', () => {
    const c = fetchCardOf({ ...CARD, budget: { ...CARD.budget, org_requests: { used: 15, left: 0, max: 10 } } })!
    expect(budgetWords(c)).toMatch(/^Budget left: 0 of 10 requests in the last 24 hours/)
    const one = fetchCardOf({ ...CARD, budget: { ...CARD.budget, org_requests: { used: 0, left: 1, max: 1 } } })!
    expect(budgetWords(one)).toMatch(/^Budget left: 1 of 1 request in the last 24 hours/)
    expect(fetchCardOf({ ...CARD, budget: { ...CARD.budget, org_requests: { used: 3, left: 47 } } })).toBeNull()
  })
})

const RESULT = {
  summary: 's', fetch_id: 'att-1',
  source: { host: 'tariffs.fixture.test', final_host: 'tariffs.fixture.test', operator: 'Fixture DSO', final_operator: 'Fixture DSO',
    path: F(PATH), path_without_query: F(DOC), has_query: true, sha256: 'e'.repeat(64), fetched_at: '2026-12-22T09:06:00Z', format: 'html' },
  tariff_parsed: true,
  values: [
    { page: 1, item_id: 'energy_charge', period: F('2026'), value: 0.0452, unit: 'per_kwh',
      source_value: F('4,52'), source_unit: F('ct/kWh'), span: { loc: F('row 1'), quote: F('Arbeitspreis 4,52 ct/kWh') } },
    { page: 2, item_id: 'demand_charge', period: F('2026'), value: 1234.5, unit: 'per_kw_year',
      source_value: F('1.234,50'), source_unit: F('EUR/kW/a'), span: { loc: F('row 2'), quote: F('Leistungspreis') } },
  ],
  values_total: 2, refused: [], refused_total: 0, links: [], truncated: false, next: 'n',
}
const slot = (r: unknown) => render(<LiveFetchResultSlot result={r} />)

describe('the fetched-values card (UX (58) 5–8, GK B (112) H2–H4)', () => {
  it('shows operator · final host, the fetch time and formatted values; no "Asked" when the host held', () => {
    slot(RESULT)
    expect(screen.getByTestId('live-fetch-result-source').textContent).toBe('Fixture DSO · tariffs.fixture.test')
    expect(screen.queryByTestId('live-fetch-result-asked')).toBeNull()
    expect(screen.getByTestId('live-fetch-result-when').textContent).toBe(`Fetched ${auditWhen('2026-12-22T09:06:00Z')}`)
    expect(screen.getByTestId('live-fetch-result-path').textContent).toBe(`${DOC}, with its query hidden`)
    const shown = screen.getAllByTestId('live-fetch-result-value').map((e) => e.textContent)
    expect(shown).toEqual([valueWords(0.0452, 'per_kwh'), valueWords(1234.5, 'per_kw_year')])
    expect(shown[0]).toMatch(/per kWh$/)
    expect(screen.queryByTestId('live-fetch-result-truncated')).toBeNull()
    expect(screen.queryByTestId('live-fetch-result-not-read')).toBeNull()
  })

  it('a path without a query says nothing about one', () => {
    slot({ ...RESULT, source: { ...RESULT.source, path: F(DOC), has_query: false } })
    expect(screen.getByTestId('live-fetch-result-path').textContent).toBe(DOC)
  })

  it('H3: after a redirect it names the final host and the host it asked', () => {
    slot({ ...RESULT, source: { ...RESULT.source, final_host: 'cdn.fixture.test' } })
    expect(screen.getByTestId('live-fetch-result-source').textContent).toBe('Fixture DSO · cdn.fixture.test')
    expect(screen.getByTestId('live-fetch-result-asked').textContent).toBe('Asked: tariffs.fixture.test')
  })

  it('a redirect to another listed operator names that operator, never the one asked', () => {
    slot({ ...RESULT, source: { ...RESULT.source, final_host: 'data.tso.fixture.test', final_operator: 'Fixture TSO' } })
    expect(screen.getByTestId('live-fetch-result-source').textContent).toBe('Fixture TSO · data.tso.fixture.test')
    expect(screen.getByTestId('live-fetch-result-asked').textContent).toBe('Asked: tariffs.fixture.test')
  })

  it('a final host with no operator on the list shows the host alone', () => {
    slot({ ...RESULT, source: { ...RESULT.source, final_host: 'cdn.fixture.test', final_operator: null } })
    expect(screen.getByTestId('live-fetch-result-source').textContent).toBe('cdn.fixture.test')
  })

  it('a result the chat frame cut short shows a line, never nothing', () => {
    slot({ _truncated: true, length: 52_000, preview: '{"summary": ...' })
    expect(screen.getByTestId('live-fetch-result-cut').textContent).toBe(
      'The fetched values are too long to show here. Ask the assistant to list them.')
    cleanup()
    const { container } = slot({ ok: true })
    expect(container.textContent).toBe('')
  })

  it('values past the held cap say they cannot be applied', () => {
    slot({ ...RESULT, values: [RESULT.values[0], { ...RESULT.values[1], page: null }] })
    expect(screen.getAllByTestId('live-fetch-result-value-not-held')).toHaveLength(1)
    expect(screen.getByTestId('live-fetch-result-some-not-applicable').textContent).toBe(
      'Only the first value is held, so the rest cannot be applied.')
  })

  it('H2: with no final host the profile host is never shown as the source', () => {
    const { container } = slot({ ...RESULT, source: { ...RESULT.source, final_host: null, fetched_at: null } })
    expect(screen.getByTestId('live-fetch-result-when').textContent).toBe('Time not recorded')
    expect(screen.getByTestId('live-fetch-result-not-held').textContent).toMatch(/nothing was held/)
    expect(container.textContent).not.toContain('tariffs.fixture.test')
    expect(screen.queryByTestId('live-fetch-result-source')).toBeNull()
  })

  it('point 5: a held lookup without a time reads "Time not recorded"', () => {
    slot({ ...RESULT, source: { ...RESULT.source, fetched_at: null } })
    expect(screen.getByTestId('live-fetch-result-when').textContent).toBe('Time not recorded')
  })

  it('values the server did not hold (every page null) say they cannot be applied', () => {
    slot({ ...RESULT, values: RESULT.values.map((v) => ({ ...v, page: null })) })
    expect(screen.getByTestId('live-fetch-result-not-applicable').textContent).toMatch(/cannot be applied/)
    // Nothing held at all: no "first N held" line and no per-value marks.
    expect(screen.queryByTestId('live-fetch-result-some-not-applicable')).toBeNull()
    expect(screen.queryAllByTestId('live-fetch-result-value-not-held')).toHaveLength(0)
    cleanup()
    slot({ ...RESULT, values: [RESULT.values[0], { ...RESULT.values[1], page: null }] })
    expect(screen.queryByTestId('live-fetch-result-not-applicable')).toBeNull()
  })

  it('a reply that kept none of the values says so', () => {
    slot({ ...RESULT, values: [], values_total: 5 })
    expect(screen.getByTestId('live-fetch-result-truncated').textContent).toBe(
      'None of the 5 values fit in this reply. Ask for fewer values.')
  })

  it('H4: a long punycode host is plain text that wraps, never a link', () => {
    const host = `xn--${'stromnetz-netzentgelte-'.repeat(4)}9ca.xn--bcher-kva.example`
    const { container } = slot({ ...RESULT, source: { ...RESULT.source, host, final_host: host } })
    const el = screen.getByTestId('live-fetch-result-source')
    expect(el.textContent).toBe(`Fixture DSO · ${host}`)
    expect(el.className).toContain('[overflow-wrap:anywhere]')
    expect(container.querySelector('a')).toBeNull()
  })

  it('point 6: the quote opens behind a disclosure, in curly quotes, without its fence', () => {
    slot(RESULT)
    const [toggle] = screen.getAllByTestId('live-fetch-quote-toggle')
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(toggle.textContent).toBe('▸ Quote')
    expect(toggle.querySelector('[aria-hidden="true"]')?.textContent).toBe('▸')
    expect(screen.queryByTestId('live-fetch-quote')).toBeNull()
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(toggle.textContent).toBe('▾ Quote')
    expect(screen.getByTestId('live-fetch-quote').textContent).toBe('“Arbeitspreis 4,52 ct/kWh”')
  })

  it('point 7: values not read, in words, and the shortened lists say so', () => {
    slot({ ...RESULT, values: RESULT.values.slice(0, 1), values_total: 7,
      refused: [{ label: F('Grundpreis'), quote: F('q'), loc: null, reason: 'unit_missing' }], refused_total: 3 })
    expect(screen.getByTestId('live-fetch-result-truncated').textContent).toBe('Showing the first 1 of 7 values.')
    const notRead = screen.getByTestId('live-fetch-result-not-read').textContent
    expect(notRead).toContain('3 values not read')
    expect(notRead).toContain('Grundpreis: no unit given')
    expect(notRead).toContain('Showing the first 1 of 3 values not read.')
    cleanup()
    slot({ ...RESULT, refused: [{ label: F('Y'), quote: F('q'), loc: null, reason: '' }], refused_total: 1 })
    expect(screen.getByTestId('live-fetch-result-not-read').textContent).toContain('Y: other reason')
  })

  it('point 7: one value not read is singular', () => {
    slot({ ...RESULT, refused: [{ label: F('X'), quote: F('q'), loc: null, reason: 'out_of_bounds' }], refused_total: 1 })
    expect(screen.getByTestId('live-fetch-result-not-read').textContent).toMatch(/^1 value not read/)
  })

  it('an empty result says no values were read', () => {
    slot({ ...RESULT, values: [], values_total: 0 })
    expect(screen.getByTestId('live-fetch-result-empty').textContent).toBe('No values were read from this document.')
  })

  it('point 8: a missing number reads "not read"', () => {
    expect(valueWords(null, 'per_kwh')).toBe('not read')
    expect(valueWords(Number.NaN, 'per_kwh')).toBe('not read')
  })

  it('reads only a live lookup result', () => {
    expect(fetchResultOf({ ok: true })).toBeNull()
    expect(fetchResultOf({ ...RESULT, source: undefined })).toBeNull()
    expect(unfence(F('a\nb'))).toBe('a\nb')
  })
})

describe('a refused lookup (UX (58) 9)', () => {
  it('names the reason in words and a next step', () => {
    slot({ _outcome: { outcome: 'denied' }, live_fetch_refused: 'live_fetch_budget_exhausted' })
    const text = screen.getByTestId('live-fetch-refused').textContent
    expect(text).toContain('Live lookup refused: Daily budget used up.')
    expect(text).toContain(REFUSAL_NEXT_STEP.live_fetch_budget_exhausted)
    expect(text).not.toContain('live_fetch_')
  })
})

const backend = (...p: string[]) => readFileSync(join(__dirname, '..', '..', '..', 'backend', ...p), 'utf8')

describe('parity with the backend codes', () => {
  it('every parser refusal reason has words (live_parse.RefusalCode)', () => {
    const block = /RefusalCode = Literal\[([\s\S]*?)\]/.exec(backend('services', 'library', 'live_parse.py'))![1]
    const codes = [...block.matchAll(/"([a-z_]+)"/g)].map((m) => m[1])
    expect(codes.length).toBeGreaterThan(5)
    expect(Object.keys(NOT_READ_REASONS).sort()).toEqual([...codes].sort())
  })

  it('every refusal kind of the tool has words and a next step (live_fetch_tool._ERRORS)', () => {
    const py = backend('services', 'library', 'live_fetch_tool.py')
    const block = /^_ERRORS[^=]*= \{([\s\S]*?)^\}/m.exec(py)![1]
    const kinds = [...block.matchAll(/^ {4}"(live_fetch_[a-z_]+)": \{/gm)].map((m) => m[1])
    expect(kinds.length).toBeGreaterThan(10)
    expect(Object.keys(REFUSAL_NEXT_STEP).sort()).toEqual([...kinds].sort())
    for (const k of kinds) expect(refusalWords(k)).not.toMatch(/^Other/)
  })
})
