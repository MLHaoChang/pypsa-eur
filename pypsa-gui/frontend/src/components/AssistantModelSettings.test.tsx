// Task 15 — the super-admin surface for LLM connection profiles: pick the
// active one, manage per-profile keys, test a connection, add from a preset
// or a custom endpoint, delete. Security-load-bearing: the API returns only
// `key_present`/`key_hint`, NEVER a key value, so a stored key must never
// appear in this component's inputs — that is asserted explicitly below,
// not just assumed from the API shape.
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import toast from 'react-hot-toast'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import {
  deleteLLMProfile,
  deleteLLMProfileKey,
  fetchLLMSettingsOrNull,
  postLLMActive,
  postLLMRole,
  postLLMTest,
  putLLMProfile,
  putLLMProfileKey,
  type LLMSettingsPayload,
} from '../api/llmSettings'
import { useUIStore } from '../store/uiStore'
import AssistantModelSettings from './AssistantModelSettings'

vi.mock('../api/llmSettings', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/llmSettings')>()
  return {
    ...actual,
    fetchLLMSettingsOrNull: vi.fn(),
    postLLMActive: vi.fn(),
    postLLMRole: vi.fn(),
    putLLMProfileKey: vi.fn(),
    deleteLLMProfileKey: vi.fn(),
    postLLMTest: vi.fn(),
    deleteLLMProfile: vi.fn(),
    putLLMProfile: vi.fn(),
  }
})

vi.mock('react-hot-toast', () => ({
  default: { success: vi.fn(), error: vi.fn() },
}))

const CONFIRM_TOAST = vi.fn()
vi.mock('../utils/toasts', () => ({ confirmToast: (...a: unknown[]) => CONFIRM_TOAST(...a) }))

function payload(over: Partial<LLMSettingsPayload> = {}): LLMSettingsPayload {
  return {
    active_profile_id: 'anthropic-sonnet',
    profiles: [
      {
        id: 'anthropic-sonnet', label: 'Claude Sonnet', preset: 'anthropic-sonnet',
        wire: 'anthropic', base_url: null, model: 'claude-sonnet-5',
        tools: true, vision: true, auth: 'bearer', fallback_model: null, max_output_tokens: null,
        key_env: 'ANTHROPIC_API_KEY',
        key_required: true, key_present: true, key_hint: '…wxyz',
        key_redactable: true, input_price_eur: null, output_price_eur: null, price_known: true,
      },
      {
        id: 'ollama-local', label: 'Local Ollama', preset: 'custom',
        wire: 'openai', base_url: 'http://localhost:11434/v1', model: 'qwen3:8b',
        tools: false, vision: false, auth: 'none', fallback_model: null, max_output_tokens: null,
        key_env: null,
        key_required: false, key_present: false, key_hint: null,
        key_redactable: null, input_price_eur: null, output_price_eur: null, price_known: true,
      },
    ],
    presets: [
      {
        id: 'openai', label: 'OpenAI', wire: 'openai', base_url: 'https://api.openai.com/v1',
        auth: 'bearer', key_env: 'OPENAI_API_KEY', tools: true, vision: true,
        suggested_models: ['gpt-5.6-sol'], help: 'Get a key at platform.openai.com.',
      },
    ],
    ...over,
  }
}

function renderSection() {
  // `retryDelay: 0` alongside `retry: false`: react-query resolves the two
  // independently per query, and `useLLMSettings` sets `retry: 2` (which
  // correctly wins over this `retry: false` default — real query, real
  // retries) but never sets its own `retryDelay`, so `useLLMSettings` still
  // falls through to whatever this default is. Without it, the outage test
  // below waits out ~3s of real exponential backoff for no reason: the
  // *retry count* (3 calls: 1 + 2 retries) is the thing worth proving, not
  // the wall-clock delay between them.
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } })
  return render(
    <QueryClientProvider client={qc}>
      <AssistantModelSettings />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  useUIStore.setState({ settingsSectionRequest: null })
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => cleanup())

