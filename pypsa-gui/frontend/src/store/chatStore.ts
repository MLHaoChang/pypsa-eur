/**
 * Phase 3 chatbot integration v6 — chatStore.
 *
 * Per-project conversation UI state (M6 location: src/store/, NOT src/stores/
 * which doesn't exist). Tracks the active session id, the visible message
 * list, the live pending-confirmation card (only one at a time), the per-
 * session usage accumulator (M10 — raw token counts only; there is no cost
 * figure, derived or otherwise), and an abort_event proxy.
 *
 * Project-switch reset: `resetForProjectSwitch()` clears every UI-side
 * field; the backend ProjectContext carries `chat_state` per project so
 * the on-disk chat.jsonl history is preserved separately.
 */
import toast from 'react-hot-toast'
import { create } from 'zustand'
import { useUIStore } from './uiStore'
import type { AnswerReceipt } from '../utils/answerAssurance'
import type { PreparedGapFollowup } from '../api/assistantActivity'

export interface SourceGapDraft extends PreparedGapFollowup { projectName: string; chatSequence: number }

export type ChatRole = 'user' | 'assistant' | 'tool' | 'system'

export interface ChatMessage {
  id: string
  role: ChatRole
  // Plain text for user / assistant; for tool messages the formatted
  // single-line summary of the call.
  content: string
  // For tool-related messages — references back to the tool_use that
  // produced this row so confirmation cards / progress can attach.
  tool_use_id?: string
  tool_name?: string
  // Bounded structured result metadata for task state and authenticated files.
  tool_result?: unknown
  /** LC-47: a change set's one receipt, with each row's label and a failed row's reason
   *  (components/ChangeSetCard.tsx). Not persisted: a reloaded transcript keeps `content`. */
  change_set_receipt?: { receipt: unknown; labels: Record<string, string>; reasons: Record<string, string>
    /** Set on the line the browser wrote itself for the card with this confirmation token. */
    token?: string }
  // Phase D — file_ids that were attached to this user turn (for replay).
  // Read-only chip strip renders below the message bubble.
  attachment_file_ids?: string[]
  // P25 gate B2 — what the transcript shows for a card-sent request; the
  // sent text (`content`) stays the history and sits in a collapsed Details.
  // Not persisted: a reloaded transcript falls back to `content`.
  display?: string
  // Task 13 — accumulated `thinking` SSE deltas for this assistant turn.
  // Rendered as a collapsible block above the answer; absent (not empty
  // string) on every turn the model didn't emit extended thinking for, so
  // the UI can gate the `<details>` on presence rather than length.
  thinking?: string
  answer_id?: string
  /** Live approval identity and the project at publication, not current UI guesses. */
  answer_turn_id?: string
  origin_project?: string | null
  receipt?: AnswerReceipt
  /** Retrying a checked question must not silently become ordinary chat. */
  requiresChecked?: boolean
  /** The server refused it before a turn began, so it has nothing to rewind. */
  neverSent?: boolean
  /** What `session_init.assurance` said about this turn's checking: shown as a small mark. */
  turnCheck?: 'checking' | 'unchecked'
  // Replayed from an interrupted turn record: why it ended. Shown under the
  // bubble; the assistant does not see this turn on later ones.
  interrupted?: string
  ts: number
}

/** The live Choice card (`ask_user`, chat harness issue 04). One at a
 *  time, like the confirmation card; cleared when the next turn starts or
 *  when the user picks. */
/** The session's goal with a round budget (chat harness issue 17), shown as
 *  the goal strip. The same shape as `GoalState` in `api/chat.ts` (the store
 *  imports nothing from there). */
export interface GoalState {
  objective: string
  max_rounds: number
  rounds_used: number
  phase: 'active' | 'paused' | 'blocked' | 'complete'
  reason: string | null
}

/** The session's workflow step (chat harness issue 06), shown as a strip
 *  above the composer and sent back as `ui_context.workflow`. */
export interface WorkflowState {
  id: string
  title: string
  step: string
  step_title: string
  step_index: number
  step_count: number
}

