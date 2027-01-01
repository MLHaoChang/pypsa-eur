/**
 * Task 15 — the super-admin surface for LLM connection profiles: which one
 * answers in chat, its key, whether it currently connects, add/delete.
 *
 * HOSTING. Rendered from pages/LocalSettings.tsx, ABOVE that pane's
 * `state == null` early return, because this section's own availability is
 * independent of the desktop-only local-settings routes — see
 * useLLMSettings.ts. Section anchor id `assistant-model` is how
 * requestSettingsSection('assistant-model') (uiStore) finds this element to
 * scroll it into view after the settings SlidePanel remounts.
 *
 * SECURITY. `LLMProfileOut` carries `key_present`/`key_hint` (last four
 * characters) and NEVER a key value (api/llmSettings.ts's own header
 * explains why). This component must not — and does not — ever seed an
 * input with a stored value: `keyDrafts` starts and is reset to `''`, never
 * to `profile.key_hint`. Connection-test copy is keyed off the typed
 * `TestVerdict`, never off a server-supplied message string, so it cannot
 * leak a base_url or upstream exception text either.
 *
 * FOUR-STATE DISCIPLINE (fix round 1, ADR-0001 in a new place — matches how
 * Task 13 handles the chat profile dropdown): loading / error / "not for
 * you" / ready are four DISTINCT renders, not three:
 *   - loading  → nothing yet (`isLoading`).
 *   - error    → a visible, labelled outage state with a retry affordance
 *                (`isError`) — NEVER the same as "hidden" or "no profiles".
 *   - not for you → nothing, permanently for this session (`data === null`,
 *                a 403/404 `fetchLLMSettingsOrNull` mapped for us).
 *   - ready    → the profile list (`data` is the payload).
 * `useLocalSettings` (hooks/useLocalSettings.ts) still collapses error into
 * its null/"not available" state — that is a DELIBERATE, pre-existing
 * choice this task does not touch, not an inconsistency to fix here; see
 * that hook's own header.
 */
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'

import {
  deleteLLMProfile,
  deleteLLMProfileKey,
  fetchLLMSettingsOrNull,
  postLLMActive,
  postLLMRole,
  postLLMTest,
  putLLMProfile,
  putLLMProfileKey,
  type LLMProfileIn,
  type LLMProfileOut,
  type PresetOut,
  type TestVerdict,
} from '../api/llmSettings'
import { useInvalidateLLMSettings, useLLMSettings } from '../hooks/useLLMSettings'
import { CHAT_PROFILES_QUERY_KEY } from '../hooks/useChatProfiles'
import { newFrame } from '../frame/frameSwitch'
import { useUIStore } from '../store/uiStore'
import { Heading } from '../ui/Heading'
import { confirmToast } from '../utils/toasts'
import { ConfirmDialog } from './ConfirmDialog'

const ABOUT = 'Choose which model answers in the chat assistant, and manage its connection.'

/**
 * The two ids `services/llm_config.py` synthesizes in code and never lets a
 * file entry override — see `_BUILTIN_IDS` there. Exported so ApiKeySetup
 * can ask the same question ("is the built-in Anthropic profile active?")
 * without duplicating the literal ids.
 */
export const BUILTIN_ANTHROPIC_PROFILE_IDS = new Set(['anthropic-sonnet', 'anthropic-opus'])

function isLocalHost(baseUrl: string | null): boolean {
  if (!baseUrl) return false
  try {
    const { hostname } = new URL(baseUrl)
    return hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '0.0.0.0'
      || hostname.endsWith('.local')
  } catch {
    return false
  }
}

/**
 * Fixed copy per verdict — deliberately not derived from anything the server
 * sent, per the file header's security note. `unreachable` alone branches on
 * whether the profile's base_url looks local, per the spec ("say the
 * endpoint may not be running"); it names no host, port or path.
 */
function verdictCopy(
  verdict: TestVerdict,
  ctx: { latencyMs: number | null; isLocal: boolean; label: string },
): string {
  switch (verdict) {
    case 'ok':
      return ctx.latencyMs != null ? `Connected — ${ctx.latencyMs} ms.` : 'Connected.'
    case 'unreachable':
      return ctx.isLocal
        ? 'Could not reach the endpoint — it may not be running. Start it and test again.'
        : 'Could not reach the endpoint. Check that it is online and reachable from this machine.'
    case 'unauthorized':
      // The chat's sentence ends "Check it in Settings, Assistant model."; the reader is here already.
      return `The endpoint rejected the key of "${ctx.label}". Check that it is correct and has not expired.`
    case 'model_not_found':
      return "The endpoint doesn't recognize this model id. Check the spelling, or pick a suggested model."
    case 'invalid_request':
      return 'The request was rejected as malformed. Check the model id and profile settings.'
  }
}

