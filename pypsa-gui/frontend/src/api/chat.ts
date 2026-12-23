/**
 * Phase 3 chatbot integration v6 — frontend chat API.
 *
 * Thin wrappers over `POST /api/chat/stream` (SSE), `POST /api/chat/{id}/confirm`,
 * and `POST /api/chat/{id}/abort`. Every consumer (ChatPanel.tsx + chatStore)
 * routes through these so we have ONE place to enforce credentials /
 * cleanup / log discipline.
 *
 * SSE quirks:
 *   * The native EventSource only supports GET — and our /stream is POST
 *     (we need to ship a JSON body with session_id + message + model). So
 *     we use `fetch(... { body, ... }).body.getReader()` instead and
 *     hand-parse the `event:`/`data:` framing. The reader cleanup pattern
 *     (reader.cancel() in onClose) is the equivalent of `es.close()`.
 *   * CLAUDE.md rule: every SSE consumer must return a cleanup function.
 *     `createChatStream` returns `() => void` so the caller can wire it
 *     into a React `useEffect` return.
 */
import type { HarnessTurn } from '../store/chatStore'
import { client } from './client'
import { rawFetchHeaders } from './csrf'
import type { UiContext } from '../utils/uiContext'
import type { AnswerReceipt } from '../utils/answerAssurance'
import type { SourceGapReference } from './assistantActivity'

/**
 * A model id. Deliberately a bare `string`, no longer a closed union.
 *
 * It used to be `'claude-sonnet-5' | 'claude-opus-5'`, kept "in sync with
 * chat_service.DEFAULT_MODEL / OPUS_MODEL". That stopped being possible once
 * a user can configure OpenAI, Moonshot, Qwen, Ollama or any
 * OpenAI-compatible endpoint: the set is open, lives in the user's profile
 * store, and a model newer than this build must still work.
 *
 * The VALIDATOR moved rather than disappeared — `services/llm_config.py`
 * resolves a profile server-side, so a request can only ever name a
 * CONFIGURED profile. Widening this type does not widen what the backend
 * accepts.
 */
export type ChatModel = string

export interface ChatStreamRequest {
  session_id?: string
  message?: string
  /**
   * LC-12: continue this conversation after a plan's job ended (one listed by
   * `listContinuations`). Sent with no message: the server writes the turn's
   * message and accepts each job once.
   */
  continuation_job_id?: string
  /** LC-23 COP-1: the user's "Continue to <stage>" on a plan card. */
  continue_task_id?: string
  /** Study harness 08: the user's verdict on a run's plan-review card. */
  envelope_decision?: HarnessTurn['envelope_decision']
  /**
   * Which configured profile to bind this session to. Preferred over
   * `model`; the server resolves it and refuses an unconfigured id — as a
   * typed `unknown_profile_id` error frame on a 200 SSE stream, not a 4xx,
   * since a non-2xx SSE body is discarded here. No turn is run and the
   * session keeps whatever profile it was already bound to.
   * OMIT IT to mean "the server's active profile" — sending one
   * unconditionally would re-assert a stale choice every turn and undo both
   * an admin's `set_active_profile` and any A8 fallback.
   */
  profile_id?: string
  /**
   * Legacy selector, kept so an older client keeps working. The server maps
   * the two built-in model strings onto their profiles and translates
   * anything unrecognised to the ACTIVE profile with a warning — it does not
   * refuse, because free-text passthrough is a documented contract.
   */
  model?: ChatModel
  // The Phase 2 stub `script` is ALSO accepted by the backend; production
  // callers omit it (the real run_turn drives via Anthropic SDK). Tests can
  // inject scripted sequences via this field.
  script?: Array<Record<string, unknown>>
  // Phase C — list of upload file_ids to forward as multimodal content
  // blocks (images + PDFs). Order is preserved by the server. Excel /
  // Word / CSV files are NOT valid here — agents go through the
  // read_excel_sheet tool instead.
  attachment_file_ids?: string[]
  // Deixis — what the user is LOOKING AT when they hit send, so "why is this
  // so high?" has a referent. Built by `utils/uiContext.ts`, which is also
  // where the identifiers-only rule is written down; the server enforces the
  // same allowlist, so attaching values here fails closed.
  ui_context?: UiContext
  // 'voice' when the turn was dictated. A field rather than something the
  // server infers, because reconstructing it later from timing or content is
  // guesswork — and speech reciprocity (a spoken turn gets a spoken answer)
  // depends on getting it right.
  input_mode?: 'voice' | 'text'
  assurance?: { version: 1; mode: 'strict' }
  // Issue 02 / C-I1 — Live companion turns only. Both must be set together so
  // the server can admit via the shared utterance coordinator. Typed and
  // hub-card sends omit both fields and keep pre-admission /stream behaviour.
  utterance_id?: string
  generation?: number
  binding_generation?: number
  /** LC-03: this client ACKs source-bound navigation in ordinary turns too. */
  ui_ack?: boolean
  checked_scope?: Record<string, unknown>
  checked_operation?: Record<string, unknown>
  source_gap_ref?: SourceGapReference
}