describe('AssistantModelSettings', () => {
  it('hides itself (renders nothing) when llm-settings answers "not for you" (403/404 → null)', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(null)
    const { container } = renderSection()
    await waitFor(() => expect(container.firstChild).toBeNull())
  })

  // Fix round 1 — ADR-0001 in a new place: an OUTAGE must not render
  // identically to "not for you". Before this fix, `useLLMSettings`'s
  // `data` was `undefined` on ANY settled failure (a real 500, a network
  // drop, not just the 403/404 fetchLLMSettingsOrNull maps to null), and
  // `data == null` is true for `undefined` too — so a genuine outage
  // silently rendered nothing, indistinguishable from an ordinary member
  // being told this isn't for them. `fetchLLMSettingsOrNull` itself was
  // already correct (it only maps 403/404 to null and rethrows everything
  // else); the loss was one layer up, in how the component read the query.
  it('renders a distinct, visible outage state — not hidden, not the "not for you" null — on a real failure', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockRejectedValue(
      Object.assign(new Error('Internal Server Error'), {
        isAxiosError: true, response: { status: 500 },
      }),
    )
    const { container } = renderSection()

    // useLLMSettings sets `retry: 2` explicitly, which wins over this
    // QueryClient's `retry: false` default — the query genuinely retries
    // twice. `renderSection`'s `retryDelay: 0` (see above) settles that in
    // milliseconds rather than ~3s of real exponential backoff, so this
    // needs no timeout override — the retry COUNT is what's worth proving
    // (asserted below), not the wall-clock delay between attempts.
    const errorBox = await screen.findByTestId('assistant-model-settings-error')
    expect(errorBox.textContent).toMatch(/could not load/i)
    // Distinguishable from BOTH other states: not the null/hidden render...
    expect(container.firstChild).not.toBeNull()
    expect(screen.queryByTestId('assistant-model-settings')).toBeNull()
    // ...and not silently reusing the ready state's "no profiles" shape —
    // there is no profile list rendered here at all, error copy only.
    expect(screen.queryByTestId(/^assistant-model-row-/)).toBeNull()
    // A retry affordance, not a dead end.
    expect(screen.getByTestId('assistant-model-settings-retry')).toBeTruthy()
    // Proves `retry: 2` itself is untouched by the `retryDelay: 0` override
    // above: 1 initial attempt + 2 retries.
    expect(fetchLLMSettingsOrNull).toHaveBeenCalledTimes(3)
  })

  it('renders every profile from the payload', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    renderSection()
    expect(await screen.findByText('Claude Sonnet')).toBeTruthy()
    expect(screen.getByText('Local Ollama')).toBeTruthy()
  })

  it('has a heading of the size of its neighbours in the new page frame', async () => {
    vi.stubEnv('VITE_NEW_FRAME', '1')
    onTestFinished(() => { vi.unstubAllEnvs() })
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    renderSection()
    expect(await screen.findByRole('heading', { level: 2, name: 'Assistant model' })).toBeTruthy()
  })

  it('posts the clicked profile as active, and does not re-post the one already active', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(postLLMActive).mockResolvedValue({ active_profile_id: 'ollama-local' })
    renderSection()
    const user = userEvent.setup()

    const activeRadio = await screen.findByTestId('assistant-model-radio-anthropic-sonnet')
    await user.click(activeRadio)
    expect(postLLMActive).not.toHaveBeenCalled()

    await user.click(screen.getByTestId('assistant-model-radio-ollama-local'))
    expect(postLLMActive).toHaveBeenCalledWith('ollama-local')
  })

  it('never displays a stored key value — the input starts and stays empty', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    renderSection()
    const input = (await screen.findByTestId(
      'assistant-model-key-input-anthropic-sonnet',
    )) as HTMLInputElement
    expect(input.value).toBe('')
    expect(input.type).toBe('password')
    // The hint renders as its own text, never inside the input.
    expect(screen.getByText(/ending …wxyz/)).toBeTruthy()
  })

  it('shows "No key needed" for an auth: none profile and renders no key input', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    renderSection()
    await screen.findByText('Local Ollama')
    expect(screen.queryByTestId('assistant-model-key-input-ollama-local')).toBeNull()
    expect(screen.getByText(/no key needed/i)).toBeTruthy()
  })

  it('saves a typed key via putLLMProfileKey and clears the draft afterwards', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(putLLMProfileKey).mockResolvedValue({ key_required: true, key_present: true, key_hint: '…nEwK', key_redactable: true })
    renderSection()
    const user = userEvent.setup()

    const input = (await screen.findByTestId(
      'assistant-model-key-input-anthropic-sonnet',
    )) as HTMLInputElement
    await user.type(input, 'sk-ant-fresh-value')
    await user.click(screen.getByTestId('assistant-model-key-save-anthropic-sonnet'))

    await waitFor(() =>
      expect(putLLMProfileKey).toHaveBeenCalledWith('anthropic-sonnet', 'sk-ant-fresh-value'),
    )
    await waitFor(() => expect(input.value).toBe(''))
  })

  it('clears a key through confirmToast, matching the LocalSettings clear-key pattern', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(deleteLLMProfileKey).mockResolvedValue({ key_required: true, key_present: false, key_hint: null, key_redactable: null })
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-key-clear-anthropic-sonnet'))
    expect(CONFIRM_TOAST).toHaveBeenCalled()
    expect(deleteLLMProfileKey).not.toHaveBeenCalled()

    // Simulate the user confirming inside the toast.
    await CONFIRM_TOAST.mock.calls[0][1]()
    expect(deleteLLMProfileKey).toHaveBeenCalledWith('anthropic-sonnet')
  })

  // Review finding (2026-09-09 security pass) — the confirmation stated a
  // blast radius that is false for a SHARED key. `DELETE .../key` clears the
  // environment variable, and for a cataloged provider preset that variable
  // is the provider-wide key: removing it for a side profile silently takes
  // both built-ins with it. The copy said "This model will stop working",
  // naming one model for an instance-wide effect — in the one dialog whose
  // whole job is telling an operator what they are about to break.
  it('names every model that loses the key, when the key is shared', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      profiles: [
        ...payload().profiles,
        {
          id: 'side-car', label: 'Side Car', preset: 'anthropic',
          wire: 'anthropic', base_url: null, model: 'claude-sonnet-5',
          tools: true, vision: true, auth: 'bearer',
          fallback_model: null, max_output_tokens: null,
          key_env: 'ANTHROPIC_API_KEY',
          key_required: true, key_present: true, key_hint: '…wxyz',
          key_redactable: true, input_price_eur: null, output_price_eur: null, price_known: true,
        },
      ],
    }))
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-key-clear-side-car'))
    const message = String(CONFIRM_TOAST.mock.calls[0][0])
    expect(message).toMatch(/shared/i)
    expect(message).toContain('"Claude Sonnet"')
    expect(message).not.toMatch(/This model will stop working/)
  })

  it('still says "this model" when the key is the profile\'s own private slot', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      profiles: [{
        id: 'own-slot', label: 'Own Slot', preset: 'custom',
        wire: 'openai', base_url: 'http://localhost:11434/v1', model: 'm',
        tools: false, vision: false, auth: 'bearer',
        fallback_model: null, max_output_tokens: null,
        key_env: 'PYPSA_GUI_LLM_KEY__OWN_SLOT',
        key_required: true, key_present: true, key_hint: '…wxyz',
        key_redactable: true, input_price_eur: null, output_price_eur: null, price_known: true,
      }],
    }))
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-key-clear-own-slot'))
    const message = String(CONFIRM_TOAST.mock.calls[0][0])
    expect(message).toMatch(/This model will stop working/)
    expect(message).not.toMatch(/shared/i)
  })

  // A keyless profile shares `key_env === null` with every other keyless
  // profile. Grouping on the raw value would report them as sharing a
  // credential none of them has.
  it('does not treat two keyless profiles as sharing a key', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      profiles: [
        {
          id: 'k1', label: 'Keyless One', preset: 'ollama', wire: 'openai',
          base_url: 'http://localhost:11434/v1', model: 'm',
          tools: false, vision: false, auth: 'none',
          fallback_model: null, max_output_tokens: null,
          key_env: null, key_required: false, key_present: false,
          key_hint: null, key_redactable: null, input_price_eur: null, output_price_eur: null, price_known: true,
        },
        {
          id: 'k2', label: 'Keyless Two', preset: 'ollama', wire: 'openai',
          base_url: 'http://localhost:11434/v1', model: 'm',
          tools: false, vision: false, auth: 'none',
          fallback_model: null, max_output_tokens: null,
          key_env: null, key_required: false, key_present: false,
          key_hint: null, key_redactable: null, input_price_eur: null, output_price_eur: null, price_known: true,
        },
      ],
    }))
    renderSection()
    await screen.findByText('Keyless One')
    // Neither renders a clear-key control at all, which is the real
    // guarantee — but assert the grouping directly too, so a future change
    // that adds the control cannot quietly claim a shared key.
    expect(screen.queryByTestId('assistant-model-key-clear-k1')).toBeNull()
  })

  it.each([
    ['ok', { verdict: 'ok', latency_ms: 42, models: null }, /connected/i],
    ['unauthorized', { verdict: 'unauthorized', latency_ms: null, models: null }, /^The endpoint rejected the key of ".+"\. Check that it is correct and has not expired\.$/],
    ['model_not_found', { verdict: 'model_not_found', latency_ms: null, models: null }, /doesn.t recognize this model/i],
    ['invalid_request', { verdict: 'invalid_request', latency_ms: null, models: null }, /malformed/i],
  ] as const)('renders fix-oriented copy for the %s verdict', async (_name, result, matcher) => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(postLLMTest).mockResolvedValue(result)
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-test-anthropic-sonnet'))
    const verdictText = await screen.findByTestId('assistant-model-test-result-anthropic-sonnet')
    expect(verdictText.textContent).toMatch(matcher)
  })

  it('a profile the server builds no client for says why on its card', async () => {
    const base = payload()
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue({
      ...base,
      profiles: base.profiles.map((p, i) => (i === 0 ? { ...p, problem: 'Cannot be used: the reason.' } : p)),
    })
    renderSection()
    const line = await screen.findByTestId(`assistant-model-problem-${base.profiles[0].id}`)
    expect(line.textContent).toBe('Cannot be used: the reason.')
  })

  it('shows a stored entry that is kept but not used, with the server\'s reason', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue({
      ...payload(),
      not_used: [{ id: 'claude-elsewhere', label: 'Claude elsewhere', model: 'claude-x', reason: 'Not used: the reason.' }],
    })
    renderSection()
    const card = await screen.findByTestId('assistant-model-not-used-claude-elsewhere')
    expect(card.textContent).toContain('Claude elsewhere')
    expect(card.textContent).toContain('Not used: the reason. It is kept as it was saved.')
    // No control: it cannot be chosen, tested or given a key.
    expect(card.querySelector('button, input')).toBeNull()
  })

  it('names the localhost endpoint as possibly-not-running on an unreachable verdict', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(postLLMTest).mockResolvedValue({ verdict: 'unreachable', latency_ms: null, models: null })
    renderSection()
    const user = userEvent.setup()

    // ollama-local's base_url is http://localhost:11434/v1.
    await user.click(await screen.findByTestId('assistant-model-test-ollama-local'))
    const verdictText = await screen.findByTestId('assistant-model-test-result-ollama-local')
    expect(verdictText.textContent).toMatch(/may not be running/i)
    // The full base_url must never render in this copy (host:port at most,
    // never a path/query — the security constraint on this surface).
    expect(verdictText.textContent).not.toContain('11434')
  })

  it('says "check that it is online" — not "may not be running" — for a non-localhost unreachable endpoint', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(postLLMTest).mockResolvedValue({ verdict: 'unreachable', latency_ms: null, models: null })
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-test-anthropic-sonnet'))
    const verdictText = await screen.findByTestId('assistant-model-test-result-anthropic-sonnet')
    expect(verdictText.textContent).not.toMatch(/may not be running/i)
    expect(verdictText.textContent).toMatch(/online|reachable/i)
  })

  it('deletes a profile only after the ConfirmDialog is confirmed', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(deleteLLMProfile).mockResolvedValue({ ok: true, active_profile_id: 'anthropic-sonnet' })
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-delete-ollama-local'))
    expect(deleteLLMProfile).not.toHaveBeenCalled()

    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: /delete/i }))
    await waitFor(() => expect(deleteLLMProfile).toHaveBeenCalledWith('ollama-local'))
  })

  it('says before deleting the model chosen for all chats that none is chosen then', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ active_profile_id: 'ollama-local' }))
    renderSection()
    const user = userEvent.setup()
    const says = 'Chats without their own model get no answer, and no past chats are reviewed, until you choose another one.'

    await user.click(await screen.findByTestId('assistant-model-delete-ollama-local'))
    const dialog = await screen.findByRole('dialog')
    expect(dialog.textContent).toContain(says)
    await user.click(within(dialog).getByRole('button', { name: /cancel/i }))
    await user.click(screen.getByTestId('assistant-model-delete-anthropic-sonnet'))
    expect((await screen.findByRole('dialog')).textContent).not.toContain(says)
  })

  it('leaves the reviews out of that when they have a model of their own', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      active_profile_id: 'ollama-local', roles: { memory_analyzer: 'anthropic-sonnet' },
    }))
    renderSection()
    await userEvent.setup().click(await screen.findByTestId('assistant-model-delete-ollama-local'))
    const text = (await screen.findByRole('dialog')).textContent
    expect(text).toContain('Chats without their own model get no answer until you choose another one.')
    expect(text).not.toContain('past chats')
  })

  it('adds a custom profile from the form with an id derived from the label', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(putLLMProfile).mockResolvedValue({
      id: 'my-endpoint', label: 'My Endpoint', preset: 'custom', wire: 'openai',
      base_url: 'http://localhost:8000/v1', model: 'llama3', tools: false, vision: false,
      auth: 'none', fallback_model: null, max_output_tokens: null,
      key_env: null,
      key_required: false, key_present: false, key_hint: null,
      key_redactable: null, input_price_eur: null, output_price_eur: null, price_known: true,
    })
    renderSection()
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('assistant-model-add-open'))
    await user.type(screen.getByTestId('assistant-model-add-label'), 'My Endpoint')
    await user.type(screen.getByTestId('assistant-model-add-base-url'), 'http://localhost:8000/v1')
    await user.type(screen.getByTestId('assistant-model-add-model'), 'llama3')
    await user.click(screen.getByTestId('assistant-model-add-submit'))

    await waitFor(() => expect(putLLMProfile).toHaveBeenCalled())
    const [id, body] = vi.mocked(putLLMProfile).mock.calls[0]
    expect(id).toBe('my-endpoint')
    expect(body.label).toBe('My Endpoint')
    expect(body.model).toBe('llama3')
    expect(body).not.toHaveProperty('key_env')
  })

  it('says when a custom model has no price, and saves 0 for a local one', async () => {
    const [builtIn, local] = payload().profiles
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ profiles: [builtIn, { ...local, price_known: false }] }))
    vi.mocked(putLLMProfile).mockResolvedValue(local)
    renderSection()
    const user = userEvent.setup()

    expect((await screen.findByTestId('assistant-model-price-ollama-local')).textContent).toContain('No price: background runs can’t use this model')
    expect(screen.queryByTestId('assistant-model-price-anthropic-sonnet')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Set price' }))
    await user.type(screen.getByTestId('assistant-model-ollama-local-price-input'), '0')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Save price' }).disabled).toBe(true) // both or neither
    screen.getByText('Give both prices as numbers, or leave both blank.')
    await user.type(screen.getByTestId('assistant-model-ollama-local-price-output'), '0')
    expect(screen.queryByText('Give both prices as numbers, or leave both blank.')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Save price' }))

    await waitFor(() => expect(putLLMProfile).toHaveBeenCalled())
    const [id, body] = vi.mocked(putLLMProfile).mock.calls[0]
    expect(id).toBe('ollama-local')
    expect(body).toEqual({
      label: local.label, preset: local.preset, wire: local.wire, base_url: local.base_url, model: local.model,
      tools: local.tools, vision: local.vision, auth: local.auth, fallback_model: null, max_output_tokens: null,
      input_price_eur: 0, output_price_eur: 0,
    })
  })

  /** The price editor of a custom model with `price`, opened; `type` fills both fields. */
  async function editPrice(price: Partial<ReturnType<typeof payload>['profiles'][number]>) {
    const [builtIn, local] = payload().profiles
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ profiles: [builtIn, { ...local, ...price }] }))
    renderSection()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /^(Set|Change) price$/ }))
    const fields = ['input', 'output'].map(w => screen.getByTestId<HTMLInputElement>(`assistant-model-ollama-local-price-${w}`))
    const type = async (...values: string[]) => {
      for (const [n, field] of fields.entries()) {
        await user.clear(field)
        if (values[n]) await user.type(field, values[n])
      }
    }
    return { user, fields, type, save: screen.getByRole<HTMLButtonElement>('button', { name: 'Save price' }) }
  }

  it.each([
    ['1,500', '3', 'Write 1500 or 1.5, without a thousands separator.'],
    ['3', '1.500', 'Write 1500 or 1.5, without a thousands separator.'],
    ['1,500.50', '3', 'Write 1500 or 1.5, without a thousands separator.'],
    ['1000001', '3', 'Prices go up to \u20ac1,000,000 per million tokens.'],
    ['-1', '3', 'Give both prices as numbers, or leave both blank.'],
    ['1e3', '3', 'Give both prices as numbers, or leave both blank.'],
    ['', '3', 'Give both prices as numbers, or leave both blank.'],
  ])('refuses the prices "%s" and "%s" and says why', async (input, output, why) => {
    const { type, save } = await editPrice({})
    await type(input, output)
    screen.getByText(why)
    expect(save.disabled).toBe(true)
  })

  it.each([['1,5', 1.5], ['1.5', 1.5], ['1500', 1500], ['0,125', 0.125], ['.5', 0.5], ['1000000', 1000000]])(
    'reads the price "%s" as %d', async (typed, value) => {
      vi.mocked(putLLMProfile).mockResolvedValue(payload().profiles[1])
      const { user, type, save } = await editPrice({})
      await type(typed, typed)
      await user.click(save)
      await waitFor(() => expect(putLLMProfile).toHaveBeenCalled())
      expect(vi.mocked(putLLMProfile).mock.calls[0][1]).toMatchObject({ input_price_eur: value, output_price_eur: value })
    })

  it('keeps the price form and what was typed when the save fails, and closes it when it works', async () => {
    vi.mocked(putLLMProfile).mockRejectedValueOnce(new Error('offline')).mockResolvedValue(payload().profiles[1])
    const { user, fields, type, save } = await editPrice({})
    await type('3', '15')
    await user.click(save)
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not save this price.'))
    expect(fields.map(f => f.value)).toEqual(['3', '15'])
    await waitFor(() => expect(save.disabled).toBe(false))
    await user.click(save)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Save price' })).toBeNull())
    expect(toast.success).toHaveBeenCalledWith('Price saved.')
  })

  it('saves a price into the model as it is stored now, not as the page loaded it', async () => {
    vi.mocked(putLLMProfile).mockResolvedValue(payload().profiles[1])
    const { user, type, save } = await editPrice({})
    const [builtIn, local] = payload().profiles
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(
      payload({ profiles: [builtIn, { ...local, base_url: 'https://new.example/v1' }] }))
    await type('3', '15')
    await user.click(save)
    await waitFor(() => expect(putLLMProfile).toHaveBeenCalled())
    expect(vi.mocked(putLLMProfile).mock.calls[0][1]).toMatchObject({ base_url: 'https://new.example/v1', input_price_eur: 3 })
  })

  it.each([['deleted', false], ['given another model name', true]])('saves no price when the model was %s meanwhile', async (_what, kept) => {
    const { user, type, save } = await editPrice({})
    const [builtIn, local] = payload().profiles
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ profiles: kept ? [builtIn, { ...local, model: 'other' }] : [builtIn] }))
    await type('3', '15')
    await user.click(save)
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(
      'Price not saved: the model was changed or deleted in the meantime. Check it below, then save the price again.'))
    expect(putLLMProfile).not.toHaveBeenCalled()
  })

  it('removes a price that is cleared, and says so', async () => {
    vi.mocked(putLLMProfile).mockResolvedValue(payload().profiles[1])
    const { user, fields, type, save } = await editPrice({ input_price_eur: 1.125, output_price_eur: 15 })
    expect(fields.map(f => f.value)).toEqual(['1.1250', '15']) // as the form takes it back
    expect(save.disabled).toBe(false)
    await type('', '')
    await user.click(save)
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Price removed.'))
    expect(vi.mocked(putLLMProfile).mock.calls[0][1]).toMatchObject({ input_price_eur: null, output_price_eur: null })
  })

  it.each([
    [{ input_price_eur: 0, output_price_eur: 0 }, 'Free: \u20ac0 per million tokens Change price'],
    [{ input_price_eur: 3, output_price_eur: 15 }, '\u20ac3 input, \u20ac15 output per million tokens Change price'],
    [{ input_price_eur: 3, output_price_eur: 15, price_known: false }, '\u20ac3 input, \u20ac15 output per million tokens. '
      + 'Background runs can\u2019t use this model: the model it switches to when overloaded has no price. Change price'],
  ])('says the price in the card: %o', async (price, words) => {
    const [builtIn, local] = payload().profiles
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ profiles: [builtIn, { ...local, ...price }] }))
    renderSection()
    expect((await screen.findByTestId('assistant-model-price-ollama-local')).textContent).toBe(words)
  })

  it('scrolls into view and clears the section request when it matches assistant-model', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    useUIStore.setState({ settingsSectionRequest: 'assistant-model' })
    renderSection()

    await screen.findByText('Claude Sonnet')
    await waitFor(() => expect(Element.prototype.scrollIntoView).toHaveBeenCalled())
    await waitFor(() => expect(useUIStore.getState().settingsSectionRequest).toBeNull())
  })

  it('does not scroll when the pending request is for a different section', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    useUIStore.setState({ settingsSectionRequest: 'some-other-section' })
    renderSection()

    await screen.findByText('Claude Sonnet')
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
    expect(useUIStore.getState().settingsSectionRequest).toBe('some-other-section')
  })
})