export interface PendingChoiceCard {
  requiresChecked?: boolean
  tool_use_id?: string
  title: string
  question: string
  options: { label: string; description?: string; recommended?: boolean }[]
  allow_free_text: boolean
  /** Issue 15: several options may be picked; they go out as one message. */
  multi_select?: boolean
  /** Issue 15: Markdown under the question, or null. */
  detail?: string | null
  /** Issue 15: `plan_review` shows `detail` as a plan to approve. */
  intent?: 'choice' | 'plan_review'
}

export interface PendingConfirmationCard {
  tool_use_id: string
  tool_name: string
  args: Record<string, unknown>
  safety_tier: string
  confirmation_token: string
  ttl_seconds: number
  expires_at_epoch_ms: number
  /** LC-04: the old → new rows of a chat edit (harness/edit_card.py). */
  edit_card?: unknown
  /** LC-17: a sensitivity sweep's cases and base → case rows (components/SweepCard.tsx). */
  sweep_card?: unknown
  /** Issue 04 S5: the earlier job call this card repeats (components/ConfirmationCard.tsx). */
  repeat_card?: unknown
  /** Excel input workbook 06: what an import creates (components/workbook/WorkbookChatCard.tsx). */
  workbook_card?: unknown
  /** Live-voice 24: one investment-case sensitivity step, in the server's words (services/ic_sensitivity.py). */
  step_card?: unknown
  /** SCU 05 L4: the live lookup's card (`live_fetch_tool.card`). */
  fetch_card?: unknown
  /** LC-47: the rows of a change-set card, each with a tick box (components/ChangeSetCard.tsx). */
  change_set?: unknown
  /** `save_project` only: the project the server has open, null when none (harness/confirm.py). */
  open_project?: string | null
  /** `save_project` only: the kinds of stored results the save removes (harness/confirm.py). */
  results_dropped?: string[]
  /** Issue 19: set when the tool comes from an admin's MCP server (harness/confirm.py). */
  external?: { server: string }
  /** Study harness 08: a run's card, answered on the run's own session (`run:<task_id>`). */
  session_id?: string
}

export interface ChatUsageAcc {
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_create_tokens: number
  /**
   * W-3 (ADR-0001) — whether the provider ever REPORTED usage this session.
   *
   * `stream_options.include_usage` is a request, not a guarantee: an
   * OpenAI-compatible endpoint may simply omit the usage chunk. Without this
   * flag the zero-initialised totals render as "0 in / 0 out · 0 cached",
   * which is indistinguishable from a session that genuinely used nothing —
   * an unresolvable value rendered as a real one. `false` must render as
   * unavailable, never as zeros.
   */
  reported: boolean
}

export interface ChatErrorState {
  // The agent emitted an error frame — display in the panel header.
  error_kind: string
  message: string
  /** Replaces the kind's own title when it does not fit what was refused. */
  title?: string
}

// The EUR cost estimate lived here and was deleted deliberately: it derived
// from a hardcoded price table and a hardcoded USD_PER_EUR, both of which go
// stale silently and cannot be caught by a test. The meter now shows token
// counts, which are exact. Do not reintroduce a price table without a live
// rate source.

/** A request a panel (the hub-design cards) sends to the assistant
 *  (guided-mode spec §6.1). ChatPanel dispatches it through the typed-message
 *  path; nothing here talks to the backend. */
export interface QueuedRequest {
  requiresChecked?: boolean
  id: string
  text: string
  source?: string
  queuedAt: number
  /** What the transcript shows instead of the sent text (P25 gate B2);
   *  the sent text stays in a collapsed "Details". */
  label?: string
  /** Requests from one card click (Improve: one per action). A denial of
   *  one drops the rest of its group (P25 gate). */
  group?: string
  /** A plan card's verdict the server writes the message for (COP-1
   *  Continue, study harness 08's envelope decision); `text` is never sent. */
  harness?: HarnessTurn
}