export interface ChatFrame {
  event: string
  data: Record<string, unknown>
  /** The SSE `id:` line, when the frame has one (GET /progress: `<epoch>:<seq>`). */
  id?: string
}

/**
 * Open an SSE-style stream to /api/chat/stream. The fetch body carries the
 * POST payload; the response body's ReadableStream is hand-parsed for SSE
 * frames. Returns a cleanup function the caller MUST invoke on unmount.
 *
 * The returned promise resolves when the stream ENDS (server sends final
 * frame OR fetch errors). The caller doesn't normally await — they wire
 * onFrame/onError callbacks and call the cleanup on unmount.
 */
async function readSseResponse(
  resp: Response,
  onFrame: (frame: ChatFrame) => void,
  onError?: (err: unknown) => void,
  label = 'chat stream',
): Promise<void> {
  if (!resp.ok) {
    // Carry the server's `error_kind` on the Error so a caller can act on
    // it. `session_not_yours` in particular is RECOVERABLE — the client is
    // holding a session id that belongs to another user (GET /history
    // hands `last_session_id` to any co-member of the project), and the
    // cure is to start a fresh session rather than to keep retrying the
    // same id forever.
    let kind: string | undefined
    let detailMsg: string | undefined
    try {
      const body = await resp.json()
      const detail = (body as { detail?: unknown })?.detail
      if (detail && typeof detail === 'object') {
        kind = (detail as { error_kind?: string }).error_kind
        detailMsg = (detail as { message?: string }).message
      }
    } catch {
      // Not JSON, or an empty body — fall back to the status line.
    }
    const err = new Error(detailMsg ?? `${label} HTTP ${resp.status}`)
    ;(err as Error & { kind?: string }).kind = kind
    ;(err as Error & { status?: number }).status = resp.status
    onError?.(err)
    return
  }
  const reader = resp.body?.getReader()
  if (!reader) {
    onError?.(new Error(`${label}: no response body`))
    return
  }
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) return
    buffer += decoder.decode(value, { stream: true })
    // SSE frames are separated by blank lines (\n\n).
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      const block = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      let event = ''
      let dataRaw = ''
      let id: string | undefined
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) dataRaw += line.slice(5).trim()
        else if (line.startsWith('id:')) id = line.slice(3).trim()
      }
      if (!event) continue
      let data: Record<string, unknown> = {}
      try { data = dataRaw ? JSON.parse(dataRaw) : {} } catch {
        data = { raw: dataRaw }
      }
      onFrame(id ? { event, data, id } : { event, data })
    }
  }
}

export function createChatStream(
  req: ChatStreamRequest,
  onFrame: (frame: ChatFrame) => void,
  onError?: (err: unknown) => void,
): () => void {
  const controller = new AbortController()

  ;(async () => {
    try {
      const resp = await fetch('/api/chat/stream', {
        method: 'POST',
        // Raw fetch bypasses the axios CSRF interceptor, so the header is
        // added here — without it every chat turn 403s once a session exists.
        headers: { 'Content-Type': 'application/json', ...rawFetchHeaders('POST') },
        body: JSON.stringify(req),
        signal: controller.signal,
      })
      await readSseResponse(resp, onFrame, onError, 'chat stream')
    } catch (err) {
      if ((err as { name?: string }).name === 'AbortError') return  // expected on cleanup
      onError?.(err)
    }
  })()

  return () => {
    try { controller.abort() } catch { /* idempotent */ }
  }
}