/**
 * A profile's key status line — never the value, per the file header.
 *
 * C-7 / W-4 — `key_present` is the ONLY field that answers "is there a key",
 * and this function used to ignore it, inferring from `auth`/`key_hint`/`id`
 * instead. That gave two wrong answers:
 *
 *   * a built-in with nothing configured anywhere still claimed "Uses
 *     ANTHROPIC_API_KEY from the environment" — the one screen built to tell
 *     an admin why chat is broken, asserting a credential source that does
 *     not exist;
 *   * a key too short to hint (`app_secrets.status()` returns `hint=None`
 *     under 4 characters while `configured` stays true) read as "No key set",
 *     rendered next to a Clear button, since that button DOES gate on
 *     `key_present`.
 *
 * Presence first, then how much we can say about it.
 */
function keyStatusText(profile: LLMProfileOut): string {
  if (profile.auth === 'none') return 'No key needed'
  if (!profile.key_present) return 'No key set'
  if (profile.key_hint) return `Key set — ending ${profile.key_hint}`
  if (BUILTIN_ANTHROPIC_PROFILE_IDS.has(profile.id)) {
    return 'Uses ANTHROPIC_API_KEY from the environment'
  }
  return 'Key set'
}

function slugify(label: string): string {
  const slug = label.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  return (slug || 'profile').slice(0, 48)
}

function uniqueId(base: string, taken: ReadonlySet<string>): string {
  if (!taken.has(base)) return base
  for (let n = 2; ; n++) {
    const candidate = `${base.slice(0, 44)}-${n}`
    if (!taken.has(candidate)) return candidate
  }
}

type TestState = { verdict: TestVerdict; latencyMs: number | null } | 'pending' | 'error'

interface ProfileRowProps {
  profile: LLMProfileOut
  active: boolean
  onActivate: () => void
  keyDraft: string
  onKeyDraftChange: (v: string) => void
  onSaveKey: () => void
  onClearKey: () => void
  savingKey: boolean
  testState: TestState | undefined
  onTest: () => void
  onDelete: () => void
  onSavePrice: (price: Price) => Promise<unknown>
}

type Price = Pick<LLMProfileOut, 'input_price_eur' | 'output_price_eur'>

const MODEL_CHANGED = 'Price not saved: the model was changed or deleted in the meantime. Check it below, then save the price again.'
const MAX_PRICE = 1_000_000 // the server's own limit (llm_config)
// "1,500" is 1.5 to one reader and 1500 to another.
const TWO_WAYS = /^(?!0+[.,])\d+[.,]\d{3}$|[.,].*[.,]/

/** Two typed prices as numbers, both null when both are blank; or what is wrong with them. */
function readPrice(input: string, output: string): { price: Price; problem?: undefined } | { price?: undefined; problem: string } {
  const typed = [input.trim(), output.trim()]
  if (typed.every(t => !t)) return { price: { input_price_eur: null, output_price_eur: null } }
  if (typed.some(t => TWO_WAYS.test(t))) return { problem: 'Write 1500 or 1.5, without a thousands separator.' }
  if (!typed.every(t => /^(\d+[.,]?\d*|[.,]\d+)$/.test(t))) return { problem: 'Give both prices as numbers, or leave both blank.' }
  const [i, o] = typed.map(t => Number(t.replace(',', '.')))
  if (Math.max(i, o) > MAX_PRICE) return { problem: 'Prices go up to \u20ac1,000,000 per million tokens.' }
  return { price: { input_price_eur: i, output_price_eur: o } }
}

/** A stored price as `readPrice` takes it back: 1.125 becomes "1.1250". */
function priceText(price: number | null): string {
  const text = price === null ? '' : String(price)
  return TWO_WAYS.test(text) ? `${text}0` : text
}