/** The `/stream` fields of a turn the harness writes the message for. */
export interface HarnessTurn {
  continue_task_id?: string
  envelope_decision?: {
    task_id: string; verdict: 'unattended' | 'stepwise' | 'revoke'
    envelope?: Record<string, unknown>; notify_email?: boolean
    /** Issue 21: the digest of the intake rows the card showed (a plan with a setup entry). */
    intake_digest?: string
    goal?: { value: number | null; unit: 'h/yr'; source: string }
  }
}

/** Identical text within this window is a double click, not a new request. */
export const REQUEST_DEDUPE_MS = 2000

interface ChatState {
  // Identity
  sessionId: string | null
  // Task 13 — which configured profile the NEXT stream request should bind
  // to. `null` means "the server's active profile" and is the default: the
  // dropdown always shows a real profile (falling back to
  // `active_profile_id` from the profiles fetch for display), but the STORE
  // stays null until the user actually picks one, so a request never
  // re-asserts a stale choice over an admin's `set_active_profile` or an A8
  // fallback. See `ChatStreamRequest.profile_id` in `api/chat.ts`.
  profileId: string | null
  // P28 A3 (deferred spec 2026-09-28 §3.1) — the profile the RESUMED session
  // is bound to, from `GET /chat/history.bound_profile_id` on hydrate (and a
  // turn's `session_init.profile_id`). A turn that names no profile runs on
  // it (`/stream` keeps a bound session's binding), so the Send gate and the
  // greeting's key offer read `profileId ?? boundProfileId ?? active`. Never
  // sent: it is a fact about the session, not a choice. Cleared with the
  // session (project switch, New chat).
  boundProfileId: string | null
  // Task 13 — one-shot flag set by `startNewChat`. The chat.jsonl hydration
  // effect in ChatPanel consumes (reads + clears) it via
  // `consumeSuppressHydrationOnce` before deciding whether to replay
  // history — without this, clearing `sessionId` and `messages` for a fresh
  // chat is immediately undone by the effect re-hydrating the OLD
  // `last_session_id` the next time it runs.
  suppressHydrationOnce: boolean
  // Fix round 1 (Task 13 review) — monotonic counter bumped by every
  // `startNewChat()` call, UNCONDITIONALLY. The hydration effect used to key
  // its rerun on `sessionId`, but `startNewChat` can fire while `sessionId`
  // is ALREADY `null` (a fresh project with no chat.jsonl yet, or a
  // cross-wire pick before the user's first message) — a null→null
  // "change" that React's dependency comparison never sees, so the effect
  // never reran to consume `suppressHydrationOnce`. The flag then survived
  // to the NEXT real hydration trigger (a genuine project switch) and
  // silently swallowed that project's real history. A counter that always
  // changes on every call — regardless of what else did or didn't change —
  // is what a one-shot flag actually needs to be one-shot-safe.
  newChatSeq: number
  // Conversation
  messages: ChatMessage[]
  // The single pending confirmation card. The runtime allows ONE pending
  // card at a time (M7 — parallel destructives are rejected at the agent
  // layer, so the UI never has to handle two).
  pending: PendingConfirmationCard | null
  /** The live Choice card, or null. */
  choice: PendingChoiceCard | null
  /** The active workflow step, or null. */
  workflow: WorkflowState | null
  /** The session's goal with a round budget (chat harness issue 17), or null. */
  goal: GoalState | null
  // Live tool-progress (the latest tool_progress payload per tool_use_id).
  toolProgress: Record<string, { kind: string; line: string }[]>
  // Usage (token count) meter
  usage: ChatUsageAcc
  // Stream state
  streaming: boolean
  error: ChatErrorState | null
  // Issue 02 / 09 — Live utterance admission generation. Starts at 1; bumped
  // when a durable rebind advances the parent thread so stale Live streams
  // cannot admit. Typed/card sends do not read this field.
  utteranceGeneration: number
  setUtteranceGeneration: (n: number) => void
  /** Parent durable thread id when one is bound for Live/rebind (issue 09). */
  durableThreadId: string | null
  setDurableThreadId: (id: string | null) => void
  // The cleanup function returned by createChatStream. Set when a stream
  // is open; cleared (and called) on abort/close/project switch.
  streamCleanup: (() => void) | null
  // Phase A — chatbot uploads. Per-project upload registry, kept in sync
  // with the backend's `/api/projects/{name}/uploads` list. The slice is
  // populated by ChatPanel.tsx's hydration effect on project mount + by
  // the `uploadFile` mutation success handler. Cleared on project switch
  // (reset_for_project_switch wipes the slice).
  uploads: UploadMetaUI[]
  // Phase D — file_ids whose "attach to next message" checkbox is ON.
  // Default-ON for every newly-added upload (uploads slice's addUpload
  // also marks the file as attached). User unchecks a chip to skip it
  // on the next send. Persists across turns; cleared on project switch.
  attachedFileIds: string[]
  // Phase D — counter of agent-exported files the user has NOT yet
  // acknowledged (clicked / previewed / downloaded). Renders as a
  // header badge "Exports: N"; decrements on chip interaction.
  unseenExportCount: number
  // Phase D polish #2 — multi-file upload progress batches. Keyed by
  // `batchId` so concurrent batches don't collide. Single-file uploads
  // use the simple `toast.success` / `toast.error` path; only multi-file
  // batches surface a sticky per-row toast.
  uploadBatches: Record<string, UploadBatch>