/**
 * Issue 11 — observe detached solver progress after a foreground handoff.
 * GET /api/chat/{sessionId}/progress emits existing `tool_progress` frames.
 */
export function createChatProgressStream(
  sessionId: string,
  onFrame: (frame: ChatFrame) => void,
  onError?: (err: unknown) => void,
  options?: { afterCursor?: number },
): () => void {
  const controller = new AbortController()

  ;(async () => {
    try {
      const qs =
        typeof options?.afterCursor === 'number' && options.afterCursor >= 0
          ? `?cursor=${encodeURIComponent(String(options.afterCursor))}`
          : ''
      const resp = await fetch(
        `/api/chat/${encodeURIComponent(sessionId)}/progress${qs}`,
        {
          method: 'GET',
          headers: { ...rawFetchHeaders('GET') },
          signal: controller.signal,
        },
      )
      await readSseResponse(resp, onFrame, onError, 'chat progress')
    } catch (err) {
      if ((err as { name?: string }).name === 'AbortError') return
      onError?.(err)
    }
  })()

  return () => {
    try { controller.abort() } catch { /* idempotent */ }
  }
}

/** Waits before each reconnect of a resumable progress stream; its length is the try budget. */
export const PROGRESS_BACKOFF_MS: readonly number[] = [1000, 2000, 4000, 8000, 15000, 15000]

/**
 * How a resumable progress stream ended by itself. `monitor_ended`: the server
 * ended it (`progress_end`: the monitor is gone), or a `job_snapshot` said the
 * monitor is inactive.
 * `gave_up`: the stream could not be kept (the tries ran out, the server refused
 * the request or ended on an error, or a second foreign-epoch refusal). Never sent after `close()`.
 */
export type ProgressStreamEnd = 'monitor_ended' | 'gave_up'

function splitProgressId(id: string): [string, number] | null {
  const at = id.lastIndexOf(':')
  const seq = id.slice(at + 1)
  if (at <= 0 || !/^[0-9]+$/.test(seq)) return null
  return [id.slice(0, at), Number(seq)]
}

/**
 * Live-voice 11c — the detached progress stream, kept across drops.
 *
 * Every frame of GET /api/chat/{id}/progress carries `id: <epoch>:<seq>`. A
 * dropped stream reconnects with `Last-Event-ID`, waiting `PROGRESS_BACKOFF_MS`
 * between tries (the count starts again once a new frame arrives), so the server
 * replays only what follows or answers with a `job_snapshot`. Frames at or
 * below the highest seq seen for their epoch are dropped, so a replayed
 * overlap is never shown twice; a `job_snapshot` sets that mark to its own seq.
 * Live-voice 11e: a `job_terminal` whose job view carries a lower cursor than
 * one already shown for that job in the same epoch is older news and is dropped
 * (the server never serves one; this is the second guard). Its seq still moves
 * the mark, so a reconnect does not ask for it again.
 *
 * Live-voice 20: the server ends every close it makes itself with a
 * `progress_end` frame (no id, not passed to `onFrame`). A close without it is
 * a cut (a proxy's idle close, the network) and is resumed like a drop, within
 * the same try budget; `: keepalive` comments are ignored and restart nothing.
 * A `shutdown` end is resumed like a cut too: the user can cancel the quit, and
 * the monitor then keeps running; if the app does quit, the tries run out.
 * Only a frame above the highest seq ever reached in its epoch restarts the try
 * count, so a replay below it (after a snapshot lowered the mark) cannot.
 *
 * It stops, without reconnecting, on `progress_end` (`gave_up` when its reason
 * is `error`; `shutdown` excepted, above), on a `job_snapshot` with `monitor_active: false`, and on a
 * 4xx. A 409 `progress_cursor_foreign` (the server key changed) gets one
 * reconnect without an id. The returned function closes the stream: it aborts
 * the fetch and clears any pending wait, and `onEnd` is not called.
 */