function PriceFields({ input, output, onInput, onOutput, idPrefix }: {
  input: string; output: string; onInput: (v: string) => void; onOutput: (v: string) => void; idPrefix: string
}) {
  const { problem } = readPrice(input, output)
  const field = (which: 'input' | 'output', value: string, onChange: (v: string) => void) => (
    <label className="flex items-center gap-2 text-xs text-muted">
      {which === 'input' ? 'Input' : 'Output'}
      <input
        className="w-20 rounded border border-border bg-bg px-2 py-1 text-xs text-text"
        inputMode="decimal"
        value={value}
        onChange={e => onChange(e.target.value)}
        data-testid={`${idPrefix}-price-${which}`}
      />
    </label>
  )
  return (
    <fieldset>
      <legend className="text-xs text-muted mb-1">Price in EUR per million tokens (0 for a local model)</legend>
      <div className="flex items-center gap-3">
        {field('input', input, onInput)}
        {field('output', output, onOutput)}
      </div>
      <p className="mt-1 text-[11px] text-muted">
        Background runs need a price to keep their cost limit. Leave both blank if you don&apos;t know it: the app
        then uses its own price for this model, if it has one.
      </p>
      {problem && <p className="mt-1 text-[11px] text-warn" role="status">{problem}</p>}
    </fieldset>
  )
}

/** The server's own profiles: it knows their prices and refuses an edit. */
const BUILT_IN = new Set(['anthropic-sonnet', 'anthropic-opus'])

/** A custom profile's price and its small editor. */
function PriceRow({ profile, onSave }: { profile: LLMProfileOut; onSave: (price: Price) => Promise<unknown> }) {
  const [editing, setEditing] = useState(false)
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [saving, setSaving] = useState(false)
  const own = profile.input_price_eur !== null && profile.output_price_eur !== null
  const { price } = readPrice(input, output)
  const nothingToSave = !own && price?.input_price_eur === null
  // The form stays open, with what was typed, until the save has worked.
  const save = async () => {
    if (!price) return
    setSaving(true)
    try {
      await onSave(price)
      setEditing(false)
    } catch { /* said by the caller */ } finally {
      setSaving(false)
    }
  }
  if (!editing) {
    return (
      <p className={`text-xs ${profile.price_known ? 'text-muted' : 'text-warn'}`} data-testid={`assistant-model-price-${profile.id}`}>
        {own ? (profile.input_price_eur === 0 && profile.output_price_eur === 0 ? 'Free: €0 per million tokens'
          : `€${profile.input_price_eur} input, €${profile.output_price_eur} output per million tokens`)
          : profile.price_known ? 'The app knows this model\u2019s price'
            : 'No price: background runs can\u2019t use this model'}
        {own && !profile.price_known
          && '. Background runs can\u2019t use this model: the model it switches to when overloaded has no price.'}{' '}
        <button
          type="button"
          className="underline text-muted hover:text-text"
          onClick={() => {
            setInput(priceText(profile.input_price_eur))
            setOutput(priceText(profile.output_price_eur))
            setEditing(true)
          }}
        >
          {own ? 'Change price' : 'Set price'}
        </button>
      </p>
    )
  }
  return (
    <div className="space-y-1">
      <PriceFields input={input} output={output} onInput={setInput} onOutput={setOutput}
        idPrefix={`assistant-model-${profile.id}`} />
      <div className="flex items-center gap-2">
        <button
          type="button"
          className="rounded border border-border px-2 py-1 text-xs disabled:opacity-50"
          disabled={!price || nothingToSave || saving}
          onClick={save}
        >
          Save price
        </button>
        <button type="button" className="text-xs text-muted underline" onClick={() => setEditing(false)}>Cancel</button>
      </div>
    </div>
  )
}