  // Actions
  /** Text another panel asks to place in the composer (P22) — shown, never
   * auto-sent: the user stays the one who sends. Consumed by ChatPanel. */
  composerSeed: string | null
  sourceGapDraft: SourceGapDraft | null
  setSourceGapDraft: (draft: SourceGapDraft | null) => void
  seedComposer: (text: string | null) => void
  /** Guided-mode spec §6.1 — FIFO of requests a card SENDS ("Let the
   * assistant do this": the user's own click). ChatPanel's effect takes one
   * at a time, only while no turn streams and no confirmation card is
   * pending, and sends it exactly as a typed message without attachments.
   * Write tools still confirm. Not persisted; cleared on project switch. */
  requestQueue: QueuedRequest[]
  /** Dedupe memory (queue only): set on every accepted send and every take. */
  lastRequest: { text: string; at: number } | null
  /** Queue `text` and open the dock (unless `openDock: false`). Returns the
   * id, or null when the text is blank or repeats the last request within
   * REQUEST_DEDUPE_MS. Live busy corrections pass `openDock: false` so the
   * console stays closed. */
  sendRequest: (text: string,
    opts?: { source?: string; label?: string; group?: string; openDock?: boolean; requiresChecked?: boolean; harness?: HarnessTurn }) => string | null
  /** ChatPanel only: remove and return the oldest queued request; it
   *  becomes `activeRequest`. */
  takeNextRequest: () => QueuedRequest | null
  /** The queued request whose turn is (or was last) running; null after a
   *  typed send. */
  activeRequest: QueuedRequest | null
  setActiveRequest: (r: QueuedRequest | null) => void
  /** Drop every queued request of `group` (a denial ends that card's run). */
  dropRequestGroup: (group: string) => void
  setSessionId: (id: string | null) => void
  setProfileId: (id: string | null) => void
  appendMessage: (msg: Omit<ChatMessage, 'id' | 'ts'>) => void
  /**
   * Append a streaming token delta. If the last message in the list is an
   * assistant bubble, the delta is concatenated into its content; otherwise
   * a fresh assistant message is created. Keeps `token` SSE frames from
   * producing one-row-per-token spam in the message list.
   */
  appendTokenDelta: (delta: string, originProject?: string | null) => void
  /**
   * Same accumulation shape as `appendTokenDelta`, but writes the trailing
   * assistant bubble's `thinking` field instead of `content` — `thinking`
   * SSE frames stream separately from `token` frames and render in their own
   * collapsible block.
   */
  appendThinkingDelta: (delta: string) => void
  /**
   * Replace the entire message list (used by the mount-time chat.jsonl
   * replay so a reload doesn't lose the conversation).
   */
  setMessages: (msgs: ChatMessage[]) => void
  setPending: (c: PendingConfirmationCard | null) => void
  setChoice: (c: PendingChoiceCard | null) => void
  setWorkflow: (w: WorkflowState | null) => void
  setGoal: (g: GoalState | null) => void
  appendToolProgress: (toolUseId: string, frame: { kind: string; line: string }) => void
  accrueUsage: (delta: Partial<ChatUsageAcc>) => void
  setStreaming: (v: boolean) => void
  setError: (e: ChatErrorState | null) => void
  setStreamCleanup: (fn: (() => void) | null) => void
  /**
   * End the current turn: close the SSE and clear the streaming flag.
   *
   * The connection belongs to the TURN, not to whichever component happened
   * to open it. ChatPanel used to be the only thing that closed it, from its
   * unmount handler — and back when ChatPanel was the `'chat'` SlidePanel it
   * unmounted itself whenever the agent sent a `ui_event` navigating to
   * another panel, which killed the turn mid-answer.
   *
   * That trigger is gone: ChatPanel now lives in AssistantDock and navigation
   * does not unmount it. The ownership rule stands regardless, because the
   * remaining unmount paths (ErrorBoundary fallback after a render crash,
   * project switch, HMR) can still land mid-turn, and none of them should
   * decide a turn is over. Terminal frames call this instead; ChatPanel's
   * unmount handler closes only an idle stream.
   */
  closeStream: () => void
  // Upload slice actions
  setUploads: (list: UploadMetaUI[]) => void
  addUpload: (meta: UploadMetaUI) => void
  removeUpload: (fileId: string) => void
  // Phase D polish #2 — batch progress actions.
  beginUploadBatch: (batchId: string, files: Array<{ name: string; size: number }>) => void
  markUploadRow: (
    batchId: string,
    rowId: string,
    patch: Partial<UploadBatchRow>,
  ) => void
  endUploadBatch: (batchId: string) => void
  // Phase D — attach-state actions
  setAttachedFileIds: (list: string[]) => void
  toggleAttached: (fileId: string) => void
  // Export-badge actions
  bumpUnseenExport: () => void
  acknowledgeExport: (fileId: string) => void
  clearUnseenExports: () => void