export function createResumableProgressStream(
  sessionId: string,
  onFrame: (frame: ChatFrame) => void,
  onEnd?: (end: ProgressStreamEnd) => void,
): () => void {
  let closed = false
  let controller: AbortController | null = null
  let timer: ReturnType<typeof setTimeout> | null = null
  let lastId: string | null = null
  let tries = 0
  let foreignRetried = false
  const hwm = new Map<string, number>()
  // The highest seq ever reached per epoch: `hwm` can go down (a snapshot sets
  // it), this cannot, so only real progress restarts the try count.
  const peak = new Map<string, number>()
  const jobTop = new Map<string, number>() // `${epoch} ${job id}` -> highest cursor shown

  const shut = () => {
    closed = true
    if (timer !== null) clearTimeout(timer)
    timer = null
    try { controller?.abort() } catch { /* idempotent */ }
  }
  const finish = (end: ProgressStreamEnd) => {
    if (closed) return
    shut()
    onEnd?.(end)
  }

  /** Whether a frame's job views are older than ones shown; records the rest. */
  const staleJob = (frame: ChatFrame, epoch: string | null): boolean => {
    if (epoch === null) return false
    const data = frame.data as { job?: unknown; jobs?: unknown }
    const views = frame.event === 'job_terminal' ? [data.job]
      : frame.event === 'job_snapshot' && Array.isArray(data.jobs) ? data.jobs : []
    const seen: Array<[string, number]> = []
    for (const view of views) {
      const v = view as { id?: unknown; cursor?: unknown } | null
      if (!v || typeof v.id !== 'string' || typeof v.cursor !== 'number') continue
      const key = `${epoch} ${v.id}`
      const top = jobTop.get(key)
      if (frame.event === 'job_terminal' && top !== undefined && v.cursor < top) return true
      seen.push([key, Math.max(v.cursor, top ?? v.cursor)])
    }
    for (const [key, cursor] of seen) jobTop.set(key, cursor)
    return false
  }

  let serverEnd: ProgressStreamEnd | null = null

  const accept = (frame: ChatFrame) => {
    if (frame.event === 'progress_end') {
      // A shutdown can be cancelled: resume it like a cut (live-voice 20).
      if (frame.data.reason !== 'shutdown') {
        serverEnd = frame.data.reason === 'error' ? 'gave_up' : 'monitor_ended'
      }
      return
    }
    const parsed = frame.id ? splitProgressId(frame.id) : null
    let stale = false
    let news = true
    if (parsed) {
      const [epoch, seq] = parsed
      const top = hwm.get(epoch)
      if (frame.event !== 'job_snapshot' && top !== undefined && seq <= top) return
      const best = peak.get(epoch)
      news = best === undefined || seq > best
      if (news) peak.set(epoch, seq)
      hwm.set(epoch, seq)
      lastId = frame.id as string
      stale = staleJob(frame, epoch)
    }
    if (stale) return
    // Only a frame that moves the mark proves progress: a replayed duplicate,
    // or a snapshot at or below the mark (live-voice 20), does not restart the
    // try count, or duplicates-then-cut would reconnect forever.
    if (news) tries = 0
    onFrame(frame)
    if (frame.event === 'job_snapshot' && frame.data.monitor_active === false) {
      finish('monitor_ended')
    }
  }

  const connect = async () => {
    timer = null
    if (closed) return
    controller = new AbortController()
    const headers: Record<string, string> = { ...rawFetchHeaders('GET') }
    if (lastId) headers['Last-Event-ID'] = lastId
    let failure: (Error & { status?: number; kind?: string }) | null = null
    try {
      const resp = await fetch(`/api/chat/${encodeURIComponent(sessionId)}/progress`, {
        method: 'GET', headers, signal: controller.signal,
      })
      await readSseResponse(resp, (frame) => { if (!closed) accept(frame) }, (err) => {
        failure = err as Error & { status?: number; kind?: string }
      }, 'chat progress')
    } catch (err) {
      failure = err as Error & { status?: number; kind?: string }
    }
    if (closed) return
    if (serverEnd !== null) {
      finish(serverEnd)
      return
    }
    // A clean close without `progress_end` is a cut: resume it like a drop.
    const { status, kind } = (failure ?? {}) as Error & { status?: number; kind?: string }
    if (status === 409 && kind === 'progress_cursor_foreign' && !foreignRetried) {
      // The server no longer knows this epoch: start again without an id, and
      // drop the refused epoch's mark with it.
      foreignRetried = true
      const refused = lastId ? splitProgressId(lastId) : null
      if (refused) { hwm.delete(refused[0]); peak.delete(refused[0]) }
      lastId = null
      timer = setTimeout(() => { void connect() }, 0)
      return
    }
    if ((typeof status === 'number' && status >= 400 && status < 500)
        || tries >= PROGRESS_BACKOFF_MS.length) {
      finish('gave_up')
      return
    }
    timer = setTimeout(() => { void connect() }, PROGRESS_BACKOFF_MS[tries])
    tries += 1
  }

  void connect()
  return () => { if (!closed) shut() }
}