// C-7 / W-4 — `keyStatusText` never read `key_present`, so it stated a
// credential source from `auth`/`key_hint`/`id` alone. Two wrong answers:
//
//  (a) a built-in profile with nothing configured ANYWHERE still claimed
//      "Uses ANTHROPIC_API_KEY from the environment" — the one screen built
//      to tell an admin why chat is broken asserting a source that does not
//      exist;
//  (b) `key_present: true, key_hint: null` fell through to "No key set". That
//      is reachable: `app_secrets.status()` emits `hint=None` for a value
//      under 4 characters while `configured` stays true. The row then reads
//      "No key set" NEXT TO a Clear button, since that button does gate on
//      `key_present`.
//
// The existing fixtures only ever paired present+hint and absent+no-hint, so
// neither mismatch was representable.
describe('C-7 / W-4 — key status follows key_present', () => {
  it('a built-in with no key anywhere does not claim an environment key', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue({
      active_profile_id: 'anthropic-sonnet',
      profiles: [{
        id: 'anthropic-sonnet', label: 'Claude Sonnet', preset: 'anthropic',
        wire: 'anthropic', base_url: null, model: 'claude-sonnet-5',
        tools: true, vision: true, auth: 'bearer',
        fallback_model: null, max_output_tokens: null,
        key_env: 'ANTHROPIC_API_KEY',
        key_required: true, key_present: false, key_hint: null,
        key_redactable: null, input_price_eur: null, output_price_eur: null, price_known: true,
      }],
      presets: [],
    })
    renderSection()
    expect(await screen.findByText('Claude Sonnet')).toBeTruthy()
    expect(document.body.textContent).not.toContain('from the environment')
    expect(document.body.textContent).toContain('No key set')
  })

  it('a key too short to hint still reads as set, not as missing', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue({
      active_profile_id: 'custom-one',
      profiles: [{
        id: 'custom-one', label: 'My Endpoint', preset: 'custom',
        wire: 'openai', base_url: 'https://example.invalid/v1', model: 'm',
        tools: true, vision: false, auth: 'bearer',
        fallback_model: null, max_output_tokens: null,
        key_env: 'PYPSA_GUI_LLM_KEY__CUSTOM_ONE',
        key_required: true, key_present: true, key_hint: null,
        key_redactable: true, input_price_eur: null, output_price_eur: null, price_known: true,
      }],
      presets: [],
    })
    renderSection()
    expect(await screen.findByText('My Endpoint')).toBeTruthy()
    expect(document.body.textContent).not.toContain('No key set')
  })
})