  // Lifecycle: clear UI-side conversation state on a project switch.
  resetForProjectSwitch: () => void
  setBoundProfileId: (id: string | null) => void
  /**
   * Task 13 — begin a fresh conversation WITHOUT a project switch (the
   * cross-wire profile-switch confirm, and any future explicit "New chat"
   * affordance). Nulls `sessionId` and clears the visible conversation, same
   * as `resetForProjectSwitch`'s conversation half, but additionally arms
   * `suppressHydrationOnce` — a project switch WANTS the new project's
   * chat.jsonl replayed on the next hydration pass; this does not.
   */
  startNewChat: () => void
  /**
   * Read-and-clear `suppressHydrationOnce` in one step so the hydration
   * effect can act on the value it saw without a second render racing a
   * fresh `startNewChat()` in between the read and the clear.
   */
  consumeSuppressHydrationOnce: () => boolean
}

// Phase D polish #2 — multi-file upload progress batch shapes.
export type UploadRowStatus = 'queued' | 'uploading' | 'ok' | 'failed'

export interface UploadBatchRow {
  // Stable id within the batch (the File name is fine; if duplicates exist
  // we append an index suffix at batch creation time so the row map stays
  // unique).
  rowId: string
  filename: string
  sizeBytes: number
  status: UploadRowStatus
  errorKind?: string
  errorMessage?: string
}

export interface UploadBatch {
  batchId: string
  startedAt: number
  rows: UploadBatchRow[]
}