/** Live-voice 11b — Stop monitoring: this session stops watching its jobs; they keep running. */
export async function postChatProgressStop(sessionId: string): Promise<{ ok: boolean; stopped?: boolean }> {
  const r = await client.post(`/chat/${encodeURIComponent(sessionId)}/progress/stop`)
  return r.data
}

export interface ConfirmRequest {
  token: string
  decision: 'approve' | 'deny'
  /** LC-47: the ticked rows of a change-set card, in card order. Omitted: every row. */
  ticked?: string[]
}

/** LC-47 K5: the server refused the decision (400 `invalid_decision`) and kept the card's token alive. */
export class InvalidDecisionError extends Error {}

export async function postChatConfirm(
  sessionId: string,
  req: ConfirmRequest,
): Promise<{ ok: boolean; tool_name?: string; decision?: string }> {
  try {
    const r = await client.post(`/chat/${sessionId}/confirm`, req)
    return r.data
  } catch (e) {
    const response = (e as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
    const detail = response?.data?.detail as { error_kind?: unknown; message?: unknown } | null | undefined
    if (response?.status === 400 && detail && typeof detail === 'object' && detail.error_kind === 'invalid_decision') {
      throw new InvalidDecisionError(typeof detail.message === 'string' ? detail.message : 'invalid decision')
    }
    throw e
  }
}

/** A confirmation card an external MCP agent's call waits on (chat harness
 * issue 11). Answered with `postChatConfirm(session_id, …)`. */
export interface ExternalCard {
  session_id: string
  client: string
  tool_name: string
  args: Record<string, unknown>
  safety_tier: string
  confirmation_token: string
  ttl_seconds: number
}

export async function getExternalPending(): Promise<ExternalCard[]> {
  const r = await client.get('/chat/external/pending')
  return (r.data?.pending ?? []) as ExternalCard[]
}

export async function postChatAbort(sessionId: string): Promise<{ ok: boolean }> {
  const r = await client.post(`/chat/${sessionId}/abort`)
  return r.data
}

/**
 * Drop the last `turns` turns from the session's API history.
 *
 * What makes retry / edit-and-resend real rather than cosmetic: the array
 * replayed to the model lives on the server, so clearing the browser alone
 * leaves the answer being retried in context — and the model reads its own
 * last answer and repeats it.
 *
 * `dropped: 0` with `ok: true` is a legitimate outcome (unknown session, or a
 * turn in flight, which the server refuses to rewind under).
 */
export async function postChatRewind(
  sessionId: string, turns = 1,
): Promise<{ ok: boolean; dropped: number }> {
  const r = await client.post(`/chat/${sessionId}/rewind`, { turns })
  return r.data
}

export interface ChatHealth {
  ok: boolean
  /**
   * Literally "the ANTHROPIC_API_KEY slot is set" — unchanged semantics, not
   * "the active profile has a key". Kept as an alias so existing consumers
   * (and the backend's own smoke scripts) keep working; use `chat_ready` for
   * the question "can the assistant answer right now".
   */
  anthropic_api_key_present: boolean
  default_model: ChatModel
  confirmation_ttl_seconds: number
  /**
   * The active profile, minimally. This endpoint is UNAUTHENTICATED-adjacent
   * (it sits behind the global auth middleware but is the panel's cheap
   * probe), so it exposes nothing enumerable: no profiles list, no base_url,
   * no key hints. Use `GET /chat/profiles` for the list.
   */
  active_profile?: { id: string; label: string; wire: 'anthropic' | 'openai' } | null
  /** Active profile resolves AND its auth requirement is satisfied. */
  chat_ready?: boolean
}

export async function getChatHealth(): Promise<ChatHealth> {
  const r = await client.get('/chat/health')
  return r.data
}

// ── The start menu (chat harness issue 03) ──────────────────────────────────
//
// `GET /chat/workflows?context=…` is the harness's workflow registry filtered
// for where the user is: `unbound` (no project), `expert` or `guided`. The
// panel renders it as the greeting chips. It is one source of truth for every
// LLM provider, so switching the profile never changes what the chips offer,
// and it needs no API key.
export type WorkflowContext = 'unbound' | 'expert' | 'guided'

export interface WorkflowMenuEntry {
  id: string
  /** The chip label. */
  title: string
  /** One sentence; the chip tooltip. */
  intent: string
  /** The message the chip sends (owner decision Q10: sent, not prefilled). */
  opening_request: string
  steps: { id: string; title: string }[]
}

export interface WorkflowMenu {
  context: WorkflowContext
  workflows: WorkflowMenuEntry[]
}

/** `project` is the open project: the backend reads its template, so a
 *  template-bound workflow (the data-centre study chain) is offered only there. */
export async function getWorkflowMenu(
  context: WorkflowContext,
  project?: string | null,
): Promise<WorkflowMenu> {
  const params = project ? { context, project } : { context }
  const r = await client.get('/chat/workflows', { params })
  return r.data
}

// ── `ask_user` → the Choice card (chat harness issue 04) ────────────────────
//
// The `choice_request` frame carries the structured question the assistant
// asked through `ask_user`. The panel renders it as a card; the pick is sent
// as the NEXT user message (owner decision Q4: the turn does not block).
export interface ChoiceOption {
  label: string
  description?: string
  recommended?: boolean
}

export type ChoiceIntent = 'choice' | 'plan_review'

export interface ChoiceRequestFrame {
  tool_use_id?: string
  title: string
  question: string
  options: ChoiceOption[]
  allow_free_text: boolean
  // Issue 15: several picks go out together, joined by "; ".
  multi_select?: boolean
  // Issue 15: Markdown shown under the question (a plan, a comparison).
  detail?: string | null
  // Issue 15: presentation only; `plan_review` shows `detail` as the plan.
  intent?: ChoiceIntent
}

// ── The session's workflow step (chat harness issue 06) ─────────────────────
//
// `workflow_state` arrives after start_workflow / advance_workflow /
// end_workflow, and `GET /chat/history` carries the same shape, so a reload
// shows the strip again while the server session is resident.
export interface WorkflowState {
  id: string
  title: string
  step: string
  step_title: string
  step_index: number
  step_count: number
}

// ── The session's goal with a round budget (chat harness issue 17) ──────────
//
// `goal_state` arrives after set_goal / pause_goal / complete_goal, before
// each unattended round and when the server pauses or blocks the goal;
// `GET /chat/history` carries the same shape. Only a person resumes a paused
// or blocked goal (`postChatGoal`).
export type GoalPhase = 'active' | 'paused' | 'blocked' | 'complete'
export interface GoalState {
  objective: string
  max_rounds: number
  rounds_used: number
  phase: GoalPhase
  reason: string | null
}

export async function postChatGoal(
  sessionId: string,
  action: 'pause' | 'resume' | 'stop',
): Promise<{ ok: boolean; goal?: GoalState | null; reason?: string }> {
  const r = await client.post(`/chat/${sessionId}/goal`, { action })
  return r.data
}

// ── U-1 — supplying the Anthropic API key from inside the app ──────────────
//
// The packaged app ships no `backend/.env` (it would carry a real key and the
// session-signing SECRET_KEY), so these routes are the only supported way it
// can be given one. They live under `/chat`, not `/admin`, because the whole
// admin router 404s in local mode — which is the desktop app.
export interface ApiKeySettings {
  configured: boolean
  /** 'settings' when it came from this UI, 'environment' when the shell set it. */
  source: 'settings' | 'environment' | null
  /** Last four characters, e.g. `…wxyz`. Never the key. */
  hint: string | null
  /** A shell-set value is masking the stored one, so saving looks like a no-op. */
  overridden_by_environment: boolean
  storage_path: string
}

export async function getApiKeySettings(): Promise<ApiKeySettings> {
  // `skipErrorToast` because a 403 here is an expected STATE, not a failure:
  // the route is super-admin only, and an ordinary member reaching a chat panel
  // with no key configured would otherwise get a red toast telling them off for
  // something the UI asked on their behalf.
  const r = await client.get('/chat/settings/api-key', { skipErrorToast: true })
  return r.data
}

export async function putApiKeySettings(value: string): Promise<ApiKeySettings> {
  const r = await client.put('/chat/settings/api-key', { value })
  return r.data
}

export async function deleteApiKeySettings(): Promise<ApiKeySettings> {
  const r = await client.delete('/chat/settings/api-key')
  return r.data
}

export interface ChatTurn {
  /** Retry policy only; this flag never establishes checked evidence/approval. */
  requires_checked?: boolean
  ts: number
  session_id: string
  /** Resolved model id. Kept alongside `profile_id`, never replaced by it —
   *  four consumers (import validation, history rehydration, an e2e pin, and
   *  this type) key on it, and old records on disk carry only this. */
  model: ChatModel
  /** Which profile produced the turn. Absent on records written before
   *  profiles existed; the reader falls back to resolving `model`. */
  profile_id?: string
  answer_id?: string
  receipt?: AnswerReceipt
  user: string
  assistant: Array<Record<string, unknown>>
  usage: {
    input_tokens: number
    output_tokens: number
    cache_read_tokens: number
    cache_create_tokens: number
  }
  // Phase C — file_ids of uploads attached to this user message. Omitted
  // when the turn carried no attachments.
  attachment_file_ids?: string[]
  // A turn that produced output and ended without completing (abort, a cap,
  // a stream error, a disconnect). Display only: `assistant` is what the user
  // saw, and the backend never replays this turn to the model.
  interrupted?: boolean
  interrupted_reason?: string
}

// A turn that started and never finished, recovered from the server's
// session event log (a `turn/start` with no `turn/end`; it replaced the
// pending-turn WAL). Carries the user's message only — there is no assistant
// half, which is precisely what makes it worth reporting.
export interface InterruptedTurn {
  ts: number
  session_id: string
  model: ChatModel
  user: string
  // NO `profile_id` here, deliberately, and not an oversight: the server
  // reports only ts/session_id/model/user from the turn's `turn/start`
  // (`eventlog.interrupted_turn`). It exists to say "your message was interrupted" and let the
  // user resend — it is never promoted into the transcript, so it needs no
  // provenance. `ChatTurn` (a real, answered turn) does carry `profile_id`.
}

export interface ChatHistory {
  turns: ChatTurn[]
  last_session_id: string | null
  /** The bound session's workflow step (chat harness issue 06), or null. */
  workflow?: WorkflowState | null
  /** The bound session's goal (chat harness issue 17), or null. */
  goal?: GoalState | null
  bound_project: string | null
  // How many on-disk records were unreadable. Non-zero means `turns` is
  // INCOMPLETE — say so rather than rendering a quietly shorter conversation.
  history_gap: number
  // Reported once, then cleared server-side; null on a clean reload.
  pending_turn: InterruptedTurn | null
  // P28 A3 — the profile the resumed session is bound to (its next turn runs
  // on it when the request names none); null with no turns or when that
  // profile is no longer configured. Optional: older backends omit it.
  bound_profile_id?: string | null
  /** The chat's profile when it can't be used: `/stream` refuses it until
   *  the user picks another. `bound_profile_id` is then null. */
  unusable_profile_id?: string | null
}

export async function getChatHistory(limit = 200): Promise<ChatHistory> {
  const r = await client.get('/chat/history', { params: { limit } })
  return r.data
}

/** LC-12: a plan's job that ended and has not continued its conversation. */
export interface PlanContinuation {
  job_id: string
  /** The job's native outcome: completed | failed | aborted | unknown. */
  status: string
  task_id: string
  /** The model-visible message; never shown raw in the transcript. */
  message: string
}

export async function listContinuations(sessionId: string): Promise<PlanContinuation[]> {
  const r = await client.get(`/chat/${encodeURIComponent(sessionId)}/continuations`)
  return Array.isArray(r.data?.items) ? r.data.items : []
}

/** "Stop waiting": no continuation for this job. The job itself runs on. */
export async function dismissContinuation(sessionId: string, jobId: string): Promise<boolean> {
  const r = await client.post(
    `/chat/${encodeURIComponent(sessionId)}/continuations/${encodeURIComponent(jobId)}/dismiss`)
  return r.data?.ok === true
}