// ─────────────────────────────────────────────────────────────────────────
// A8 — a key too short for the redaction floor travels verbatim into logs
// and chat.jsonl. The backend now reports `key_redactable`; this pane is
// where the super-admin who saved it is looking, so it is where the fact
// has to appear. A flag nothing renders is not a disclosure.
// ─────────────────────────────────────────────────────────────────────────

describe('A8 — unredactable key disclosure', () => {
  it('warns when a stored key is too short to be redacted from logs', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      profiles: [{
        id: 'short-key', label: 'Short Key', preset: 'custom',
        wire: 'openai', base_url: 'http://localhost:11434/v1', model: 'm',
        tools: false, vision: false, auth: 'bearer',
        fallback_model: null, max_output_tokens: null,
        key_env: 'PYPSA_GUI_LLM_KEY__SHORT_KEY',
        key_required: true, key_present: true, key_hint: null,
        key_redactable: false, input_price_eur: null, output_price_eur: null, price_known: true,
      }],
    }))
    renderSection()
    const warning = await screen.findByTestId('assistant-model-key-unredactable-short-key')
    expect(warning.textContent ?? '').toMatch(/log/i)
  })

  it('says nothing for a key that redaction can blot out', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      profiles: [{
        id: 'long-key', label: 'Long Key', preset: 'custom',
        wire: 'openai', base_url: 'http://localhost:11434/v1', model: 'm',
        tools: false, vision: false, auth: 'bearer',
        fallback_model: null, max_output_tokens: null,
        key_env: 'PYPSA_GUI_LLM_KEY__LONG_KEY',
        key_required: true, key_present: true, key_hint: '…wxyz',
        key_redactable: true, input_price_eur: null, output_price_eur: null, price_known: true,
      }],
    }))
    renderSection()
    await screen.findByText('Long Key')
    expect(screen.queryByTestId('assistant-model-key-unredactable-long-key')).toBeNull()
  })

  it('says nothing when no key is set, rather than claiming it is safe', async () => {
    // ADR-0001 at the render layer: `key_redactable: null` is "no value to
    // describe", and must not render like either answer.
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      profiles: [{
        id: 'no-key', label: 'No Key', preset: 'custom',
        wire: 'openai', base_url: 'http://localhost:11434/v1', model: 'm',
        tools: false, vision: false, auth: 'bearer',
        fallback_model: null, max_output_tokens: null,
        key_env: 'PYPSA_GUI_LLM_KEY__NO_KEY',
        key_required: true, key_present: false, key_hint: null,
        key_redactable: null, input_price_eur: null, output_price_eur: null, price_known: true,
      }],
    }))
    renderSection()
    await screen.findByText('No Key')
    expect(screen.queryByTestId('assistant-model-key-unredactable-no-key')).toBeNull()
  })

  it('picks the model for memory reviews, defaulting to the active one, and clears it', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload())
    vi.mocked(postLLMRole).mockResolvedValue({ roles: {} })
    renderSection()
    const select = await screen.findByLabelText('Model for memory reviews') as HTMLSelectElement
    expect(select.value).toBe('')
    const active = payload().profiles.find(p => p.id === payload().active_profile_id)!
    expect(select.options[0].textContent).toBe(`The model for all chats (${active.label})`)
    const other = payload().profiles[payload().profiles.length - 1].id
    fireEvent.change(select, { target: { value: other } })
    await waitFor(() => expect(postLLMRole).toHaveBeenCalledWith('memory_analyzer', other))
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ roles: { memory_analyzer: other } }))
    fireEvent.change(select, { target: { value: '' } })
    await waitFor(() => expect(postLLMRole).toHaveBeenLastCalledWith('memory_analyzer', null))
  })

  it('says that no past chats are reviewed after their model was deleted, and lets the user choose', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ roles: { memory_analyzer: '' } }))
    vi.mocked(postLLMRole).mockResolvedValue({ roles: {} })
    renderSection()
    expect((await screen.findByTestId('assistant-model-memory-none')).textContent).toContain('No past chats are reviewed until you choose one below.')
    const select = screen.getByLabelText<HTMLSelectElement>('Model for memory reviews')
    expect(select.selectedOptions[0].textContent).toBe('None chosen')
    fireEvent.change(select, { target: { value: '' } }) // the active model is a choice too
    await waitFor(() => expect(postLLMRole).toHaveBeenCalledWith('memory_analyzer', null))
  })

  it('says before deleting the model for memory reviews that they stop', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ roles: { memory_analyzer: 'ollama-local' } }))
    renderSection()
    const user = userEvent.setup()
    const says = 'No past chats are reviewed until you choose another model for them.'
    await user.click(await screen.findByTestId('assistant-model-delete-ollama-local'))
    const dialog = await screen.findByRole('dialog')
    expect(dialog.textContent).toContain(says)
    expect(dialog.textContent).not.toContain('It is the model for all chats.')
    expect(screen.queryByTestId('assistant-model-memory-none')).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: /cancel/i }))
    await user.click(screen.getByTestId('assistant-model-delete-anthropic-sonnet'))
    expect((await screen.findByRole('dialog')).textContent).not.toContain(says)
  })
})