function ProfileRow({
  profile, active, onActivate,
  keyDraft, onKeyDraftChange, onSaveKey, onClearKey, savingKey,
  testState, onTest, onDelete, onSavePrice,
}: ProfileRowProps) {
  const testing = testState === 'pending'
  return (
    <li
      className="rounded border border-border p-3 space-y-2"
      data-testid={`assistant-model-row-${profile.id}`}
    >
      <div className="flex items-start gap-2">
        <input
          type="radio"
          name="assistant-active-profile"
          checked={active}
          onChange={onActivate}
          aria-label={`Use ${profile.label} as the active model`}
          data-testid={`assistant-model-radio-${profile.id}`}
          className="mt-1"
        />
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-medium">{profile.label}</span>
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-panel border border-border text-muted">
              {profile.wire}
            </span>
            {active && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-accent/20 text-accent">
                Active
              </span>
            )}
          </div>
          <p className="text-xs text-muted">{profile.model}</p>
        </div>
        <button
          type="button"
          className="text-[11px] underline text-muted hover:text-danger"
          data-testid={`assistant-model-delete-${profile.id}`}
          onClick={onDelete}
        >
          Delete
        </button>
      </div>

      <p className="text-xs text-muted">{keyStatusText(profile)}</p>
      {profile.problem && (
        <p className="text-xs text-warn" data-testid={`assistant-model-problem-${profile.id}`}>
          {profile.problem}
        </p>
      )}
      {!BUILT_IN.has(profile.id) && <PriceRow profile={profile} onSave={onSavePrice} />}

      {/*
        A8 — a key below the server's redaction floor cannot be blotted out
        of logs or chat transcripts and appears in them verbatim. The person
        who can act on that is the admin reading this pane, and this is the
        only screen that knows.

        Gated on `=== false`, never on falsiness: `null` means "no value to
        describe" (no key set, or a keyless profile) and must render as
        nothing at all, not as a warning (ADR-0001).
      */}
      {profile.key_redactable === false && (
        <p
          className="text-xs text-warn"
          data-testid={`assistant-model-key-unredactable-${profile.id}`}
        >
          This key is too short to be hidden from logs — it will appear in
          full in the app log and in saved chat transcripts. Use a longer key
          if that matters here.
        </p>
      )}

      {profile.auth === 'bearer' && (
        <div className="flex items-center gap-2">
          <input
            type="password"
            className="flex-1 rounded border border-border bg-bg px-2 py-1 text-xs text-text focus:outline-none focus:border-accent"
            placeholder="Paste a new key…"
            value={keyDraft}
            onChange={e => onKeyDraftChange(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            data-testid={`assistant-model-key-input-${profile.id}`}
          />
          <button
            type="button"
            className="rounded border border-border px-2 py-1 text-xs disabled:opacity-50"
            disabled={!keyDraft.trim() || savingKey}
            onClick={onSaveKey}
            data-testid={`assistant-model-key-save-${profile.id}`}
          >
            Save
          </button>
          {profile.key_present && (
            <button
              type="button"
              className="rounded border border-border px-2 py-1 text-xs disabled:opacity-50"
              onClick={onClearKey}
              data-testid={`assistant-model-key-clear-${profile.id}`}
            >
              Clear
            </button>
          )}
        </div>
      )}

      <div>
        <button
          type="button"
          className="rounded border border-border px-2 py-1 text-xs disabled:opacity-50"
          disabled={testing}
          onClick={onTest}
          data-testid={`assistant-model-test-${profile.id}`}
        >
          {testing ? 'Testing…' : 'Test connection'}
        </button>
        {testState && testState !== 'pending' && (
          <p
            className={`mt-1 text-xs ${testState === 'error' || testState.verdict !== 'ok' ? 'text-danger' : 'text-success'}`}
            data-testid={`assistant-model-test-result-${profile.id}`}
          >
            {testState === 'error'
              ? 'Could not run the test — try again.'
              : verdictCopy(testState.verdict, {
                latencyMs: testState.latencyMs,
                isLocal: isLocalHost(profile.base_url),
                label: profile.label,
              })}
          </p>
        )}
      </div>
    </li>
  )
}

interface AddProfileFormProps {
  presets: PresetOut[]
  takenIds: ReadonlySet<string>
  pending: boolean
  onCancel: () => void
  onSubmit: (id: string, body: LLMProfileIn) => void
}

function AddProfileForm({ presets, takenIds, pending, onCancel, onSubmit }: AddProfileFormProps) {
  const [presetId, setPresetId] = useState<string>('custom')
  const [label, setLabel] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [wire, setWire] = useState<'anthropic' | 'openai'>('openai')
  const [auth, setAuth] = useState<'bearer' | 'none'>('bearer')
  const [tools, setTools] = useState(true)
  const [vision, setVision] = useState(true)
  const [inputPrice, setInputPrice] = useState('')
  const [outputPrice, setOutputPrice] = useState('')
  const { price } = readPrice(inputPrice, outputPrice)

  const preset = presets.find(p => p.id === presetId) ?? null
  const suggestedModels = preset?.suggested_models ?? []

  function applyPreset(id: string) {
    setPresetId(id)
    const p = presets.find(x => x.id === id)
    if (!p) {
      // "Custom endpoint": nothing of the preset chosen before may stay behind.
      setLabel('')
      setBaseUrl('')
      setWire('openai')
      setAuth('bearer')
      setTools(true)
      setVision(true)
      return
    }
    setLabel(p.label)
    setBaseUrl(p.base_url ?? '')
    setWire(p.wire)
    setAuth(p.auth)
    setTools(p.tools)
    setVision(p.vision)
  }

  // The two cases the server refuses without an address (llm_config.endpoint_problem).
  const baseUrlNeeded = preset === null
    ? wire === 'openai' || auth === 'none'
    : wire === 'anthropic' && auth === 'none'

  function submit() {
    const trimmedLabel = label.trim()
    const trimmedModel = model.trim()
    if (!trimmedLabel || !trimmedModel || !price) return
    const id = uniqueId(slugify(trimmedLabel), takenIds)
    const body: LLMProfileIn = {
      label: trimmedLabel,
      preset: preset ? preset.id : 'custom',
      wire,
      // The Anthropic preset shows no address field: its own address is meant.
      base_url: preset?.id === 'anthropic' ? null : baseUrl.trim() || null,
      model: trimmedModel,
      tools,
      vision,
      auth,
      ...price,
    }
    onSubmit(id, body)
  }

  return (
    <div className="rounded border border-border p-3 space-y-2" data-testid="assistant-model-add-form">
      <div>
        <label className="text-xs text-muted block mb-1" htmlFor="assistant-model-add-preset">
          Start from a preset
        </label>
        <select
          id="assistant-model-add-preset"
          className="w-full rounded border border-border bg-bg px-2 py-1 text-xs"
          value={presetId}
          onChange={e => applyPreset(e.target.value)}
          data-testid="assistant-model-add-preset"
        >
          <option value="custom">Custom endpoint</option>
          {presets.map(p => (
            <option key={p.id} value={p.id}>{p.label}</option>
          ))}
        </select>
      </div>

      <input
        className="w-full rounded border border-border bg-bg px-2 py-1 text-xs"
        placeholder="Label"
        value={label}
        onChange={e => setLabel(e.target.value)}
        data-testid="assistant-model-add-label"
      />
      {preset === null && (
        <div>
          <label className="text-xs text-muted block mb-1" htmlFor="assistant-model-add-wire">
            Protocol
          </label>
          <select
            id="assistant-model-add-wire"
            className="w-full rounded border border-border bg-bg px-2 py-1 text-xs"
            value={wire}
            onChange={e => setWire(e.target.value === 'anthropic' ? 'anthropic' : 'openai')}
            data-testid="assistant-model-add-wire"
          >
            <option value="openai">OpenAI-compatible</option>
            <option value="anthropic">Anthropic-compatible</option>
          </select>
        </div>
      )}
      {preset?.id === 'anthropic' ? (
        // The server refuses any other address for this preset; the field is not offered.
        <p className="text-xs text-muted" data-testid="assistant-model-add-address-locked">
          Address: Anthropic's own. This preset has no other.
          <br />
          For another address, choose "Custom endpoint" and the protocol "Anthropic-compatible".
        </p>
      ) : (
        <input
          className="w-full rounded border border-border bg-bg px-2 py-1 text-xs"
          placeholder={baseUrlNeeded
            ? (wire === 'openai' ? 'Base URL (needed)' : 'Base URL (needed for a model without a key)')
            : 'Base URL (leave blank for the default endpoint)'}
          value={baseUrl}
          onChange={e => setBaseUrl(e.target.value)}
          data-testid="assistant-model-add-base-url"
        />
      )}
      <input
        className="w-full rounded border border-border bg-bg px-2 py-1 text-xs"
        placeholder="Model id"
        list="assistant-model-add-model-suggestions"
        value={model}
        onChange={e => setModel(e.target.value)}
        data-testid="assistant-model-add-model"
      />
      <datalist id="assistant-model-add-model-suggestions">
        {suggestedModels.map(m => <option key={m} value={m} />)}
      </datalist>

      <div className="flex items-center gap-4 text-xs">
        <label className="flex items-center gap-1">
          <input
            type="checkbox"
            checked={tools}
            onChange={e => setTools(e.target.checked)}
            data-testid="assistant-model-add-tools"
          />
          Tools
        </label>
        <label className="flex items-center gap-1">
          <input
            type="checkbox"
            checked={vision}
            onChange={e => setVision(e.target.checked)}
            data-testid="assistant-model-add-vision"
          />
          Vision
        </label>
        <label className="flex items-center gap-1">
          <input
            type="checkbox"
            checked={auth === 'bearer'}
            onChange={e => setAuth(e.target.checked ? 'bearer' : 'none')}
            data-testid="assistant-model-add-auth"
          />
          Needs a key
        </label>
      </div>

      <PriceFields input={inputPrice} output={outputPrice} onInput={setInputPrice} onOutput={setOutputPrice}
        idPrefix="assistant-model-add" />

      <div className="flex items-center gap-2">
        <button
          type="button"
          className="rounded border border-border px-2 py-1 text-xs disabled:opacity-50"
          disabled={pending || !label.trim() || !model.trim() || !price}
          onClick={submit}
          data-testid="assistant-model-add-submit"
        >
          {pending ? 'Saving…' : 'Save model'}
        </button>
        <button
          type="button"
          className="text-xs text-muted underline"
          onClick={onCancel}
          data-testid="assistant-model-add-cancel"
        >
          Cancel
        </button>
      </div>
    </div>
  )
}

const NO_MODEL = '?' // no profile has this id

export default function AssistantModelSettings() {
  const { data, isLoading, isError, refetch } = useLLMSettings()
  const invalidateLLM = useInvalidateLLMSettings()
  const qc = useQueryClient()
  const sectionRef = useRef<HTMLDivElement>(null)
  const settingsSectionRequest = useUIStore(s => s.settingsSectionRequest)
  const clearSettingsSectionRequest = useUIStore(s => s.clearSettingsSectionRequest)

  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({})
  const [testResults, setTestResults] = useState<Record<string, TestState>>({})
  const [deleteTarget, setDeleteTarget] = useState<LLMProfileOut | null>(null)
  const [adding, setAdding] = useState(false)

  useEffect(() => {
    if (settingsSectionRequest !== 'assistant-model') return
    // The section renders nothing while `isLoading` or `data == null` (see
    // the early returns below), so on the FIRST commit `sectionRef.current`
    // is null — nothing to scroll to yet. Without this guard the request
    // would still get cleared here (a bare `?.` on the scroll call swallows
    // the miss), and by the time the real content mounts the request is
    // already gone: the deep-link would silently fail to scroll. Waiting for
    // a real node, and re-running once `isLoading` flips, is what makes this
    // survive the loading gap.
    if (!sectionRef.current) return
    sectionRef.current.scrollIntoView({ block: 'start' })
    clearSettingsSectionRequest()
  }, [settingsSectionRequest, clearSettingsSectionRequest, isLoading, data, isError])

  function refreshAll() {
    void invalidateLLM()
    void qc.invalidateQueries({ queryKey: CHAT_PROFILES_QUERY_KEY })
    void qc.invalidateQueries({ queryKey: ['chat', 'health'] })
    void qc.invalidateQueries({ queryKey: ['memory', 'dream-settings'] })
  }

  const activateMutation = useMutation({
    mutationFn: (id: string) => postLLMActive(id),
    onSuccess: refreshAll,
    onError: () => toast.error('Could not switch the active model.'),
  })

  const roleMutation = useMutation({
    mutationFn: (id: string | null) => postLLMRole('memory_analyzer', id),
    onSuccess: refreshAll,
    onError: () => toast.error('Could not change the model for memory reviews.'),
  })

  const saveKeyMutation = useMutation({
    mutationFn: (vars: { id: string; value: string }) => putLLMProfileKey(vars.id, vars.value),
    onSuccess: (_r, vars) => {
      setKeyDrafts(d => ({ ...d, [vars.id]: '' }))
      refreshAll()
      toast.success('Key saved.')
    },
    onError: () => toast.error('Could not save this key.'),
  })

  const clearKeyMutation = useMutation({
    mutationFn: (id: string) => deleteLLMProfileKey(id),
    onSuccess: (_r, id) => {
      setKeyDrafts(d => ({ ...d, [id]: '' }))
      refreshAll()
      toast.success('Key removed.')
    },
    onError: () => toast.error('Could not remove this key.'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteLLMProfile(id),
    onSuccess: () => {
      setDeleteTarget(null)
      refreshAll()
      toast.success('Profile deleted.')
    },
    onError: () => toast.error('Could not delete this profile.'),
  })

  const addMutation = useMutation({
    mutationFn: (vars: { id: string; body: LLMProfileIn }) => putLLMProfile(vars.id, vars.body),
    onSuccess: () => {
      setAdding(false)
      refreshAll()
      toast.success('Model added.')
    },
    onError: () => toast.error('Could not save this profile.'),
  })

  const priceMutation = useMutation({
    // The save sends the whole profile, so it starts from the stored one: this page may be older
    // than another admin's change of the address, which must not come back with the price.
    mutationFn: async ({ profile: shown, price }: { profile: LLMProfileOut; price: Price }) => {
      const p = (await fetchLLMSettingsOrNull())?.profiles.find(stored => stored.id === shown.id)
      if (p?.model !== shown.model) throw new Error(MODEL_CHANGED)
      return putLLMProfile(p.id, {
        label: p.label, preset: p.preset, wire: p.wire, base_url: p.base_url, model: p.model, tools: p.tools,
        vision: p.vision, auth: p.auth, fallback_model: p.fallback_model, max_output_tokens: p.max_output_tokens,
        ...price,
      })
    },
    onSuccess: (_saved, { price }) => {
      refreshAll()
      toast.success(price.input_price_eur === null ? 'Price removed.' : 'Price saved.')
    },
    onError: (error) => {
      const changed = error.message === MODEL_CHANGED
      if (changed) refreshAll()
      toast.error(changed ? MODEL_CHANGED : 'Could not save this price.')
    },
  })

  async function runTest(id: string) {
    setTestResults(r => ({ ...r, [id]: 'pending' }))
    try {
      const result = await postLLMTest(id)
      setTestResults(r => ({ ...r, [id]: { verdict: result.verdict, latencyMs: result.latency_ms } }))
    } catch {
      setTestResults(r => ({ ...r, [id]: 'error' }))
    }
  }

  /**
   * The OTHER models that read the same credential as `profile`.
   *
   * `DELETE .../key` clears the environment variable, not "this profile's
   * copy" — there is only one copy. For a profile on a cataloged provider
   * preset that variable is the provider-wide key (`ANTHROPIC_API_KEY`,
   * `OPENAI_API_KEY`, …), shared with every other profile on it, the two
   * built-ins included. That is deliberate: the backend keeps `DELETE
   * .../key` aimed at the shared key precisely because it is the only route
   * that can revoke one (see `delete_llm_profile`'s docstring, and the
   * narrower `_clear_namespaced_slot` that profile DELETION uses instead).
   *
   * Grouped on the server-supplied `key_env` string, never re-derived here.
   * The rule has a special case — the built-ins' `preset` is not a catalogue
   * id, yet they resolve to the `anthropic` entry's `key_env` — so a
   * client-side re-derivation would miss exactly the profiles whose silent
   * loss matters most.
   */
  function alsoLoseTheirKey(profile: LLMProfileOut): LLMProfileOut[] {
    if (!profile.key_env) return []
    return (data?.profiles ?? []).filter(
      p => p.id !== profile.id && p.key_env === profile.key_env,
    )
  }

  function requestClearKey(profile: LLMProfileOut) {
    const others = alsoLoseTheirKey(profile)
    // Naming them, not counting them: "and 2 others" does not tell an
    // operator that what is about to stop working includes the default the
    // whole instance falls back to.
    const message = others.length
      ? `Remove the stored key for "${profile.label}"? It is shared, so ` +
        `${others.map(p => `"${p.label}"`).join(', ')} will stop working ` +
        'too, until a new key is set.'
      : `Remove the stored key for "${profile.label}"? This model will ` +
        'stop working until a new key is set.'
    confirmToast(message, () => clearKeyMutation.mutate(profile.id), {
      confirmLabel: 'Remove',
      danger: true,
    })
  }

  if (isLoading) return null

  // Fix round 1 — ADR-0001 in a new place: an outage must not render
  // identically to "not for you". `fetchLLMSettingsOrNull` (api/llmSettings.ts)
  // maps ONLY 403/404 to `data === null`; anything else (a 500, a network
  // drop) rethrows and settles this query into `isError`, with `data` left
  // `undefined`. Checking `data == null` alone (loose equality also matches
  // `undefined`) would have collapsed those two very different situations
  // into the same silent nothing — an admin-facing diagnostic surface
  // vanishing during a real outage is worse than showing nothing to a member
  // it was never for. This branch MUST be checked before the `data == null`
  // one below, and must render something visibly distinct from both "hidden"
  // and the ready state's profile list — never the same shape as "no
  // profiles configured".
  if (isError) {
    return (
      <div
        ref={sectionRef}
        id="assistant-model"
        data-testid="assistant-model-settings-error"
        className="rounded border border-danger/40 bg-danger/5 p-3 space-y-2 text-xs text-danger"
      >
        <p>Could not load model settings.</p>
        <button
          type="button"
          className="underline"
          onClick={() => void refetch()}
          data-testid="assistant-model-settings-retry"
        >
          Retry
        </button>
      </div>
    )
  }

  // `null` (not `undefined` — see above) means "not for you" — a 403
  // (ordinary member) or 404 (route not mounted). See fetchLLMSettingsOrNull
  // in api/llmSettings.ts.
  if (data == null) return null

  const { profiles, active_profile_id, active_profile_problem, presets, roles } = data
  const reviewer = roles?.memory_analyzer
  const reviewsStopped = reviewer !== undefined && !profiles.some(p => p.id === reviewer)
  // With no model of their own, memory reviews follow the one for all chats and stop with it.
  const noAnswer = reviewer === undefined
    ? 'Chats without their own model get no answer, and no past chats are reviewed, until you choose another one'
    : 'Chats without their own model get no answer until you choose another one'
  const takenIds = new Set(profiles.map(p => p.id))

  return (
    <div ref={sectionRef} id="assistant-model" data-testid="assistant-model-settings" className="space-y-3">
      {newFrame() ? <Heading level={2} subtitle={ABOUT} text="Assistant model" /> : (
        <div>
          <h3 className="text-h3 font-semibold">Assistant model</h3>
          <p className="text-xs text-muted">{ABOUT}</p>
        </div>
      )}

      {active_profile_problem && (
        <p role="alert" className="text-xs text-warn" data-testid="assistant-model-active-problem">
          {active_profile_problem}. {noAnswer} below.
        </p>
      )}

      <ul className="space-y-2">
        {profiles.map(p => (
          <ProfileRow
            key={p.id}
            profile={p}
            active={p.id === active_profile_id}
            onActivate={() => activateMutation.mutate(p.id)}
            keyDraft={keyDrafts[p.id] ?? ''}
            onKeyDraftChange={v => setKeyDrafts(d => ({ ...d, [p.id]: v }))}
            onSaveKey={() => saveKeyMutation.mutate({ id: p.id, value: keyDrafts[p.id] ?? '' })}
            onClearKey={() => requestClearKey(p)}
            savingKey={saveKeyMutation.isPending && saveKeyMutation.variables?.id === p.id}
            testState={testResults[p.id]}
            onTest={() => runTest(p.id)}
            onDelete={() => setDeleteTarget(p)}
            onSavePrice={price => priceMutation.mutateAsync({ profile: p, price })}
          />
        ))}
      </ul>

      {(data.not_used ?? []).map(entry => (
        <div
          key={entry.id}
          className="rounded border border-border p-3 space-y-1"
          data-testid={`assistant-model-not-used-${entry.id}`}
        >
          <span className="text-sm font-medium">{entry.label}</span>
          <p className="text-xs text-muted">{entry.model}</p>
          <p className="text-xs text-warn">{entry.reason} It is kept as it was saved.</p>
        </div>
      ))}

      {reviewsStopped && (
        <p className="text-xs text-warn" role="status" data-testid="assistant-model-memory-none">
          The model for memory reviews can&apos;t be used or was deleted. No past chats are reviewed until you choose one below.
        </p>
      )}
      <label className="flex items-center gap-2 text-xs text-muted">
        Memory reviews use
        <select
          aria-label="Model for memory reviews"
          data-testid="assistant-model-memory-analyzer"
          value={reviewsStopped ? NO_MODEL : reviewer ?? ''}
          disabled={roleMutation.isPending}
          onChange={e => roleMutation.mutate(e.target.value || null)}
          className="h-[22px] text-[10.5px] bg-bg border border-border rounded px-1 text-text"
        >
          {reviewsStopped && <option value={NO_MODEL} disabled>None chosen</option>}
          <option value="">{`The model for all chats (${profiles.find(p => p.id === active_profile_id)?.label ?? 'none chosen'})`}</option>
          {profiles.map(p => <option key={p.id} value={p.id}>{`${p.label} · ${p.model}`}</option>)}
        </select>
      </label>

      {!adding ? (
        <button
          type="button"
          className="text-xs underline text-muted hover:text-text"
          data-testid="assistant-model-add-open"
          onClick={() => setAdding(true)}
        >
          Add model
        </button>
      ) : (
        <AddProfileForm
          presets={presets}
          takenIds={takenIds}
          pending={addMutation.isPending}
          onCancel={() => setAdding(false)}
          onSubmit={(id, body) => addMutation.mutate({ id, body })}
        />
      )}

      <ConfirmDialog
        open={deleteTarget != null}
        title="Delete model"
        message={deleteTarget ? `Delete the profile “${deleteTarget.label}”? ${deleteTarget.id === active_profile_id
          ? `It is the model for all chats. ${noAnswer}. `
          : ''}${deleteTarget.id === reviewer
          ? 'Memory reviews use it. No past chats are reviewed until you choose another model for them. '
          : ''}This cannot be undone.` : ''}
        confirmLabel="Delete"
        danger
        pending={deleteMutation.isPending}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  )
}