// Re-exported subset of the API type — keeping the store's surface narrow
// avoids dragging the full server-side ImporMeta into every consumer.
export interface UploadMetaUI {
  file_id: string
  filename: string
  mime: string
  size: number
  kind: import('../api/uploads').UploadKind
  uploaded_at: number
  // Phase D polish #4 — PDF page count + truncation flag. Server-stamped
  // on upload; rendered as a badge in the chip strip.
  page_count?: number | null
  truncated_to_100_pages?: boolean | null
}

let _msgCounter = 0
function newMessageId() {
  _msgCounter += 1
  // Plain monotonic id — message ordering matters more than uniqueness.
  return `m${Date.now()}-${_msgCounter}`
}

/** A refused message exists only in the conversation: say so when that is cleared. */
function sayUnsentCleared(messages: ChatMessage[]) {
  const unsent = messages.filter((m) => m.neverSent).length
  if (unsent > 0) toast(`Your unsent ${unsent === 1 ? 'message was' : 'messages were'} cleared with the chat.`)
}

export const useChatStore = create<ChatState>((set, get) => ({
  sessionId: null,
  composerSeed: null,
  sourceGapDraft: null,
  requestQueue: [],
  lastRequest: null,
  activeRequest: null,
  profileId: null,
  boundProfileId: null,
  suppressHydrationOnce: false,
  newChatSeq: 0,
  messages: [],
  pending: null,
  choice: null,
  workflow: null,
  goal: null,
  toolProgress: {},
  usage: {
    input_tokens: 0,
    output_tokens: 0,
    cache_read_tokens: 0,
    cache_create_tokens: 0,
      reported: false,
  },
  streaming: false,
  error: null,
  utteranceGeneration: 1,
  setUtteranceGeneration: (n) => set({ utteranceGeneration: Math.max(1, Math.floor(n)) }),
  durableThreadId: null,
  setDurableThreadId: (id) => set({ durableThreadId: id }),
  streamCleanup: null,
  uploads: [],
  attachedFileIds: [],
  unseenExportCount: 0,
  uploadBatches: {},

  setSessionId: (id) => set({ sessionId: id }),
  seedComposer: (text) => set({ composerSeed: text }),
  setSourceGapDraft: (draft) => set({ sourceGapDraft: draft }),
  sendRequest: (raw, opts) => {
    const text = raw.trim()
    if (!text) return null
    const now = Date.now()
    const last = get().lastRequest
    if (last && last.text === text && now - last.at < REQUEST_DEDUPE_MS) return null
    const id = globalThis.crypto?.randomUUID?.() ?? String(now + Math.random())
    const req: QueuedRequest = { id, text, source: opts?.source, queuedAt: now }
    if (opts?.label) req.label = opts.label
    if (opts?.group) req.group = opts.group
    if (opts?.requiresChecked) req.requiresChecked = true
    if (opts?.harness) req.harness = opts.harness
    const openDock = opts?.openDock !== false
    set((s) => {
      // Live: at most one pending correction (latest wins), matching the
      // backend utterance admission capacity of one.
      const base = opts?.source === 'live'
        ? s.requestQueue.filter((r) => r.source !== 'live')
        : s.requestQueue
      return {
        requestQueue: [...base, req],
        lastRequest: { text, at: now },
      }
    })
    if (openDock) useUIStore.getState().setAssistantDockOpen(true)
    return id
  },
  takeNextRequest: () => {
    const [next, ...rest] = get().requestQueue
    if (!next) return null
    set({ requestQueue: rest, lastRequest: { text: next.text, at: Date.now() },
      activeRequest: next })
    return next
  },
  setActiveRequest: (r) => set({ activeRequest: r }),
  dropRequestGroup: (group) => set((s) => ({
    requestQueue: s.requestQueue.filter(r => r.group !== group),
  })),
  setProfileId: (id) => set({ profileId: id }),
  setBoundProfileId: (id) => set({ boundProfileId: id }),
  appendMessage: (msg) => set((s) => ({
    messages: [...s.messages, { ...msg, id: newMessageId(), ts: Date.now() }],
  })),
  setMessages: (msgs) => set({ messages: msgs }),
  appendTokenDelta: (delta, originProject) => set((s) => {
    if (!delta) return s
    const last = s.messages[s.messages.length - 1]
    if (last && last.role === 'assistant') {
      // Append the delta to the trailing assistant bubble.
      const updated: ChatMessage = { ...last, content: last.content + delta,
        ...(originProject !== undefined ? { origin_project: originProject } : {}) }
      return { messages: [...s.messages.slice(0, -1), updated] }
    }
    // No active assistant message — start a fresh one.
    return {
      messages: [...s.messages, {
        id: newMessageId(), ts: Date.now(),
        role: 'assistant', content: delta,
        ...(originProject !== undefined ? { origin_project: originProject } : {}),
      }],
    }
  }),
  appendThinkingDelta: (delta) => set((s) => {
    if (!delta) return s
    const last = s.messages[s.messages.length - 1]
    if (last && last.role === 'assistant') {
      const updated: ChatMessage = { ...last, thinking: (last.thinking ?? '') + delta }
      return { messages: [...s.messages.slice(0, -1), updated] }
    }
    // `thinking` frames precede `token` frames within a turn, so the first
    // one usually creates the assistant bubble rather than joining it.
    return {
      messages: [...s.messages, {
        id: newMessageId(), ts: Date.now(),
        role: 'assistant', content: '', thinking: delta,
      }],
    }
  }),
  setPending: (c) => set({ pending: c }),
  setChoice: (c) => set({ choice: c }),
  setWorkflow: (w) => set({ workflow: w }),
  setGoal: (g) => set({ goal: g }),
  appendToolProgress: (toolUseId, frame) => set((s) => {
    const prev = s.toolProgress[toolUseId] ?? []
    // Cap retained lines so long solves (PHASE/VALIDATION spam) cannot
    // unbounded-grow the Zustand slice; keep the newest 500 for the
    // collapsible progress panel under the tool row.
    return {
      toolProgress: {
        ...s.toolProgress,
        [toolUseId]: [...prev.slice(-499), frame],
      },
    }
  }),
  accrueUsage: (delta) => set((s) => ({
    usage: {
      input_tokens: s.usage.input_tokens + (delta.input_tokens ?? 0),
      output_tokens: s.usage.output_tokens + (delta.output_tokens ?? 0),
      cache_read_tokens: s.usage.cache_read_tokens + (delta.cache_read_tokens ?? 0),
      cache_create_tokens: s.usage.cache_create_tokens + (delta.cache_create_tokens ?? 0),
      // Sticky: one real report in a session makes the totals meaningful,
      // and a later turn on an endpoint that reports nothing must not erase
      // what earlier turns legitimately measured.
      reported: s.usage.reported || (delta.reported ?? false),
    },
  })),
  setStreaming: (v) => set({ streaming: v }),
  setError: (e) => set({ error: e }),
  setStreamCleanup: (fn) => set({ streamCleanup: fn }),
  closeStream: () => {
    const cleanup = get().streamCleanup
    try { cleanup?.() } catch { /* idempotent */ }
    set({ streamCleanup: null, streaming: false })
  },

  setUploads: (list) => set({ uploads: list }),
  addUpload: (meta) => set((s) => {
    // Dedup against existing entries by file_id so a re-upload of the same
    // bytes doesn't render a duplicate chip.
    const existing = s.uploads.find((u) => u.file_id === meta.file_id)
    if (existing) return s
    // Default-ON: a newly-uploaded file is attached to the NEXT message
    // unless the user unchecks it. The chip strip surfaces a checkbox so
    // the user can opt-out per chip; the "send" path reads `attachedFileIds`.
    const nextAttached = s.attachedFileIds.includes(meta.file_id)
      ? s.attachedFileIds
      : [meta.file_id, ...s.attachedFileIds]
    return { uploads: [meta, ...s.uploads], attachedFileIds: nextAttached }
  }),
  removeUpload: (fileId) => set((s) => ({
    uploads: s.uploads.filter((u) => u.file_id !== fileId),
    attachedFileIds: s.attachedFileIds.filter((id) => id !== fileId),
  })),

  setAttachedFileIds: (list) => set({ attachedFileIds: list }),
  toggleAttached: (fileId) => set((s) => ({
    attachedFileIds: s.attachedFileIds.includes(fileId)
      ? s.attachedFileIds.filter((id) => id !== fileId)
      : [...s.attachedFileIds, fileId],
  })),
  bumpUnseenExport: () => set((s) => ({ unseenExportCount: s.unseenExportCount + 1 })),
  acknowledgeExport: () => set((s) => ({
    unseenExportCount: Math.max(0, s.unseenExportCount - 1),
  })),
  clearUnseenExports: () => set({ unseenExportCount: 0 }),

  beginUploadBatch: (batchId, files) => set((s) => {
    // Dedup filename collisions within one batch by suffixing an index.
    const seen = new Map<string, number>()
    const rows: UploadBatchRow[] = files.map((f) => {
      const count = (seen.get(f.name) ?? 0) + 1
      seen.set(f.name, count)
      const rowId = count === 1 ? f.name : `${f.name} (${count})`
      return { rowId, filename: f.name, sizeBytes: f.size, status: 'queued' }
    })
    return {
      uploadBatches: {
        ...s.uploadBatches,
        [batchId]: { batchId, startedAt: Date.now(), rows },
      },
    }
  }),
  markUploadRow: (batchId, rowId, patch) => set((s) => {
    const batch = s.uploadBatches[batchId]
    if (!batch) return s
    return {
      uploadBatches: {
        ...s.uploadBatches,
        [batchId]: {
          ...batch,
          rows: batch.rows.map((r) => (r.rowId === rowId ? { ...r, ...patch } : r)),
        },
      },
    }
  }),
  endUploadBatch: (batchId) => set((s) => {
    if (!s.uploadBatches[batchId]) return s
    const { [batchId]: _gone, ...rest } = s.uploadBatches
    return { uploadBatches: rest }
  }),

  resetForProjectSwitch: () => {
    // Call the active cleanup (closes any open SSE) BEFORE clearing the ref.
    const cleanup = get().streamCleanup
    try { cleanup?.() } catch { /* idempotent */ }
    sayUnsentCleared(get().messages)
    set({
      sessionId: null,
      boundProfileId: null,
      messages: [],
      pending: null,
      choice: null,
      workflow: null,
      goal: null,
      toolProgress: {},
      usage: {
        input_tokens: 0, output_tokens: 0,
        cache_read_tokens: 0, cache_create_tokens: 0, reported: false,
      },
      streaming: false,
      error: null,
      streamCleanup: null,
      utteranceGeneration: 1,
      durableThreadId: null,
      uploads: [],
      attachedFileIds: [],
      unseenExportCount: 0,
      uploadBatches: {},
      sourceGapDraft: null,
      requestQueue: [],
      activeRequest: null,
    })
  },

  startNewChat: () => {
    // Unlike `resetForProjectSwitch`, this does NOT touch `streamCleanup` /
    // `streaming` — the dropdown that triggers the cross-wire confirm is
    // disabled while streaming, so there is no live turn to interrupt here.
    sayUnsentCleared(get().messages)
    set((s) => ({
      sessionId: null,
      sourceGapDraft: null,
      boundProfileId: null,
      messages: [],
      pending: null,
      choice: null,
      workflow: null,
      goal: null,
      toolProgress: {},
      error: null,
      utteranceGeneration: 1,
      durableThreadId: null,
      usage: {
        input_tokens: 0, output_tokens: 0,
        cache_read_tokens: 0, cache_create_tokens: 0, reported: false,
      },
      suppressHydrationOnce: true,
      // Always increments — see the field comment. This is the value the
      // hydration effect's dependency array watches, NOT `sessionId`.
      newChatSeq: s.newChatSeq + 1,
    }))
  },
  consumeSuppressHydrationOnce: () => {
    const v = get().suppressHydrationOnce
    if (v) set({ suppressHydrationOnce: false })
    return v
  },
}))