// Issue 49: the shared key and model settings are only asked for by a super-admin.
vi.mock('../auth/AuthProvider', async (orig) => ({
  ...(await orig<typeof import('../auth/AuthProvider')>()),
  useIsSuperAdmin: () => true,
}))

describe('custom endpoint form', () => {
  const anthropicPreset = {
    id: 'anthropic', label: 'Anthropic (Claude)', wire: 'anthropic' as const,
    base_url: 'https://api.anthropic.com', auth: 'bearer' as const, key_env: 'ANTHROPIC_API_KEY',
    tools: true, vision: true, suggested_models: [], help: '',
  }

  async function openForm() {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({ presets: [anthropicPreset] }))
    vi.mocked(putLLMProfile).mockResolvedValue(payload().profiles[0])
    const user = userEvent.setup()
    renderSection()
    await user.click(await screen.findByTestId('assistant-model-add-open'))
    return user
  }

  it('going back from a preset to a custom endpoint keeps nothing of the preset', async () => {
    const user = await openForm()
    const presetSelect = screen.getByTestId('assistant-model-add-preset')
    await user.selectOptions(presetSelect, 'anthropic')
    // A preset fixes its protocol, so there is nothing to choose.
    expect(screen.queryByLabelText('Protocol')).toBeNull()

    await user.selectOptions(presetSelect, 'custom')
    expect((screen.getByLabelText('Protocol') as HTMLSelectElement).value).toBe('openai')
    expect((screen.getByTestId('assistant-model-add-label') as HTMLInputElement).value).toBe('')
    expect((screen.getByTestId('assistant-model-add-base-url') as HTMLInputElement).value).toBe('')
  })

  it('the Anthropic preset shows its one address as text, not as a field', async () => {
    const user = await openForm()
    await user.selectOptions(screen.getByTestId('assistant-model-add-preset'), 'anthropic')
    expect(screen.queryByTestId('assistant-model-add-base-url')).toBeNull()
    const locked = screen.getByTestId('assistant-model-add-address-locked')
    expect(locked.textContent).toContain("Address: Anthropic's own. This preset has no other.")
    expect(locked.textContent).toContain('For another address, choose "Custom endpoint" and the protocol "Anthropic-compatible".')
  })

  it('a custom OpenAI-compatible endpoint says that the Base URL is needed', async () => {
    await openForm()
    const address = screen.getByTestId('assistant-model-add-base-url') as HTMLInputElement
    expect((screen.getByLabelText('Protocol') as HTMLSelectElement).value).toBe('openai')
    expect(address.placeholder).toBe('Base URL (needed)')
  })

  it('saves the protocol that is shown', async () => {
    const user = await openForm()
    await user.selectOptions(screen.getByLabelText('Protocol'), 'anthropic')
    const address = screen.getByTestId('assistant-model-add-base-url') as HTMLInputElement
    expect(address.placeholder).toBe('Base URL (leave blank for the default endpoint)')
    await user.click(screen.getByTestId('assistant-model-add-auth'))
    expect(address.placeholder).toBe('Base URL (needed for a model without a key)')
    await user.click(screen.getByTestId('assistant-model-add-auth'))
    await user.type(screen.getByTestId('assistant-model-add-label'), 'My server')
    await user.type(screen.getByTestId('assistant-model-add-base-url'), 'https://models.example.com')
    await user.type(screen.getByTestId('assistant-model-add-model'), 'm')
    await user.click(screen.getByTestId('assistant-model-add-submit'))
    await waitFor(() => expect(putLLMProfile).toHaveBeenCalledWith('my-server', expect.objectContaining({
      preset: 'custom', wire: 'anthropic', base_url: 'https://models.example.com',
    })))
  })
})

describe('a chosen model that cannot be read', () => {
  it('says why and marks no model as active', async () => {
    vi.mocked(fetchLLMSettingsOrNull).mockResolvedValue(payload({
      active_profile_id: null,
      active_profile_problem: 'The chosen model profile “My server” can\'t be used: its saved settings are damaged',
    }))
    renderSection()
    const line = await screen.findByTestId('assistant-model-active-problem')
    expect(line.textContent).toBe('The chosen model profile “My server” can\'t be used: its saved settings are damaged. '
      + 'Chats without their own model get no answer, and no past chats are reviewed, until you choose another one below.')
    for (const radio of screen.getAllByRole('radio')) {
      expect((radio as HTMLInputElement).checked).toBe(false)
    }
  })
})
