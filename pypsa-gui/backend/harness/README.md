# The chat harness

Everything the in-app assistant needs that is **not** a language model, in
one folder. A provider (Claude, an OpenAI-compatible model, Kimi, Qwen, a
local endpoint) plugs in underneath; the harness is what makes the
assistant behave the same whichever one is active.

```
harness/
  protocol.py     the provider seam: LLMProvider, LLMRequest, LLMEvent, ERROR_KINDS
  catalogue.py    the tool declarations, their Safety tiers, TOOL_ROUTES (merges catalogue_tools/)
  catalogue_base.py  the `_t` / `_empty` builders and route sentinels fragments share
  catalogue_tools/   per-tool schema fragments: TOOLS, ROUTES, ORDER (RETRO-FRAG-1)
  tool_fragments.py  discovers and merges the fragment pairs; refuses clashes
  toolsets.py     ordered provider-neutral catalogue views and always-available controls
  events.py       the closed vocabulary of frames the turn loop yields to the UI; (live-voice 11c) `PROGRESS_FRAMES`, the separate vocabulary of the /progress stream (`tool_progress`, `job_snapshot`, `job_terminal`; live-voice 20 adds `progress_end`, the id-less last frame of every close the server makes, reason `monitor_ended`, `shutdown` or `error`)
  assurance.py    opt-in checked input/result drafts and publication gate
  assurance_scope.py  typed requested metrics, windows, cost basis and retained/comparison IDs
  assurance_conversation.py  bounded checked-scope carryover, cost clarification and previous-run selection
  assurance_recovery.py  private owned checkpoints, durable invalidation and native history recovery
  calculations.py  bounded formula/unit registry, raw masks and cost dependencies
  storage_calculations.py  raw StorageUnit power, state and chronological balance checks
  storage_costs.py  declared-basis direct StorageUnit discharge, holding and fixed costs
  durable.py      bounded network locks and cross-process owner-store transactions
  effects.py      exact confirmed input-write reservations, read-back and reconciliation
  guards.py       issue 04 S4a: REQUIRED_GUARDS (a schema guard per write/destructive tool, fail closed), the confirmation's args fingerprint and the no-progress stop; S4b: lock_refusal, the edit-lock check before any effect seam (denied project_locked / project_lock_unavailable)
  job_holds.py    issue 04 S5: holds on a job call (execution tiers) whose outcome is unknown, per session, keyed by project binding + tool: a later call is denied operation_pending (same G3 fingerprint) or operation_conflict before any effect seam; cleared only on evidence (worker future, job status, solve thread), a failed read keeps it; a repeat card bound to the hold id + fingerprint runs once; solve_queue_enqueue also reads the solve-queue store; issue 16 S1: a hold on a saved project is also an `assistant_job_holds` row plus a process registry of its evidence, so a new chat or tab of this process is denied too; issue 16 S2: another replica or a restart reads a row by its owner's lease (below, "Job holds across replicas"); a hold that could not be recorded adds `hold_note` to the result
  job_hold_store.py  issue 16: the one DB seam of the job-hold records (write, set_job, delete, exists, get, active; S2: renew, delete_if, foreign, and the strict solve_jobs reads solve_job_status, live_solve_jobs); every function raises, the caller decides
  effect_map.py   issue 11 S1: every effectful operation -> its postcondition (read_back/snapshot/job/unverified); the required guards are keyed on it, and each fragment declares EFFECTS
  outcomes.py     issue 04: each tool result's `_outcome` (completed/partial/failed/uncertain/denied; issue 11 S2, version 2: unverified, an effect with no read-back adapter) from an independent read, never the handler's word: jobs (S1), row writes, imports and exports against the whole-state map with extra_edits (S2, S4b), undo_last (S3), the raise and timeout paths (S4b)
  navigation.py   issued view actions and owner/project/turn/generation-bound browser ACKs
  displayed_adapters.py  per-results-tab displayed-data adapters: a tab ACKs `browser_displayed_data` only through one (A5.2); `check_registry` keeps result_views in step. Load flow, Emissions, Grid risk, Energy flow, Load shape, Curtailment, Prices, Capacity expansion and Storage cycling today; all but Load flow render `routers/results_displayed.py` views, which call their tab's route function (a windowed view binds the source, period, window and week it was called with; a multi-payload view binds `{part: payload}` read under one guard; a withheld MIP price binds as withheld and the words say `unavailable: <reason>`)
  reviewer.py     optional single bounded read-only review of qualitative interpretations
  publication.py  JSON/ZIP from the same validated answer, facts and evidence
  rollout.py      capabilities, profile/effect rollback and bounded shadow observation
  pilot_evaluation.py  independent finite-suite cases, release scoring and live resource ceilings
  trajectory_evaluation.py  issue 07b: closed suite of harness trajectories (positive + refusal control) scored from native state only; no runtime authority
  workflows/      the start menu and the step-by-step flows (Markdown + front matter)
  skills/         procedures the model loads on demand (<name>/SKILL.md)
  prompts/        the system-prompt fragments as Markdown, byte-identical to the old constants
  providers/      anthropic, openai_compat, openai_responses, usage (one token-usage meaning for both OpenAI wires), fake, and wiring (profile → provider, tools payload, history portability) — the only place a wire is named
  loop.py         the turn loop: the stream seam and tool dispatch (the former services/chat_service.py); `dispatch_tool_call` is the one per-call path (allowlist → guard → validators → card → handler) every caller drives; an allowlist refusal is `tool_not_offered`, or for a viewer's tool the role kept off the offer `project_view_only` with the unnamed view-only sentence (project-viewer-role 09)
  run_lifecycle.py  LC-19: a re-solve of current results is asked about before its card (`results_current`), and a failed solve names its triage reads; nothing re-runs by itself
  solver_bridge.py  the solver log → tool_progress bridge for a running run_simulation / run_ac_pf_stage call; (live-voice 11b) each bridge ends when its session's `monitor_generation` moves (Stop monitoring, `POST /api/chat/{id}/progress/stop`, `ChatSession.stop_monitoring`), which ends this session's observation only, never the job (cancelling is the `cancel_job` tool). The generation is per session and is not the 11c event-ring epoch
  progress_ids.py (live-voice 11c) /progress event ids `<epoch>:<seq>`: an epoch is a nonce signed with the server key and the session id, so a past epoch still verifies for its session after a restart (resumed with a `job_snapshot`) and another session's does not (409 `progress_cursor_foreign`)
  job_adapters.py the fg:/ad:/rpt: job handles for wait_for_job without holding the turn, and (live-voice 11a) `job_status` / `cancel_job`: one neutral view of every job family, solve queue and GridSpine included, with a cursor, start revision, outcome and a cancel that reports only what it verified. Cancel verdicts: `cancelled` (outcome cancelled and the worker exited), `cancel_requested` (sent, not yet confirmed within the settle bound, capped at `CANCEL_SETTLE_MAX_SECONDS`), `already_finished`, `finished_first`, `origin_lost` (a newer run took the record, the worker exited without a status, or the project was reopened as a new context: nothing is stopped; a switch to another project is 409 `job_project_mismatch`), `refused` (with `refusal.error_kind`: the queue refused the abort, or `not_stoppable`); a native handle with no owner is 409 `job_owner_unknown` on cancel. The stop is set on the handle's own record in the same solver-state-lock hold that checked its origin
  activity_history.py bounded owned job-origin/status observations across worker loss; no execution, numerical or approval authority
  completion_observer.py bounded weak native-worker status observation while Activity is closed; no advancement or retry
  continuation.py  LC-12: a plan's finished job continues its conversation once; no approval authority
  experiment_execution.py ordinary network-case admission and permanent no-replay receipts
  experiment_two_case.py sequential two-case admission with shared caps and failure policy
  experiment_reconciliation.py explicitly confirmed fenced native submission read-back; no execution or retry
  experiment_comparison.py current compatible objective comparisons and digest-bound export; no execution authority
  attention.py    bounded owned question/confirmation observations and versioned read-only inspection; no restored approval or answer authority
  owned_snapshots.py private atomic bounded snapshot storage shared by job and decision observations; schemas remain separate
  compose.py      the system prompt for a turn, the live network line, and the per-turn ui-context / Guided / workflow-step blocks
  memory_recall.py assistant memory in the prompt: the standing block (system prompt, after the skill catalogue; byte-stable until memory changes) and the turn block (next to the ui-context block); none in a headless run's turn
  budget.py       the per-turn / per-session / daily caps, the task caps that lower them for a bounded task (the card explanation), the retry schedule, the per-tool timeout, the budget gate
  stub.py         the scripted stub loop behind StreamRequest.script
  session.py      ChatSession, PendingConfirmation, the session registry with its TTL and cap
  confirm.py      the confirmation gate: tiers, the Guided write rule, auto-approve, parallel-destructive
  access.py       authenticated read-only current scope, confirmation policy, locks and configured limits
  restrictions.py revisioned personal saved-project tool restrictions; fresh admission/pickup checks, no grants
  approvals.py    every card's asked/decided record per owner and session; an approval that cannot be recorded does not run
  eventlog.py     the session event log: every model-visible input, append-only per owner and session; derive_messages, fork, torn-tail repair; the source of truth (the deque is its fold, a chat not in memory is rebuilt from it, interrupted turns are read off it, also read-only by the durable thread's restart reconcile, chat.jsonl is its projection)
  replay.py       fork a recorded session before one turn and run that turn again on another provider (smoke/replay_session.py)
  mcp_server.py   local MCP exposure (issue 11): the protocol behind /api/mcp (routers/mcp.py), the exposed catalogue, one `mcp-` chat session per agent, the per-launch token, the cards waiting in the panel
  mcp_client.py   external tools from admin-listed MCP servers (issue 19): the server list, the stdio and HTTP JSON-RPC client, the per-session tool list and tiers, the dispatcher
  goals.py        a goal with a round budget: set/pause/complete, what stops it after a turn, the per-turn goal block (rounds run in loop.run_turn)
  ratelimit.py    the /stream token bucket
  sse.py          the SSE framing of a yielded (event, payload); an optional `id:` line, written only on the /progress stream (live-voice 11c); that stream also sends a `: keepalive` comment while idle (live-voice 20)
  fence.py        the untrusted-content delimiters and the neutraliser
  results.py      tool-result shaping: coercion, truncation, the per-turn result budget, error content
  spill.py        oversized results kept whole per owner and session; the model gets a preview and a locator for `read_result`
  history.py      the in-memory trim and turn summary, chat.jsonl persistence (a projection of the event log), lineage
  metrics.py      the process-wide chat metrics behind GET /api/chat/metrics
```

Borrowed designs (phase 5): `docs/superpowers/assessments/2026-10-06-deepseek-harness-adoption-assessment.md`; issues 13–20 under `.scratch/harness/issues/` (20 and 15 done, the rest re-scoped against the modules above on 2026-10-12, plan §9). Spec: `.scratch/harness/spec.md`. Plan:
`docs/superpowers/plans/2026-10-05-chat-harness.md`. Vocabulary:
`pypsa-gui/CONTEXT.md` (Harness, Workflow, Skill, Choice card, Start menu).

Activity's decision observations are read-only. `attention.py` captures admitted
Choice frames and audited native confirmation outcomes in a separate private
owner/project store (newest 256 origins, 1 MB, 30-day visibility, lazy expiry).
`GET /api/chat/decisions/{id}` rechecks project access and the listed revision/view
digest; a changed record needs a new Activity snapshot. The digest is not an
approval credential. Inspection never restores sessions or approval tokens,
answers questions, or certifies effects/results. A later native turn is only a
recorded follow-up, not proof of resolution. See
`.scratch/chat-companion/issues/04c-retained-decision-observations.md` for the
recovery, unavailable-history and remaining-scope contract.

Published checked-answer receipts with unavailable or clarification-required
result slots also retain a bounded `source_gap` observation in the same store.
Inspection shows the exact answer/turn origin and request descriptors with
missing metric reasons, never result values or evidence authority. These are
historical gaps: later turns do not silently resolve them, and the inspector
does not recheck evidence or execute work. Fully answered requests and non-scoped
refusals are not captured by this adapter. See
`.scratch/chat-companion/issues/04d-retained-source-gaps.md`.

An inspectable, fully specified source gap can prepare a separate checked
follow-up card in the current chat. Sending requires an explicit user click,
strict checking and an exact version/digest-bound source_gap_ref plus scope.
The native worker rechecks current owner/project access and the unchanged
request before provider work. Clarification-required scopes are not guessed.
Only an admitted answer_approved publication appends a bounded link (at most
eight) to the original gap. A receipt's request_complete flag describes that
turn, not current evidence or resolution; the gap remains historical Needs
review. Preparation never queues a send, alters the ordinary draft, restores an
old session or changes global opt-in. See the CP-04e contract in
`.scratch/chat-companion/issues/04e-explicit-gap-followups.md`.

Registered jobs with an established native Thread can also be observed while
Activity and native waits are closed. `completion_observer.py` uses one daemon,
at most 512 weak context bindings and a 24-hour watch limit. It reads only exact
native status without waiting for lifecycle locks, then journals outside those
locks to the registration's owned destination. Missing/replaced/rebound sources,
exited workers without terminal status and missed capture remain unknown/Needs
review; a completion observation is not engineering evidence or quiescence.
This best-effort observer cannot recover a terminal slot already replaced or a
process that died before persistence. It never advances or retries work. See
`.scratch/chat-companion/issues/04f-native-completion-observation.md`.

## The contract

In-page chat's access summary reads the same authenticated `/api/chat/access`
snapshot as the dock. ChatPanel supplies its actual next-turn checked selection
to both surfaces; opening the summary never sends a message or approves a card.
The summary hides observations during refresh/failure or a scope mismatch and
offers the existing full review and revisioned restriction editor. It is an
observation, not admission authority or proof that a running answer was checked.
See `.scratch/chat-companion/issues/06d-companion-access-summary.md`.

1. **Layering.** `services/* <- harness <- harness/providers`. Nothing in
   this folder outside `providers/` imports an SDK or names a wire
   (`anthropic`, `openai`, `cache_control`). `tests/test_harness_layout.py`
   greps for it. Cache intent is the `stable` flag, never a vendor word.
2. **Tools are data.** A tool is one entry in `catalogue.TOOLS`
   (`{name, description, input_schema}`), its handler one entry in
   `services.chat_tools.DISPATCHERS`, its route one entry in
   `catalogue.TOOL_ROUTES`. The `Safety: <tier>` text in the description IS
   the tier declaration (`catalogue.safety_tier_for`). The parity tests
   (`test_chat_tools_schema_match.py`, `test_chat_tools_endpoint_map.py`)
   keep the three in step. A NEW tool is a fragment pair, not a row in those
   files (RETRO-FRAG-1): `harness/catalogue_tools/<stem>.py` (TOOLS, ROUTES,
   optional NETWORK_WRITES / NON_NETWORK_WRITES, `ORDER = YYYYMMDDNN`, and
   `EFFECTS = {name: postcondition}` for each tool of an effect tier, which
   `harness/effect_map.py` requires (issue 11); imports only
   `harness.catalogue_base`) and `services/chat_dispatchers/<stem>.py`
   (DISPATCHERS, optional PRE_DISPATCH_VALIDATORS and LOCK_GATED, the routeless
   tools that write the project folder). `harness/tool_fragments.py`
   discovers both at import and merges them before the chat_tools gates wrap
   DISPATCHERS; a duplicate name or key, an ORDER clash or an unpaired module
   refuses the import with both module names (`tests/test_tool_fragments.py`).
3. **Frames are closed.** Every `(event, payload)` the loop yields is named
   in `events.FRAMES`; the tripwire test fails on a new name.
4. **Behaviour is Markdown.** A workflow or a skill is a file; adding one
   is a content change. Files are read from this package only — never from
   a project directory or an upload — because they are instructions. One
   exception (issue 14, owner decision Q16): user skills from
   `<app data>/skills/`, an install's own folder, ranked after the package;
   a user skill named like a package skill is refused, never shadowing it.
5. **Per-turn, not system.** Anything that changes with the user's place
   (the workflow step, the Guided rules, `ui_context`) travels as per-turn
   user content. The system prompt stays byte-identical and cached.
6. **The confirmation card is not negotiable.** A workflow may say "a card
   follows"; it cannot change which tier gets one.
7. **Old paths still work.** `services.chat_service`,
   `services.llm_provider`, `services.chat_tools_schema`,
   `services.llm_anthropic`, `services.llm_openai_compat` and
   `services.llm_fake` are `sys.modules` aliases of the harness modules:
   same objects, same monkeypatches. New code imports from `harness.*`.
8. **The loop's provider words only go down.** `loop.py` arrived carrying
   the seam spec's known leaks; the wiring (profile resolution, the
   provider factory, the history-portability filter) now lives in
   `providers/wiring.py`, and the layout test pins what is left in the loop
   (the capability refusals in the turn body). A new one goes into
   `providers/`, not into the loop.
9. **Model-visible means logged.** The session event log (`eventlog.py`,
   issue 13) is the source of truth: `ChatSession.messages` changes only
   through `eventlog.apply`, which records an event and folds it in with the
   step `derive_messages` uses (`append_history_message`, its trim,
   `rewind_session` and `reset_history` all go through it), so the deque IS
   the log's projection. A session not in memory is rebuilt from its log; the
   log's `turn/start` replaced the pending-turn WAL; each `chat.jsonl` record
   is a `turn/record` event first. A new writer to `session.messages` goes
   through `eventlog.apply` (`tests/test_harness_eventlog_truth.py` fails on
   one that does not).

## Current access visibility

`GET /api/chat/access` authenticates the current project and optional owned
session without creating a turn or connecting external servers. It projects the
same `confirm.confirmation_policy` used by the ordinary gate, current project
lock, checked selection and configured caps. The Guided/Expert and checked
query selections describe a next turn, not a running turn. The read-only view is
not an action capability, remaining-budget estimate, complete readiness check or
permission to incur charges. Unknown usage is unavailable rather than zero.
Locks are inspected without pruning expired rows; busy chat state returns 409
without waiting behind a turn's session lock. In Guided, `guided_uncarded`
lists each `confirm.GUIDED_UNCARDED` tool with its native disposition (computed
as Expert gates it, under the saved restriction), so the view names the
exceptions to Guided's write row; Expert returns `[]` (LC-16 B9). The response is `no-store`;
dispatch and effect commit keep their own current checks. The dock's **Access
and approvals** disclosure hides stale/failed or mismatched-scope reads. Existing
Confirmation/Choice cards and Activity remain the decision paths. See
`.scratch/chat-companion/issues/06a-effective-permission-visibility.md` for limits
and the remaining CP-06 contract.

Ordinary and checked dispatch snapshot finite JSON arguments before emitting
frames. Emitted request/card arguments and the pending token record are separate
copies. Approval cannot replace the action with a caller-mutated argument.
Current server confirmation-tier sets, native exemptions and token lifetime form
an effective configuration revision; a change while waiting revokes approval.
Dispatch also rechecks that revision, the tool's tier and its external server
identity before admission and at worker pickup. This is not a durable policy
history or an external-server reconnect/configuration revision (CP-13).

Access and approvals can save the authenticated user's personal rule for the
current saved project: standard server floors, an ordinary audited card for
every non-read tool, or refusal of non-read tools. This includes native and
external dispatch in both modes and checked turns; it grants no new tools or
checked adapters. Read-only tools can still involve inference and usage limits.
An additive owner/project database row stores the current mode and revision.
PUT `/api/chat/restrictions` requires the current project binding and expected
revision; concurrent or stale saves cannot overwrite another choice. Clearing
saves standard with a new revision. Missing rows preserve server floors;
unavailable/corrupt storage refuses admission. Fresh reads after approval and
at actual worker pickup invalidate changed revisions, including change-and-restore.
Saving does not cancel handlers already started. Rules are not imported with
project data, inherited by scenarios or shared with other users. This current
record is not durable policy history. See
`.scratch/chat-companion/issues/06c-saved-restrictions.md`.

## Component schema discovery

`get_component_schema` is an ordinary read-tier control, available in every
toolset and within the existing provider offer caps. It pages the actual
component request models, PyPSA defaults and asset descriptors: stored/display
units, declared JSON constraints, defaults, and conservative derived/output
editability. A page is at most3800 serialized characters; advance `offset` by
`returned` while `has_more`. An individually oversized field refuses rather
than silently clipping its schema. Query matches field names/labels, not values.

This is class metadata, including in a networkless planning context, never
proof that a project has an instance or supports an engine. Actual values stay
on-demand through existing owned component reads. The metadata hash is not an
input revision, validation-policy revision or approval. Native handlers still
validate every write, including cross-field rules absent from JSON Schema.
Personal read-only rules remain authoritative even for a field marked editable;
the strict checked pilot continues to refuse this unmapped tool. Non-component
service/domain schemas and exact target resolution remain LC-01 follow-ups.

## Site 3D scene tools (SC-07)

`site_scene_read`, `site_scene_prepare`, `site_scene_apply` and `site_scene_cancel`
(`services/site_scene/chat.py`) run the functions the scene routes run, on the
caller's foreground project, re-authorized on every call. A `site_id` is only a
key: an unknown, deleted or foreign one is the route's `not_found`.
- **Read** is capped in items and bytes, names every cut (`truncated`) and gap
  (`unavailable`), lists its user-authored fields (`data_fields`) and returns
  no coordinates, footprints or meshes. `my_previews` lists the caller's own
  `open` and `outcome_unknown` previews (`chat.my_previews`: owner-scoped,
  status from the chain first, capped at `MAX_LIVE_PER_OWNER`); the scene GET
  lists the same, `applied` included. The client drops the cached scene when
  the signed-in user changes (`USER_SCOPED_ROOTS`).
- **Prepare** is read-tier with no card, but checks the edit lock and the saved
  chat rule. A caller holds at most `MAX_LIVE_PER_OWNER` open previews, and a
  chat preview never evicts another one (`proposals._admit_owned`); the route
  keeps its evicting behaviour.
- **Apply** needs `proposal_id`, `input_hash` and `expected_revision`, and its
  card (`edit_card_site.py`) binds them with the owner, project and Site. Each
  target the card maps is a typed row with a `check`; the receipt reads every
  target back from disk under the network lock and is `verified` only when each
  matches the plan, else `uncertain`. A row's `not_compared` names the fields
  its check does not compare (model-facing only). Features are named in words
  (`chat.feature_words`), never by scene id. An apply whose outcome is unknown is
  the `scene_apply_outcome_unknown` error kind, never a receipt.
- **Cancel** reaches only the caller's own preview and carries no card
  (`GUIDED_UNCARDED`).
- **Results** (`site_scene_results`, `chat_results.py`, S6a) runs the scene
  results route's own `parse_query`, `gate` and `project` in the route's lock
  order: the store lock for the scene read, released, then the network lock.
  The gate alone decides whether a number is shown, so out-of-date results
  carry only the gate's reason. Buildings and groups are named in
  `feature_words`, never by scene id or model uid. `building` narrows to one,
  matched exactly, and an ambiguous or unknown word is `invalid_input`. Whole
  items are cut to `MAX_ITEMS` and the answer to `MAX_READ_BYTES`, with every
  cut named in `truncated`.
- **Per-turn block.** The browser's `ui_context.site_scene` hint only names the
  Site. The `[site 3d]` lines in the per-turn block (`compose._format_ui_context`,
  D11's frozen block) come from a server re-read.

## Edit cards (LC-04)

Owner decision Q3: every chat edit shows an old → new card before it applies,
in Expert as in Guided, settings included. `harness/edit_card.py` is the one
preview → confirm → receipt contract; the dispatcher (`loop.py`) calls it for
every tool `edit_card.is_edit` names, and the browser renders it with one
component (`frontend/src/components/EditCard.tsx`).

- **What is an edit.** A tool that writes the live network
  (`catalogue.tool_edits_network`) or a project setting (`SETTINGS_EDITS`).
  Every other write-tier tool is in `NOT_EDITS` with its reason;
  `tests/test_edit_card.py` fails on an unclassified new write tool. An edit
  is gated as Guided gates a write, so Expert shows the card too. The reverse
  holds for `confirm.GUIDED_UNCARDED` (`preview_project_changes`): it stores a
  record and changes nothing, so Guided gates it as Expert does and the apply
  card is the one approval (OJ-21).
- **Preview.** `preview(tool, args)` returns `{version, kind, tool, rows,
  says, complete, binding, sets, digest}`, or refuses before any card (`unknown_field`,
  `derived_field`, `read_only_field`, `invalid_edit_value`,
  `component_not_found`, `edit_refused`). Component rows come from running the
  NATIVE handler on an isolated copy (`workflow_tools._isolated`, change log
  suppressed), so derived columns are exactly what the native derive writes;
  they appear as `role: 'derived'` rows. Values are in stored units; a field
  with a display scale also carries `display` (e.g. EUR/MWh stored, EUR/kWh
  shown). Nothing in the seam converts or annualises a value.
- **Approval binding.** The card rides the ordinary
  `tool_pending_confirmation` frame as `edit_card`. Just before the handler
  runs, `require_current` re-previews; a different digest (the inputs moved)
  refuses with `edit_preview_stale` and applies nothing.
- **Receipt.** The tool result gains `_edit_receipt`: each row read back
  natively, `outcome: verified` only when every value equals the card's `new`
  (otherwise `uncertain`), `results_stale` (the last solve's input fingerprint
  differs from now) and `undo: {tool: 'undo_last', available}` (`available`
  for a turn-captured tool, or one in `edit_card.SELF_UNDO_TOOLS` whose route
  pushes its own one step, such as `confirm_unrecorded_series`). A card with
  `sets` passes them on, so Guided words the receipt as the card did; each set
  also lists `inactive_names`, which the table marks "(inactive)".
- **Adding an edit kind** (TS-04's series refinement, a new settings tool):
  `edit_card.register(tool, Adapter(kind, preview, readback))`, where
  `preview(args)` returns rows `{component_class, name, field, label, old,
  new, unit, role}` and `readback(args, rows)` the stored values in row order.
  An optional `Adapter.binding(args)` returns a dict the card carries as
  `binding` and its digest covers (a stored record the edit applies).
  An optional `Adapter.sets(args)` returns the set lines the card carries as
  `sets` (LC-16 OJ-22), also under its digest; `says` then names each set
  once ("selector · N assets · field × 1.2 (+20 %)") instead of its members.
  An edit without an adapter still gets a card of kind `arguments`
  (`complete: false`): the requested values, no old value claimed, and its
  receipt is never `verified`.
- **Multi-asset routing (LC-16 slice C, `harness/edit_routing.py`).** Before
  dispatching a model response, the loop computes `session.turn_redirects`:
  `bulk_update_components` on two or more names, and `update_component` when
  the response holds another such single edit or one was already applied this
  turn, are refused with `use_project_preview` when the preview takes every
  field (`assistant_tools.preview_kind`, the preview's own test, per class).
  The refusal is model-only: no frame, one `is_error` tool_result per call,
  its message carrying the names-form `changes` for `preview_project_changes`
  (calls of that response only, never an applied edit). A text field, a flag
  the preview cannot take or a rename keeps its own card. An applied single
  edit counts until an execution-tier success (a run, an applied preview);
  assurance turns and external tools are not routed. HTTP routes are unchanged.
- **Project settings cards (Q3-CARDS-1).** `update_project_flow_scope`,
  `update_project_settings`, `update_project_scenario_metadata` and
  `update_decision_study` write to files and rows, not the network, so their
  adapters read the old value from the store the tool writes and take the new
  value from its validator; a preview writes nothing and checks the caller's
  access first. A value the user names always shows (old = new when unchanged,
  "not set" when absent); a whole-document payload (scope, study intake) shows
  only what differs. Study intake shows at most `STUDY_LEAF_CAP` rows plus a
  note, summarises lists and objects, and shows a secret-like key only as "set".
  `tests/test_edit_card.py` pins the tools still without an adapter (none today; a new
  settings edit tool needs its adapter in the same change).
  The rest live one module per area: `edit_card_site` (connection, sites, finance, tariffs,
  participants), `edit_card_library` (Library items, series, meter data, weather choice, map
  geometry), `edit_card_reports`, `edit_card_campus` (gridspine and campus) and
  `edit_card_records` (stress scenarios, asset health, study ledger, layout). Where a handler had
  no pure validator the card needs, the handler's check was extracted (`_patched_study`,
  `planned_config_update`, `prepare_item`, …) so the write and the card call one function.
  `_edit_receipt` is the first key of the result (the second, after `_assurance`, when the result
  is checked), so a spilled or truncated result keeps it.
- **Settings cards (LC-16 slice C, OJ-44).** `update_solver_config`,
  `update_meta` and `set_investment_period_weightings` run their own handler on
  an isolated copy (`edit_card._sandbox`), so the card refuses what the route
  refuses (`invalid_edit_value` for a schema error, `edit_refused` for a route
  refusal). Solver rows carry the Settings panel's `label`, `unit` and, for
  enumerated values, `words` (Guided shows them); shares carry a `%` `display`;
  `old_applies: false` marks an old value the old settings did not use (the
  card shows "—"); a dict setting is one row per key (`load_scalers.<key>`).
  A move to rolling dispatch adds an asset-less `note`, which the card shows
  under its table. `finance` and `commercial` refuse with `settings_own_route`.
  Weightings are one row per period and column (`years.<period>`), by period.
- **Campus island: `campus_apply_gfm_settings` (W10 R3).** The grid-forming
  recommendation's apply, one card for the Control › Grid-forming tab and the
  copilot. The adapter names its section (`Adapter.section_id="assets"`, rows
  of class `Settings` carry no component), and takes the project from the call's
  `project_id`, or from `edit_card.for_project(project)` where a route has
  already authorised it (never from a model argument). Rows are each changed
  setting current → recommended, then notes (the recommendation's time, the
  island study discarded, the hub re-solve). The digest binds the recommendation's
  time and values, and the network (`binding`: the saved file's digest, and the
  in-memory network's fingerprint when the project is the active one); the loop
  rechecks it before the handler, and the handler once more right before the
  write. The panel reads the card at
  `GET /api/campus-electrical/{name}/island/gfm-settings/card` and sends its
  digest to `POST …/gfm-settings/apply`, which requires it (422 without) and
  answers with the `receipt`. A stale recommendation refuses with its own
  reason (what changed since the run). `apply_settings`' refusals
  map to the card's kinds: 409 `edit_preview_stale`, nothing to change
  `nothing_to_change`, a refused value `invalid_edit_value`.
- **Flow section (PR-2).** Each component row carries a FlowTarget
  `{section, panel, component, entity, field}` from
  `flow_service.section_for_component` (the flow's own class rule), and the
  card names its `section`. The section's flow state before the write rides
  the card outside the digest (`section_state`); the receipt adds `section`
  with the state after the write and whether it `changed`. The browser's
  "Show in Properties" selects the component in place; the chat stays open.
- **Equipment tables (data-to-model slice 1).** `apply_equipment_mapping`
  writes a mapped CSV/XLSX table onto assets of one class
  (`services/equipment_table.py`). Each typed row also carries `source`
  (upload id, filename, full sha256, sheet, row, column, cell, raw value and
  unit) and, for a cost, `money`; left-out cells ride as `note` rows with
  `gap`. The digest binds each row's source cell but not its `raw` text.
  Changed table bytes refuse (`source_changed`); an XLSX zip bomb or DOCTYPE
  refuses before parsing (`table_unsafe`); time-series fields stay out
  (`time_series_not_supported_here`). The live write holds the mutation lock
  across the loop and writes exactly the card's typed cells, refusing
  (`edit_preview_stale`) before the first write if any `old` moved. It loops
  the native update per asset, so a native refusal part-way returns `partial`
  with `written`, `failed` and `not_attempted`; one undo snapshot (the turn's,
  or the HTTP middleware's) reverts the whole table. Provenance source:
  `upload:<id>#<sha16> <sheet>!<cell>`. The in-lock check also compares each
  value written with its row's `new`. The route always compares the approved
  digest: the turn loop binds the shown card's digest
  (`edit_card.approved`) around the handler, and the tool passes it on. The
  Expert manual-mapping form (asset table › "Import values from a file…")
  previews through `POST /api/equipment_table/preview`, a read outside
  `/api/network` (no undo snapshot, no results cleared), and applies through
  the same route with the card's digest.
- **PDF datasheets (data-to-model slice 2).** `apply_document_values` writes
  values cited from an uploaded PDF onto assets of one class
  (`services/document_values.py`). The model cites `{names, field, page, quote,
  unit, value_text?}` and never a value: the server finds the quote on that page
  (NFKC and whitespace only; `quote_not_found` names the pages where it is), reads
  the one number in it (`ambiguous_value` for several, a range or any ±;
  `ambiguous_number` for `1.250` until `decimal_mark` is stated; spaces group
  thousands only with a stated mark; a negative needs a field whose schema states a
  negative minimum, `negative_not_allowed`), takes the unit from the field's schema
  as slice 1 does, and checks a cost's currency against the quote and the project's
  finance currency (`currency_mismatch`; `money_basis_missing` when none is stated).
  The plan has slice 1's shape, so `equipment_table.apply` writes it, with the same
  in-lock check, `partial` and one undo. Each typed row's `source` holds the upload,
  full sha256, page, raw quote, number text, unit, scale and decimal mark; the
  digest binds all but the number text (the value is the row's `new`). Provenance:
  `pdf:<id>#<sha16> p<page> "<quote>"`. The PDF is parsed in a child process
  (`services/pdf_text_worker.py`) killed at `PARSE_SECONDS`, under an address-space
  limit: over budget or unparseable refuses `pdf_unreadable`, an encrypted file
  `pdf_encrypted`, a cited page with no text layer `no_text_layer` (no OCR). Text in
  the document is data: it is only matched and parsed. The dialog's preview is
  `POST /api/document_values/preview` (a read, as slice 1's). With `find`, the
  preview also lists `candidates` per field (`document_values.find`): lines of at
  most `MAX_QUOTE_CHARS` holding a number followed by one of the field's units as
  whole words, each offered only if its own citation would pass `locate` and
  `_value`; label matches first. `find` is left out of the card's arguments. The
  dialog (asset table › "Import values from a file…", a PDF upload) shows them as a
  quote picker; the model cites on its own.
- **PDF tariffs and PPAs (data-to-model slice 2, PR-B).**
  `apply_commercial_document_values` (a `SETTINGS_EDITS` tool) writes values cited
  from a PDF onto the import tariff's items (`periods[<name>].rate`,
  `periods[<name>].tier_rates[<j>]`, `tiers[<j>].rate`) and PPA contracts
  (`services/document_values_commercial.py`), with PR-A's citation checks. Values
  only, onto items and contracts that exist (`component_not_found`: "Add it in
  Import tariff / Contracts first"); a library-pinned tariff or contract is
  `library_pinned`. A tariff value takes its item's unit, with one declared scale
  (/MWh into `per_kwh`, ×1/1000; the row keeps the raw value and unit). Every rate
  and price states its currency (`money_basis_missing`, `currency_mismatch`); a PPA
  price also its money year, written as the contract's `base_year` when unset, a
  different one `money_year_mismatch`, never adjusted. Each typed row carries the
  stored commercial config's sha256 (`basis`), so the digest binds it; the apply
  (`POST /api/simulation/document_values/apply`, behind the foreign-lock gate)
  holds the network and solver-state locks from the compare-and-set through the
  readback, refuses a new preflight error (`commercial_preflight_failed`; older
  ones are card notes) and saves through the solver-config route.
  `commercial.provenance` records each value's source, value, unit, currency and
  money year; it is outside the library item hashes and the assumptions digest, and
  `document_source` speaks for a value only while it is unchanged. The solver
  config is not on the network undo stack: `undo.available` is false and the card
  and receipt say to set the old values back. Preview: `POST
  /api/document_values/commercial/preview` (a read); its `find` keys candidates
  by `tariff:<item>` and `ppa:<field>` (`document_values_commercial.wanted`). The
  dialog opens from section 7's Import tariff and Contracts blocks ("Fill values
  from a PDF…").
- **Change-set card (LC-47, `harness/change_set.py`).** A model response with
  two or more ordinary edits gets ONE card with a tick box per row, not one
  card each. After LC-16 routing and before any tool frame, `offer` picks the
  members: edit tools of tier `write` only. Destructive tools (deletes,
  imports), `CARD_ONLY_TOOLS`, `ALWAYS_CARD_TOOLS` and `set_requirement` stay
  out, and so do external, job-hold and task-step calls, assurance turns, a
  run's own session, calls routed to the preview, and calls the guards, the
  validator, a restriction or the preview would refuse. Two members never touch
  the same component (derived rows included); the later one keeps its own card.
  Confirmed requirements are checked on the union of the members' native rows.
  Only `scalar_bound` is allow-listed: any other active kind, including
  `preserve_horizon` and any kind added later, means no set. The card says in
  `requirements.says` that the rows were checked together. The card is one
  `tool_pending_confirmation` frame carrying `change_set: {version, items,
  digest}` under one token. Each item's `source` comes only from an adapter's
  row field, otherwise "proposed by the assistant". `POST /chat/{id}/confirm`
  takes `ticked` (tool_use ids): it is a 400 on any other card or for an id not
  on the card, and keeps the token. A missing `ticked` means all rows; `[]`
  denies. A `ticked` that is not a list is the route's own 422, before the
  session sees it: nothing runs and the token stays. In `confirm._confirm_destructive_tool` each member is admitted by
  `member_gate` in place of its own card. A ticked row runs only while its fresh
  preview still writes what the card showed: an old value may differ only on a
  column an earlier verified write of the response created (absent when the
  card was raised), and only from not set to that column's declared default
  (`eh_columns`; a column with none opens nothing). Otherwise
  it is `edit_preview_stale`. An unticked row is refused with `change_unticked`, and a
  deny or expiry denies every row. Approvals: one `asked` per member with the
  set's token; `decided(by="change_set:<token6>")` only for ticked rows. The
  ordinary write path then runs unchanged (require_current, handler, native
  read-back, `_edit_receipt`). One `change_set_receipt` frame follows the batch.
  Each row is applied (verified and changed), unchanged, uncertain, failed,
  stale, unticked or not_run, with `landed`; `all_applied` holds only when every
  ticked row landed. A failed row does not stop the later rows. `not_run` is a
  ticked row of an approved set that the turn ended before (the tool-call cap,
  a project switch, an error escaping the dispatch): it never reached its
  gate, so nothing was written; a row past its gate with no receipt stays
  uncertain. An unticked row reads unticked whatever stopped the set and is
  never counted as ticked or failed. When the dispatch ends the turn itself,
  or raises, the receipt is sent first: the browser stops reading at
  `session_done` and `error`. The browser shows the
  card and the receipt in `frontend/src/components/ChangeSetCard.tsx`; `/confirm`
  carries the ticked ids as `ticked`. `ENABLED` switches membership off.
- **Prompt.** `prompts/edit_card.md` (tools-on): ambiguity asks one Choice of
  component and app-described field with unit and basis; never a derived field.
- **Not covered here.** Checked-assurance turns keep their own effect path
  (`effects.py`) and do not get a card from this seam.

## Target and reference resolution (LC-01B, LC-10)

Two read-tier controls name a target before anything reads or changes it.
Neither activates, selects or opens anything, and neither grants authority:
every later use rechecks access natively.

- `resolve_project_target(project_name)` maps an exact project name to its
  canonical `project_id`: no trimming, case-folding, partial match or
  UUID guessing, and unknown and inaccessible names fail the same way.
- `resolve_reference(target, ...)` applies one ladder for "this", "the" and
  "latest": explicit, on screen, discussed last, the only one, otherwise
  candidates to ask about with one `ask_user` Choice. The on-screen rung
  reads `ChatSession.turn_ui_context`, which the loop replaces every turn
  with the request's UI context; it is a hint, re-read against the active
  network or the project's run records. `says` names what was resolved and
  `ignored` the hints that were not used. The tools-on prompt part
  `prompts/reference_ladder.md` tells the model when to call it.

## Local MCP exposure (issue 11)

On the desktop (local mode), an agent on this machine drives the app through
`POST /api/mcp` (`mcp_server.py`, `routers/mcp.py`). At startup the app writes
`<app data>/mcp-endpoint.json` with this launch's URL and bearer token. A
client that speaks Streamable HTTP can use them directly. A stdio client runs
`python pypsa-gui/backend/mcp_stdio.py`, which reads the file for every message
and forwards it, so the desktop's per-launch port never has to be configured.
The frozen desktop bundle deliberately has **no** `pypsa-gui mcp` subcommand
(owner decision, 2026-10-14): the script stays standalone, and a bundle-only
user connects an HTTP-capable client with the endpoint file instead.

* Every call goes through `loop.dispatch_tool_call` with write and above
  carded; the card waits in the panel's external-agent strip.
* One call at a time per session (a second answers 409, JSON-RPC -32002); at
  most `MAX_SESSIONS_PER_USER` sessions per user, the oldest idle one evicted
  for a new one, and 429 when every one is waiting on a card.
* The token is compared in constant time as bytes; a malformed header is a 401.
* The endpoint file is written with mode 0600. **On Windows `chmod` does not
  restrict it**: there it relies on the per-user app-data folder's ACL
  (`%LOCALAPPDATA%`, readable by the user and administrators only).

## The harness tools

### Checked-answer contracts

`PYPSA_GUI_ANSWER_ASSURANCE_MODE=strict` withholds model prose/thinking and gates
publication through `assurance.py`; the default remains `disabled`. `pilot`
admits an explicit version-1 strict request. The chat's **Check answers** option
uses the shared harness when the server enables pilot
mode. Checking defaults off for new pilot chats and project bindings; strict
server mode requires it. A checked result is never spilled, so a long one is cut
for the model; `_assurance` is its first key, so the cut keeps the outcome and
evidence ids. Browser publication is armed before dispatch and refuses
an omitted/downgraded acknowledgement. Retries, edits and clarification choices
preserve checked policy, including a conservative history hint when an earlier
answer is unavailable. That hint is never approval. Read the
[pilot activation and rollback guide](../../../.scratch/assistant-assurance/checked-opt-in-runbook.md).
The repeatable CI pilot evaluation runs 292 independent positive/adversarial cases
and rejects missing coverage or nonzero errors. `pixi run gui-pilot-evaluation`
writes a versioned report; optional live generation has fixed pre-send ceilings.
See the [evaluation runbook](../../../.scratch/assistant-assurance/pilot-evaluation-runbook.md).
This finite-suite result does not confer production or independent domain approval.
Offline `review_calibration.py` prepares blind interpretation judgments and
reconciles two independently attested domain reviewers. Incomplete/disputed
labels and provider errors prevent complete measurement. Synthetic cases cannot
produce population error estimates; identity and sampling attestations require
external verification. See the [calibration and review guide](../../../.scratch/assistant-assurance/calibration-runbook.md).
Shared scope and calculation modules own project/entity/window/metric constraints, required-slot dispositions, units,
formulas and coverage. Five bounded profiles support generator dispatch,
declared-basis generator costs, a linear network subset, StorageUnit dispatch
and declared-basis direct StorageUnit costs. A sixth, `carrier-energy/1`
(`carrier_calculations.py`), sums one exact carrier's generator energy, combined
peak and StorageUnit charge/discharge; it is opt-in (`calculations.OPT_IN_PROFILES`
run only when listed in `PYPSA_GUI_ANSWER_ASSURANCE_PROFILES`), excludes Links and
Stores and always discloses how many it excluded. `branch-loading/1` and
`network-loading/1` (`branch_calculations.py`, also opt-in) check one Line or
Transformer, or the whole network, against `loadflow_summary`'s LOPF definition:
P-only flow max(|p0|, |p1|) over rating·s_max_pu(t), overload above 1 + 1e-6. They
refuse whenever AC power-flow results exist. `ac-branch-loading/1`
(`ac_branch_calculations.py`, opt-in, AA-13) reads one Line or Transformer from the AC
flow's own results with the tab's `ac_pf` readers (apparent power; a branch with no q
recorded answers its rating only, its flow metrics `reactive_flow_unavailable`) over the
window's converged snapshots only. Any snapshot not
converged or unknown adds a **required warning slot** (`ac_pf_convergence`, disposition
`warning`), stored as the evidence's hidden `required_warnings` and put first in the
receipt's `result_slots` under policy "5" (policy "1" plus warnings, nothing else), so
`request_complete` stays false; warnings count toward the twenty slots and a request
that would overflow them is refused (`calculations.required_warnings`). `lost-load/1` (`lost_load_calculations.py`,
opt-in) rebuilds one Load's or the network's unserved energy, peak, weighted shed
hours and VoLL cost from the solve's own VoLL-slack capture, which every solve
claim wipes and rewrites beside the input fingerprints. Monte Carlo LOLE (and
the EH study's per-year LOLE) stays withheld: no per-sample series is retained.
`bus-price/1`, `generator-emissions/1`, `network-emissions/1` and `curtailment/1`
(opt-in, `price_calculations.py`, `emissions_calculations.py`,
`curtailment_calculations.py`, sharing `profile_common.py`) check one bus's
time-weighted price, generator CO2 over the time-varying efficiency with the cap's
dual as −mu, and curtailment of generators with a time-varying availability. An AC
power flow leaves the LP outputs in place (owner decision PF-SAVE-1: the flow's
values live only in `ac_pf_results`), so every profile still reads the LP after one.
`branch-losses/1` (opt-in, `losses_calculations.py`, assistant-assurance 10 S1b) is the
exception: like the loading profiles it refuses once a power-flow record exists
(`ac_pf_present`). It reads the LP's Line and Transformer `loss` frames and `loads_t.p`
through `services/results/losses.py:_validity_rows`, before the route's zero-fill. A member
that is incomplete, absent or misaligned anywhere in the horizon gives no figure, and its
state is the slot's reason. The network totals and the share of demand need every member
complete, and the share uses `derived.NEAR_ZERO` as its denominator guard.
`capacity/1` (opt-in) reports one named-class component's `*_nom_opt` and its
change, and says when it was built to its bound; `storage-cycles/1` divides window
discharge (store weights) by energy capacity, sharing the StorageUnit profile's
per-snapshot bounds helper; cyclic units are checked against their bounds only.
`tests/test_profile_registry.py` keeps every metric name to one module.
`system-cost-breakdown/1` (opt-in, `system_cost_calculations.py`, assistant-assurance 10 R3)
gives capex, opex and their sum for the network or one carrier, as `/results/cost_breakdown`
books them, from the component tables alone. Every figure needs the hand basis (extendable
capex plus all opex) to reproduce `n.objective` within `RESIDUAL_TOLERANCE` × max(1, |objective|).
A scaled objective, an objective constant, PCS/STATCOM, reserve or commercial terms, a MIP or
an unmodelled cost attribute withholds every figure with its own reason. Whole horizon only.
`renewable-share/1` (opt-in, `renewable_share_calculations.py`, assistant-assurance 10 R4)
gives `/results/renewable_fraction`'s share in percent, with its non-renewable energy and the
electricity used, for the network and an exact window. Membership is `renewable_fraction.classify`
by name; the arithmetic is the profile's own. A class it does not read (source or conversion
Links, clusters, unattributed or injecting sources, slacks) or a slack the solve removed withholds
every figure. Two shares compare in percentage points (`percentage_point_delta/1`) only.

`link-flow/1` (opt-in, `link_flow_calculations.py`, assistant-assurance 09 S4) gives one named
two-port Link's net energy in at bus0 (Σ w·p0) and out at bus1 (−Σ w·p1), the conversion loss
(in − out), the peak |p0| and its loading of `p_nom_opt`, on the generator weights over an exact
window. It reads `links_t.efficiency` where the Link has that column (a NaN there is missing data,
never the static value) and checks p1 = −η·p0 within `FLOW_TOLERANCE`. A bus2+ port or an
inconsistent flow withholds every figure. Reverse flow through a lossy Link, or an efficiency above 1
(a heat pump's COP), withholds the loss alone. A missing or non-positive `p_nom_opt` withholds the
loading alone.

`store-dispatch/1` (opt-in, `store_dispatch_calculations.py`, assistant-assurance 09 S5) gives one
named Store's charged, discharged and net energy, standing loss, peak charging and discharging power,
the energy at the window's end and the peak fill of `e_nom_opt`, on the store weights over an exact
window. It follows PyPSA 1.1.2's balance e[t] = (1 − sl)^w·e[t−1] − w·p[t] (p > 0 discharges), reads
`stores_t.standing_loss`, `e_min_pu` and `e_max_pu` where the Store has those columns (a NaN there is
missing data), and starts the window from e[a−1], from e[last] for a cyclic Store, or from
`e_initial` with no standing loss for a non-cyclic one. A standing loss outside [0, 1), a broken
balance or an energy outside its bounds withholds every figure. A negative energy under a standing
loss withholds the loss alone; a missing or non-positive `e_nom_opt` withholds the fill alone and
skips the bound check. The fill is not clamped.

`energy-balance/1` (opt-in) gives the Energy flow tab's totals (generation, served,
unserved, storage change and the unsplit remainder of export, losses and conversion),
gated by a per-bus balance; the tab's Source -> Via -> Destination rows are its own
attribution and stay withheld. `site-import/1` (opt-in) gives the Load shape tab's
grid import, peak import and export as that tab measures them, and the weighted hours at
the grid_import Link's p_nom_opt x p_max_pu; the tab's heatmap, week and monthly views stay
unchecked. `investment-case/1` (opt-in) rebuilds the post-tax equity and project NPV and IRR
from the stored report's cash rows at the rates it records, with the engine's timing; an IRR
only for one sign change, and every figure must match the report's headline. The report's own
staleness key is read outside the network lock before and after the read.
`investment-lcoe/1` (opt-in) rebuilds the engine's nominal and real LCOE from the per-year
generation and value the report retains (reports stored before that read
`lcoe_inputs_not_retained`); payback, cover ratios and the solved PPA stay withheld.
`copt-screening/1` (opt-in) reconvolves the COPT's two-state fleet in plain numpy on the
1 MW grid (strict LOLP, the engine's 1e-12 snap, generator weights, horizon totals) against a
residual it recomputes; profiled, period-varying, folded or off-grid fleets are refused.
`grid-readiness/1` (opt-in) checks the grid-readiness scorecard as the route reads it: a row
is checked when it declares the code's rule for its id and its stored value, judged by that
rule against its stored limit, gives its verdict; boundary disagreements are withheld, and
unknown, non-scalar and categorical rows are named. Only the counts are facts; the harness
writes one line per row.
`time-to-power/1` (opt-in) recomputes a data-centre project's time to power
(`services/dc_time_to_power.py`) from its saved network's grid-import stages and its stored
`dc_load` spec: calendar months from `project_start` to the stated `connection_date`, else
to the first model period energised above 0 MW while a phase is in service, a partial month
rounded up. Grid-delivered power only; a staged date is exact unless the preceding period
was partly energised with load in service, then it is a window from that period. A missing
input withholds the fact with its reason, never 0.
A checked request may add `chart` (or end with "; chart <series>, ..."): `services/checked_charts.py`
draws only per-snapshot series the request's evidence holds (generator `p`; StorageUnit `p_store`,
`p_dispatch`, `state_of_charge`; bus `marginal_price`; branch `p0`, `p1`, and `loading` from the branch
profile's own `utilisation_series`), every value as stored, and binds the PNG to the answer's receipt
(`receipt.chart`: series slots, the not-drawn list, the evidence id). The evidence is re-checked at render
time, and `verify_chart` re-extracts the dataset from the evidence on every download.
The dataset also names each evidence slot (`metrics`: metric, disposition, and the fact's formula_id and
unit, or the reason when not answered) and its `warnings`, the receipt's limitation lines
(`calculations.slot_warnings`), both read from the sealed record only. A chart stored without both keys
verifies as before. Evidence from another project is refused (`other_project`) before anything is drawn
or written. Table exports, reports and download headers carry no checked fact (AA05-A46-SCOPE-1).
A profile's definition hash (`calculations.definition_hash`, AA-10 S7) covers each metric's label,
unit and formula_id in order and `RENDERER_VERSION`, not formula code: a formula change bumps its
formula_id. New scoped evidence stores it as a hidden identity key (`records.IDENTITY_KEYS`, so the
public evidence shape is unchanged), the answer record and a checked chart's manifest store it, and
a chart reports the hash it was drawn under (`not recorded` before S7). `GET /answers/{id}` and its
export add `definition_changed` (`records.definition_changed`), compared and never recomputed into
the record; absent when the answer recorded no hash.
The storage profile validates separate charging/discharging power and the complete
predecessor state chain before calculating exact-window energy, peaks and final
stored energy. It uses storage duration weights and refuses cyclic units,
nonzero inflow/spill. The separate storage-cost profile uses objective weights
for discharge and end-of-snapshot holding expenditure, and an explicit allocation
of the annual installed-power charge. It excludes charging-electricity purchases,
revenues, overnight/FOM derivations, nonlinear costs and other storage models.
Missing cost basis,
unsupported components and quantities receive unavailable slots. Software renders
exact checked values; a model cannot replace them with narrative or its own numbers.

Live sessions retain at most two distinct checked run references for bounded
repeat/window/comparison follow-ups. Material cost ambiguity prompts a software
question with no provider call; only successfully checked results seed context.
Project/generation/selection changes, rewind, expiration or missing context
require a fresh explicit scope. Historical repeats keep their retained run.
A freshly recreated session can recover the same bounded scope from a private
owned checkpoint tied to its latest native approved history record. Recovery
revalidates every retained reference and admits one new browser generation;
subsequent generation changes retain the ordinary refusal. Imported histories,
gaps, source drift, unavailable checkpoints and unmatched anchors cannot resume
scope. Strict admission revokes the old checkpoint before execution; rewind
revokes it before dropping messages. Existing live history reads do not replace
context. Default/shadow modes do not recover checked context.
Queued corrections resolve their own checked scope; the previous utterance's
explicit scope is never forwarded to silently discard new constraints.

Immutable retained evidence and exact same-basis comparison IDs support replay
without rerunning a model. Optional qualitative interpretations need one bounded
read-only review; quantitative prose is withheld before review. The reviewer
admits a verdict only when provider usage includes nonnegative integer
`input_tokens` and `output_tokens`. An omitted count is not zero, and
cache-only usage cannot authorize an interpretation. Counts that are present
and valid are charged before an incomplete receipt is withheld
(`withheld_usage`). Withholding keeps the deterministic checked facts and
does not repair the draft or start a second review. The separately
opt-in effect adapter requires an exact confirmed static-input update contract,
durable ID reservation and independent input read-back. Live/uncertain writes
never silently retry. Supported navigation stays submitted until an issued,
current browser ACK arrives. Legacy version-1 ACKs certify a mounted view only.
Version-2 load-flow ACKs additionally require fetched/rendered matching source
binding and a current raw-data/input read-back; neither grants domain approval.
Site 3D (SC-07 S5b) is the one canvas view with an ACK: exactly
`{panel_id: "map", canvas_view: "site"}` and no other key, target
`{panel_id: "map", canvas_view: "site"}`. It is version 1: it certifies that
Site 3D is mounted, not which Site, scene revision or content it shows (its
`input_sha256` is the network fingerprint), and with no network open none is issued.
Authenticated JSON/ZIP exports and the
evidence card consume the same answer/receipt; existing PNG integrity is separate.

Profile rollback, effect rollback and bounded shadow observations live in the
shared harness. No new stream vocabulary or provider-specific guard path is used.
The actor-owned record store uses bounded cross-process transactions, but the live
project runtime still supports one application worker. These checks do not certify
all engineering domains, arbitrary request completeness or independent expert
approval. Unmapped strict tools fail closed: a checked turn runs only
`assurance.CHECKED_TOOLS`, and `tests/test_checked_results_dispositions.py` proves
every other catalogue tool is refused before its handler runs. Each result view
declares `checked_profiles` and a `checked_gap` (`services/result_views.py`; plan in
`.scratch/checked-results/audit.md`). Deployment remains opt-in. Read the
[implemented API and settings](../../../.scratch/assistant-assurance/harness-contracts.md),
[implementation boundary](../../../.scratch/assistant-assurance/implementation-status.md)
and [reliability design](../../../.scratch/assistant-assurance/reliability-contract.md)
before extending adapters.

### Existing workflow controls

Read-tier tools exist only for the harness (catalogue banner "Harness"):
`ask_user` (a Choice card; the pick is the next user message, the turn does
not block; optional `multi_select`, a Markdown `detail`, and `intent`
`choice` or `plan_review`), `use_skill` (a skill's body on demand), `start_workflow`,
`advance_workflow`, `end_workflow` (the session's `{id, step}`; the current
step's body rides each turn as per-turn user content, after the context
block and outside the untrusted fence), `read_result` (pages a result that
was too large to show whole: `spill.py` keeps it under the app-data dir per
owner and session and gives the model a preview and a locator; never in a
checked turn, never for a tool with its own `offset`/`page`/`cursor`, whose
cut names that argument instead; a control tool, so every toolset view and
the OpenAI tool selection keep it). `use_toolset` changes the session's
catalogue view for the next model request, including within the same turn.
`set_goal`, `pause_goal`, `complete_goal` (issue 17) keep a goal with a round
budget on the session (default 5, ceiling 20); after a turn, `run_turn` runs
the next round itself on the same stream, as the user message `Continue toward
the goal (round n of N).` admitted through utterance admission (a queued
correction goes first). It stops when the turn showed a Choice card (the
user's answer is the next turn, then rounds go on), a declined or lapsed card
(paused), an error, a budget refusal, a task step needing review, a changed
admission generation or a checked turn (blocked), or when the rounds are used
up (paused). Only a person resumes, at `POST /api/chat/{id}/goal`, with fresh
rounds. `goal_state` frames carry it to the panel's goal strip, before the
`error` or `session_done` that closes the stream; the event log has
`goal/set`, `goal/round` and `goal/phase`.
These controls do not change project access or confirmation rules.

The workflow helpers in `services/workflow_tools.py` reuse existing services:
`project_readiness` checks prerequisites; `wait_for_job` waits locally for an
authorized queue job for at most 25 seconds and emits existing progress frames;
`get_study_evidence` returns bounded, filtered evidence and software-computed
counts before paging/status filtering, cached by project/run/config/source
fingerprints. Stale or active study results are unavailable. Source freshness
uses file timestamps and saved config, not a scientific validity certificate.
Simulation mode reads saved results and optional baseline comparisons.
Wide study rows are explicitly clipped, retaining counts and page cursors;
simulation comparisons expose saved headline deltas, with detailed tables
available through existing result tools.

`run_sensitivity_sweep` is execution-tier: one normal confirmation authorizes
1–4 new scenarios and their queued solves. It preflights all typed component
changes on isolated contexts, preserves the baseline and active binding, and
reuses solved cases only with matching provenance and canonical model inputs.
PyPSA's deterministic slack-control assignment is normalized in the fingerprint;
solver outputs are excluded. It refuses dirty/conflicting cases, rechecks saved
baseline files before writes, and reports partial failures without deleting work.
Investment-period weights participate in reuse checks; active case jobs are
returned through queue deduplication rather than reported as completed reuse.
It changes static parameters; existing time-series overrides remain in force.
Large preparations remain subject to the standard per-tool execution deadline.
The `project-refinement` skill teaches the whole sequence on demand.

All five workflow tools use the shared catalogue and dispatcher. They are
available to any tool-capable agent using this harness: Claude through the
Anthropic adapter, or a configured remote/local model through the compatible
adapter. A new agent adapter implements `protocol.LLMProvider`; it receives
the same neutral tool schemas and returns neutral tool-call events to the
existing turn loop. The tool handlers do not construct model clients. Toolset
views belong to each chat session, so one agent's selection does not change
another agent's view. Project eligibility, authentication, confirmations and
dispatch allowlists apply on every provider.

`tests/test_workflow_provider_parity.py` exercises all five tools through the
real Anthropic SDK adapter and compatible remote/local adapters with mocked
HTTP streams, real project/queue handlers and HiGHS solves. It checks streamed
arguments, tool-result IDs, continuation, confirmation denial and independent
session views without API credentials or spending. These transport tests do
not certify that an arbitrary endpoint/model supports tool calling.

### Single network experiment advancement

`advance_experiment` arms one prepared case and offers an ordinary call; it does
not execute it. The confirmed sensitivity/queue handler is wrapped by
`experiment_execution.py` with an owner/project/input-bound durable reservation,
attempt/time caps and no automatic resubmission. `refresh_experiment` requires
terminal job success, exact saved/solver input identities and intact run evidence
before returning the recorded objective. `cancel_experiment` stops advancement,
not jobs. Explicit case activation and native evidence export remain ordinary
tools. Strict checked policy stays unchanged. See the
[case contract](../../../.scratch/live-voice/experiment-case-advancement.md).

## Splitting the loop

`loop.py` is one module on purpose for now. The suite patches 27 of its
names (`CONFIRMATION_TTL_SECONDS` eighteen times, the retry delays, the
rate and session caps, `ROTATE_BYTES`, `AUTO_APPROVE_TIERS`, a few
functions) through `chat_service.<name>`, and a function that moves to
another module stops reading the patched name. So a further extraction
follows one rule: **a tunable moves together with every reader, and the
tests that patch it move their target to the new module in the same
commit**, with the frame-recording gate
(`tests/test_chat_turn_frame_contract.py`, re-recorded only by
`tests/record_chat_turn_frames.py`) unchanged. Done so far: `sse`, `fence`, `results`, `history`, `metrics`, `ratelimit`,
`session`, `confirm`, `providers/wiring`, `stub`, `budget`, `compose`, `solver_bridge`. Nine tunables have moved with their readers
(`MOVED_TUNABLES` in the layout test lists them with their homes); a
reader that stays in the loop goes through the home's attribute
(`harness_session.CONFIRMATION_TTL_SECONDS`), the loop forwards every
moved tunable through `__getattr__` so a read via the alias is live, and
three tripwires hold it: no test patches a moved tunable through the alias,
the forwarded set equals the moved set, and the loop has no bare read of
one. The same rule covers a patched FUNCTION whose readers move
(`_build_anthropic_client`, intercepted by three tests, is forwarded and
patched on `providers/wiring`; `_profile_awareness_block` and `_skills_block`
on `compose`; `_neutralise_untrusted_delimiters`, whose readers all left the
loop, on `fence`, and every reader goes through `harness_fence.`). Still in
`loop.py`: the turn body itself — `run_turn`, `_run_turn_body`, the stream
seam, `_build_user_content`, tool dispatch and the real tool call (which reads
the budget through `harness_budget.<NAME>`).

## Measuring parity

`python pypsa-gui/backend/smoke/assistant_inventory.py --check` (from the repository
root) builds the source capability inventory in memory. It needs only the Python
standard library and runs in CI on catalogue/toolset/results-tab/panel changes.
It verifies shared navigation schema parity and source metadata, not
behavioral/tool/GUI parameter completion.

Adding a tool needs no regeneration (RETRO-COST-1), so two PRs that add tools
merge in either order. The inventory, route parity
(`smoke/assistant_route_parity.py`) and control matrix
(`smoke/assistant_control_matrix.py`) are built in memory by their `--check`s and
are not committed; `--write` saves a copy under `.scratch/live-voice/` (git
ignores it) for reading. New entries in a shared list go in a new fragment file
per PR, never a new row in the shared file (RETRO-COST-1, RETRO-FRAG-1): error
kinds in `pypsa-gui/tool-error-kinds.d/`, route-parity declarations in
`smoke/assistant_route_parity_declarations.d/`, a write route's or tool's lock
decision in `tests/write_surface_lock_policy.d/`, a route's chat disposition in
`tests/route_chat_disposition.d/`, a feature chat cannot do (and its refusal
goals) in `services/not_via_chat.d/`, a tool's LC-06 family, variant or evidence
in `smoke/family_manifest.d/`, and a results route's golden surfaces in
`tests/golden_route_surfaces.d/`. Each folder's README has the format.
`smoke/json_fragments.py` merges them after the Python rows and fails on a key
defined twice, so a fragment adds rows and never overrides one; every check
(stale or unknown route, unknown tool, ceilings) runs on the merged table. A declaration or
`KNOWN_GAPS` row whose route a tool now serves stays in place and passes as stale;
the coordinator's sweep deletes it (`smoke/prune_stale_declarations.py`). A new
tool is a new fragment pair (contract item 2), never a block appended to TOOLS or
to chat_tools: unspliced fragments are appended after the monolith in `ORDER`
(the day the tool was added, then a counter), so existing tools keep their
selection tie-breaks, which `wiring._bounded_tools` resolves toward the earlier
index. Two PRs that pick the same ORDER fail the import on the trial merge; the
later one takes the next counter. A family moved out of the monolith is spliced
back at its old place in TOOLS (`_FRAGMENTS.splice("<stem>")`), TOOL_ROUTES
(`**_FRAGMENTS.splice_routes("<stem>")`) and DISPATCHERS
(`**_DISPATCH_FRAGMENTS.splice("<stem>")`), and declares no ORDER;
the move PR shows `smoke/tool_registry_digest.py` equal on master and the branch.
The assistant can navigate all current Results tabs and panel targets, including
adequacy/FMEA, workspace/settings/GridSpine/reports/campus electrical. Invalid
navigation IDs/types are refused by the shared handler before a UI event emits.
It also sets the canvas snapshot (refusing one not on the time axis), opens a
component's Edit form with `open_editor` at read tier without saving, and switches
to every canvas view. `ui_open_panel` with `guided_step` opens one Guided card, and with `panel_section` scrolls the
grid connection, grid study, grid study results or GridSpine panel to one section.

Official OpenAI requests offer at most 128 tools per turn. Wiring selects from
the eligible registry using always-available controls, pending plan tools,
discovered tools, explicit names, the curated intent map, recent calls, and
query terms, in that rank order, then retains catalogue order for prefix caching.
The intent map (`_SELECTION_INTENTS` in `providers/wiring.py`) offers fixed read
tools for a query word such as "sense" or "plausible", so no description text
elsewhere in the catalogue can crowd them out. The
exact selected set supplies the dispatch allowlist; `session_init.tool_count`
describes the first request. After a toolset switch or intentional project
rebinding the next request receives the refreshed catalogue and allowlist;
tools issued in the earlier batch are still checked against that batch's offer.
Controls retain priority even if a query explicitly names more than 128 tools.
Anthropic and other compatible endpoints keep their eligible catalogues, with
the same optional provider-neutral toolset views.

A goal-mode `find_capabilities` call replaces the session's discovered-tool selection hints with its returned names. Those hints rank below controls and pending plan tools but above explicit names, recent calls and query matches, so the next request (including in the same turn) offers the found tools. The current toolset and project eligibility still filter them; discovery grants no authority and does not change confirmation or dispatch checks.

GridSpine studies bind a networkless backend project context on activation;
the session pointer survives cold resolution. Tool selection reads that active
context, so the study tools follow the project shown in the browser. A study
needs its registered config; ordinary projects still need their saved network.

The opt-in paid suites and coverage levels are documented in
`docs/superpowers/plans/2026-10-09-openai-comprehensive-tests.md`. Reuse a ledger
within the same test plan to resume completed cases without duplicate spend.
It is a run checkpoint, not a persistent substitute for regression tests after
changing their schemas, prompts, fixtures or relevant implementation.

`backend/smoke/run_chat_smoke.py --workflow --profile <id>` drives the same
battery (start menu, a single-pick and a multi-select Choice card, a
workflow started and ended, one reasoning prompt) on any profile and prints each turn's usage, with the same
meaning on every wire, and whether it showed reasoning;
`docs/superpowers/runbooks/harness-parity-probe.md` has the recipe and the
runs. Run it on every wire you can reach before calling a harness
change done.

## Adding a workflow

Create `workflows/<id>.md`:

```markdown
---
id: <id>                 # equals the file stem
title: <menu label>
intent: <one sentence shown as the chip tooltip and to the model>
when: [unbound | expert | guided]
order: <menu position>
status: active | planned  # planned = validated but never offered
preamble_when: [guided]   # optional: contexts the preamble applies to (default: `when`)
opening_request: <the message the chip sends>
steps:
  - id: <step>
    title: <step title>
    done_when: <checkable completion criterion>
---
<optional preamble: rules that hold for every step>

## Step: <step>
<what the assistant does on this step; name tools in backticks>
```

Rules: tool names go in backticks and component attributes in bold (the
test reads every backticked snake_case word as a tool claim); every step in
the front matter has a `## Step:` section and vice
versa; every backticked tool name in an `active` workflow exists in the
catalogue (the test checks). Write the step for the assistant: what to
call, what to say, what to ask with `ask_user`, and the completion
criterion. Keep the user's confirmation on every write or run.

## Adding a skill

Create `skills/<name>/SKILL.md` with `name` (equals the folder) and
`description` (when to load it) front matter, then the procedure. The
description is what the model sees in its catalogue; it decides when the
skill is loaded, so front-load the trigger. The same layout as
`.claude/skills/`, so a procedure can be copied between the developer
agents and the app.

Two optional flags, both default `true`: `model_invocable: false` keeps a
skill out of the prompt's catalogue and out of `use_skill`;
`user_invocable: false` keeps it out of `GET /api/chat/skills`, the listing
for a future `/skill` command in the panel.

A user can add their own skill to `<app data>/skills/<name>/SKILL.md` (the
same layout) and pick it up with `POST /api/chat/skills/reload` or a
restart. A user skill that is malformed, or named like a package skill, is
refused with a logged reason and shown under `refused` in the listing; it
never breaks the package skills. The listing shows each skill's provenance
(`package` or `user`); the prompt never does. User skills are not part of
`find_capabilities`' tool index.

## What consumes this today, and what will

| Part | Consumed by (today) | Wired by |
|---|---|---|
| `protocol` | `services/chat_service.run_turn`, `services/reports/generator.py`, `providers/*` | — |
| `prompts` | `services/chat_service._build_system_prompt` (the constants are loaded from here) | — |
| `providers` | `chat_service._provider_for_profile`, the connection test in `routers/chat.py` | — |
| `catalogue` | `chat_service._tools_payload`, `chat_tools`, the schema tests, the smoke scripts | — |
| `events` | the tripwire test; `choice_request` is what `ask_user` emits, `workflow_state` what the workflow tools emit | — |
| `workflows` | `GET /api/chat/workflows` (the start menu the panel renders), the `start_workflow` / `advance_workflow` / `end_workflow` tools, `chat_service._workflow_addendum` (the per-turn step), `_guided_mode_addendum` (the `hub-design` preamble) | — |
| `skills` | `chat_service._skills_block` (the catalogue in the tools-on prompt), the `use_skill` tool | — |
| `memory_recall` | `_build_system_prompt(memory=...)` and the per-turn user content in `run_turn`; the `propose_memory` / `recall_memory` tools (`services/memory_tools.py`) | `services/memory_store.py`, `confirm.ALWAYS_CARD_TOOLS` |

### Assistant memory (assistant-memory plan, slice 02a)

- **Standing block**: `memory_recall.standing_block(session, turn_ctx, include_tools)`, passed as
  `_build_system_prompt(memory=...)` and placed right after the skill catalogue in both modes. It is
  cached on the session under (owner, org, bound project's org, project kind, user revision, org
  revision, include_tools) and ranked on a per-session snapshot of the counters, so it changes only
  when memory does (plan §9 M5). An empty block adds nothing, so the default prompt bytes are
  unchanged.
- **Turn block**: `memory_recall.turn_block(...)`, appended to the ui-context slot and logged as the
  `memory` context event: items whose concept keys meet `memory_store.concepts_for(ui_context)` and
  that the standing block does not carry. It builds the (cached) standing block first, so a chat's
  first turn never lists an item twice. Each block's text, tools hint included, stays within its cap.
- Item text is always inside one `fence.fenced(...)`; the one hint naming the two tools is added only
  when tools are offered. A runner or agent-stage turn (`session.task_id` or `session.stage_tools`)
  gets neither block and neither tool (M3).
- `propose_memory` is in `confirm.ALWAYS_CARD_TOOLS`: no auto-approve tier, saved rule, task or run
  envelope admits it (M4). `memory_tools.precheck` runs before its card (validation, one card per
  turn and three per chat, a dismissal younger than 30 days); a precheck that cannot run refuses
  closed with `memory_check_unavailable`. A `lesson` saved from a bound project takes that project's
  org, so a lesson saved in another org's shared project recalls only there and cannot be suggested
  to the user's own org; `preference` and `chart_spec` items keep the user's own org (M1).

## Durable assistant tasks and file delivery

Dictation is independent of the turn loop and chat profiles. Authenticated
`/api/dictation/config` and `/api/dictation/transcribe` accept temporary recorded
audio through ordinary session/CSRF checks; the isolated `providers/transcription`
adapter reads a server-managed credential at call time. The neutral validation
service bounds bytes, language/glossary inputs, concurrency and per-user attempts.
No audio, glossary or project context enters tool dispatch or chat history.
Only the user's reviewed insertion enters the composer, then the normal chat
provider receives it. Browser dictation remains an explicit fallback. See
`docs/superpowers/plans/2026-10-10-multilingual-dictation.md` and the results
assessment for the automated, real-browser and live-API validation boundaries.

Continuous speech (live-voice 01) keeps every vendor behind the protocols in
`providers/live_media.py`: `livekit_media` (rooms and HS256 grants over the
LiveKit Twirp API; the browser gets one room-scoped microphone grant, at most
15 min; a failed start deletes its room), `deepgram_stt` (one streaming socket
per stream, pinned model and language, numerals as digits, actual usage) and
`openai_tts` (pinned model and voice, refused from its retirement date, never
swapped). `hosted_speech` reads their configuration from the environment at
call time, and `main` installs the LiveKit transport into `services/live_speech`
only when `PYPSA_GUI_LIVE_SPEECH=1`. Its `probe_gate` keeps the paid probe
(`smoke/live_voice_probe.py`) closed with typed refusals until keys, pinned
models and an owner-approved budget within the plan's $0.10 per 60 s ceiling are
set; `sanitize` strips keys, tokens and JWTs from the evidence.

`find_capabilities(goal)` searches the shared catalogue and explains required
arguments, safety, project eligibility and reduced-toolset visibility.
Discovery is advisory: dispatch still checks the exact catalogue offered to
that model request. Metadata searches cache the catalogue index; normal tool
selection keeps original catalogue order for prefix reuse.

Goal-mode discovery can also carry matching `not_via_chat` entries (title,
disposition, reason, page, panel) from `services/not_via_chat.py`. They are
advisory, never offered, dispatched or added to `discovered_tools`, and use
only space left by tools under the 3800-character budget. Guidance may therefore
be absent; native access checks still enforce permissions. Provider names alone
do not imply secret editing, and pausing a plan/goal is distinct from pausing
the instance queue. `tests/test_route_chat_disposition.py` assigns every live
method/path exactly one chat disposition; service coverage does not promise
identical tool arguments, output size or access policy.

`start_experiment` persists bounded version-2 plans without executing cases.
`prepare_experiment` checks current static network targets, schema units/ranges,
private candidate validity and authorized baseline evidence, then stores an exact
input preflight digest. Corrupt checkpoints and changed-payload request retries
refuse. Legacy plans remain readable; unsupported domains stay persistence-only.
Preparation is not execution approval: `execution_available` remains false and
Guided write confirmation still applies. See the
[prerequisite contract](../../../.scratch/live-voice/experiment-prerequisites.md).

`start_task(title, steps, request_id)` persists an owner/project-scoped plan
with 1–12 ordinary calls (1–24 with a study brief, below). Create/activate/import a project first: rebinding
and task-control tools cannot be steps. `list_tasks`, `get_task` and
`resume_task` discover and recover plans across chat sessions and providers.
`resume_task` returns the next exact call; it does not execute hidden actions.
The normal dispatch seam reserves and checkpoints matching calls. Completed
steps are retained, and `$earlier_step.path` references resolve their results.
Defaults compare canonically. Each step's arguments are limited to 1800
characters; large results should be referenced through existing file/result
IDs. Task views stay within the ordinary result budget.

A denied confirmation leaves a step pending. An interrupted effectful call
requires review; native exports count as effectful despite their legacy read
tier. Each step can be retried at most twice; `resolve_task_step` requires
ordinary destructive confirmation to record verified completion or an explicit
retry; completion comes from native evidence only (LC-23 SC-12, below), never from the caller's `result`. Reconciliation refuses a
still-running originating session or detached timeout worker. `cancel_task`
stops future task steps and retains checkpoints; it never aborts a queued job.
Tasks live in the authorized project directory, are atomically replaced,
and recheck project access/account status/owner on every operation.

`inspect_import` samples CSV/Excel columns, missing values and time axes.
Units and mappings are not guessed. `import_uploaded_network` reads native
network files by upload ID and invokes the existing NC/CSV/Excel/MATPOWER
importers through normal destructive confirmation and project rebinding.
Native binary files are tool-accessible attachments, represented as metadata.

The Excel input workbook (excel-input-workbook issue 06, IMPORT-FLOW-1,
`services/workbook_chat.py`): `get_input_workbook` offers the blank template or
a readable project's workbook as last saved as a browser download (no bytes in
context, nothing written; the panel's `WorkbookDownloadCard` fetches it).
`preview_input_workbook(file_id)` runs `POST /api/workbook/preview` on a chat
upload and writes nothing. `import_input_workbook(file_id, expected_sha256,
name?)` is destructive-tier, so it is carded in Expert and Guided; its
confirmation carries `workbook_card` (`harness/workbook_card.py`), the preview
of the same bytes, and a hash that is not the preview's refuses
(`import_file_changed`) before any card. The import route creates a NEW project
only (a taken name refuses), re-checks the hash, and leaves it closed.

`preview_project_changes` validates typed engineering inputs on an isolated
copy and stores an owner/project-bound preview. `apply_project_changes`
requires normal execution confirmation, unchanged inputs, an idle project,
and the existing foreign-lock/study/undo gates. It commits a validated private
candidate, retains unsaved work, and refuses interrupted application replay.
LC-16: one preview spans several assets of the eight component classes, each
change an `attribute` that `get_component_schema` types as a number or
boolean in its stored unit; derived, read-only, negative and non-finite values
refuse, and one missing name refuses everything (`change_component_missing`,
naming it and up to five existing names). The rows come from the native bulk
handler on a copy (`edit_card._sandbox_rows`), and a number column the asset
never set is created there, as a single edit does. `apply_project_changes` is
an edit card (`parameter_edit`) whose `binding` is `{preview_id,
review_sha256}`; the loop refuses `invalid_preview` when the approved card's
binding is not the record the handler applies. Records are version 2 (with
`rows`); older records fail closed. One apply is one `undo_last` step.
A change may give `select` (`carrier`, `bus` — any `bus*` port — and/or
`all: true`, inactive members included) instead of `names`, and `operation
{scale: f}` (0 < f ≤ 1000) instead of `value`; `_resolve_changes` resolves
both on the server into per-name absolute changes before the ordinary checks,
so the record stores resolved rows and the input fingerprint refuses an apply
after a member was added or removed. Refusals, all before any record:
`change_selection_empty`, `invalid_change_selector`, `invalid_change_value`
(non-whole integer, unset old value, per-unit share scaled above 1 except Link
efficiencies) and `change_series_shadowed` (a member's field has a time
series; absolute rows too). The record keeps `sets` for the card.
Previews are limited to a complete review of at most 20 values fitting a
3800-character card; larger changes must be split. Legacy/clipped records need
a new preview. The card renders an old/new/unit table on both surfaces and
disables approval when its review is incomplete. A server-only execution context
binds the reviewed record's digest to the handler. The handler rechecks the
record, source fingerprint and independently reconstructed diff under the
network lock before committing; a consistent replacement checksum cannot
substitute for the approved record. Checksums detect drift, not storage trust
or domain correctness. Other effect families retain their existing cards;
their exact-preview adapters remain separate work. See
`.scratch/chat-companion/issues/06b-bound-confirmations.md`.
Candidate preparation also reads each assigned native scalar back as a Python
value and refuses rounding or overflow before a preview is saved. A finite JSON
integer is not necessarily exactly representable in a native floating-point
field; representable large values remain supported.
Topology operations remain the existing CRUD/batch tools.

`create_chart` renders bounded numeric input/result data as PNG. Result
charts require aligned dispatch and matching solve-input provenance;
parameter edits invalidate the fingerprint even when component axes match.
The solve service records that provenance under the existing solve lock and
netCDF preserves it. Older imported solved files need a new solve before
result charting. A selection mixing assets with and without a series for the
attribute refuses `chart_data_partial`, so a static value a series overrides
is never drawn (AA-05 S1). A non-finite value refuses with the asset and
first snapshot named. The manifest's `scope` and `solve_stamp` (the solve's
input/exact fingerprints; null for input charts) are verified on download:
both absent reads as `legacy`, a wrong value refuses, and a result chart from
another solve refuses; the same solve with inputs edited since reads
`solve_stale` and an unloaded project reads `solve_not_rechecked`, never
`current`. The download sends the status as `X-Chart-Scope` and a delivery
manifest names each chart's `scope_status`. An integrity failure (bytes,
dataset, sidecar, manifest, project or labels) writes a quarantine marker
`assistant_artifacts/quarantine/<file_id>.json` under `durable.file_lock`;
it is never cleared, so restored bytes or a repaired sidecar stay refused and
only a new file_id passes (AA-05 S2); `create_chart` refuses an identical
redraw with `artifact_quarantined` before writing anything. IO errors and stale or unrechecked
solves write no marker, and an unreadable marker refuses. Scoped manifests
also check the render spec's labels against the dataset; legacy manifests
verify as before. A delivery whose scoped charts do not share one solve stamp
(or, for input charts, one input fingerprint), or that mixes legacy and
scoped charts, refuses `delivery_mixed_runs`; each checked chart's item keeps
its `evidence_status` and, when expired or missing, its `evidence_note`.
`import_uploaded_network` stamps `network.meta["assistant_import"]` with a fresh
server-minted id and drops any `assistant_validated_*` key the file carries; the
network reads `input_assertion` until `validate_network` passes, which records
the import id, sha256 and exact input fingerprint in the app-data store
(`assistant_import_validations/`), never in the network. `import_status` reads
`validated` only while all three still match, and charts and table exports drawn
from an imported network seal the status they were drawn with (AA-05 S3).
`inspect_import` names the CSV delimiter as `comma (not detected)` and infers no
units or mapping. `export_to_csv` and `export_to_excel` seal the table as the
file holds it (Excel numbers to 16 significant digits) after re-parsing the
bytes, or refuse `table_round_trip_failed`; download and delivery re-parse it
again, quarantining on a seal or byte mismatch and refusing without a marker on
parser drift. Private cloning skips the native solver model without
changing the live model. `build_delivery` bundles selected authorized
artifacts and a content-hash/provenance manifest within the 25 MB limit.
All existing agent exports now include authenticated download metadata.

The assistant's report tools (`generate_report`, `regenerate_report_section`)
run the report job strict (AA-05 S4a). The switch is an in-process context
variable, `services.reports.report_job.assistant_strict`, set around the route
call. No query, body or form field of the human Reports routes reaches it, so
those routes keep flagging numbers as before. A strict job withholds each
statement the number audit cannot check, and an audit that fails withholds
too. A `gap` callout stands in its place, giving only the count of numbers
and pointing to the "Numbers to check" appendix. The appendix (docx, the PDF's
docx, the tagged template's `unverified`, `get_report`'s `audit.withheld`)
lists the values marked withheld.

A strict report carries no charts. The charts a person saved from Results
(`reports/_charts/`, `services/reports/chart_snapshots.py`) are added only to
a human report; `create_evidence_report` and `generate_report` run strict, so
their reports leave the "Charts from Results" section out, and a saved chart's
text never reaches an admitted fact or a draft prompt. The saving routes
(`POST` and `DELETE .../report-charts`) are human-only (`not_via_chat`), and
`reports/_charts` is not a "report" effect in the trajectory evaluation.

A strict job and the assistant's `export_report_docx` and `export_report_pdf`
check that every required disclosure of the version they start from is still
there. A lost one fails the job, or refuses the export, with
`report_disclosure_missing` (409), and nothing is saved. A later human
regenerate of a section rewrites it non-strict and drops its placeholders.
The assistant's report exports are sealed (AA-05 S4b): after the disclosure
check and the quarantine check, the file is published with a `report_export`
manifest naming the stored version by its file's hash, each figure and the
template by their bytes, the disclosures and the withheld placeholders. A
download or delivery re-checks it. A seal or byte mismatch quarantines; a
source still stored but changed refuses with `report_version_changed`; a
source since deleted is served with `source_status` (`version_missing`,
`figure_missing`, `template_missing`) and a note. Exports from the Reports
page carry no manifest.
A summary declaration (AA-05 Y1–Y7; `generate_report`'s `summaries`, the route
body's `summaries`, stage 7's optional `run_report.start(summaries=...)`) is
stored on the section as `summarises`. In a strict job,
`report_job.admitted_facts` then also admits the evidence payload facts of each
listed section: one level only, and never their prose. The summary's note names
those sections, and the sealed manifest's `dataset.summaries` records them. An
id the report does not have refuses with `summary_section_unknown` (400). A
non-strict job stores the declaration but writes the same output.
The frontend renders task progress, ordinary resume/cancel requests and safe
file links from existing `tool_result` frames; no new stream vocabulary or
provider-specific handlers are introduced.

A terminal failed/aborted job leaves its wait step incomplete. Explicit failure
payloads are not counted as successful steps, and partial writes require
review. Verified failed/uncertain steps may be explicitly reconciled through
the normal confirmation gate. Interactive `ask_user` answers are user messages,
so choice requests run outside durable action steps. Preview application
confirmation includes the immutable old/new/unit diff while the actual handler
still receives only its catalogue arguments; chat renders the preview table,
or, when the confirmation carries a complete edit card, the card alone.

### Plan jobs and continuation (LC-05, LC-12)

A plan runs in order. Before any card, `assistant_tasks.admit` refuses a call
that matches a later pending step (`task_step_out_of_order`) or the step
waiting on its job (`task_step_waiting`); other calls pass. An edit step
completes only when its `_edit_receipt` is `verified`, otherwise it is
`uncertain`. An edit card refuses a negative rating (`s_nom`, `p_nom`,
`e_nom` and their `_min`/`_max`) as `invalid_edit_value`.

A `run_simulation`/`run_ac_pf_stage` step is `waiting` on its `fg:` job, the
plan `waiting_job`, durably in the task file. Its own thread
(`continuation.follow_job`, not the session's progress monitor, which stops
when the chat closes) follows the job and settles the step from that job's own
record, never from live state, and without the network lock: `completed` only
when the job's identity-bound native status is `completed` before and after its
run manifest is published and the manifest carries its objective and input
fingerprint, and that fingerprint is the one the solve recorded under its lock
(the step keeps `run_id`, `objective` and `fingerprint`, so a later step can
reference `$run.run_id`); `publish_foreground_run` records the solve's own
fingerprint, and when an edit queued on the lock already landed it warns
`inputs_changed_before_publish` and captures no load-flow section; `failed` for failed, aborted or unknown
(including a job bound to no new worker); `uncertain` when it completed but its
record cannot be verified, or this process never registered it (a restart). The
turn waits up to `continuation.GRACE_SECONDS` (10 s): a quick solve settles and
the plan goes on in the same turn, with no separate continuation; a longer one
releases the turn like an ordinary foreground solve. Nothing re-runs by itself;
`resolve_task_step` stays the only reconciliation. A start or contradictory
still-running receipt without a job still cannot complete a step.

When the job ends, one continuation is due to the session that started it
(`continuation.py`). `GET /api/chat/{session_id}/continuations` lists them;
`/stream` with `continuation_job_id` (no message, attachments, script or
checked fields) claims one, at most once per job, and runs an ordinary turn
whose user message the harness writes: `job <id> finished: <status> (plan:
<title>)`, plus, for a failed job, LC-19's one-line triage rule
(`run_lifecycle.continuation_note`). None is due after `cancel_task` or a user abort, and none for
another session or project. The continuation approves nothing: every card in
that turn still needs its click. `POST /api/chat/{session_id}/continuations/
{job_id}/dismiss` ("Stop waiting") withdraws it; the job runs on.

The chat panel (`hooks/usePlanContinuation.ts`) checks the listing every 3 s
while a task card waits on a job, and every 15 s otherwise, so a reopened chat
still gets it. It sends at most once per job and holds a due continuation while
a turn streams, the composer has text, or a card or Choice waits for an answer;
the card then offers "Continue now". The transcript shows a muted marker ("The
solve finished · continuing"), never a user bubble and never the job id, also
when the history is replayed. `get_task` names the plan's verified edits in
`changes`, and the OpenAI tool selection favours every tool the plan still
has to run.

### Stale result reads (LC-12)

A parameter-only edit keeps the dispatch axes aligned, so `dispatch_status`'s
`state` can still say `fresh`. `dispatch_status` and every dict answer of
`get_results` therefore also carry `workflow_tools.solve_freshness()`:
`inputs_changed_since_solve` compares both recorded solve fingerprints with
the current inputs (`null` when no solve recorded them), and `results_current`
is Check answers' own guard (`calculations.solve_matches_inputs`), so the reads
never disagree with it, also after an AC power flow. `get_results` adds a
`freshness_note`: stale when the inputs changed, not current when the guard
fails for another reason.

### Study brief (LC-23)

Owner decisions AI-567b and COP-1; design in
`.scratch/live-copilot/issues/23-study-copilot.md`. The user states a goal,
the model drafts a decision study brief and shows it on a plan-review Choice
card; on approval it calls `start_task(..., brief=)`. The brief is the plan's
label, not a second system: `objective` (≤ 240 chars), `cards` (≤ 6 of
`assistant_tasks.CARDS`), `cases` (≤ 8 names) and `phases`, which split the
step ids in step order, one declared card each (`invalid_brief` otherwise).
A plan with a brief admits 1–24 steps and 32 000 chars (plain plans keep
12 and 16 000); the excluded tools are unchanged. Such a task file is
version 2; version-1 files are read and saved as they are. Approving the
brief grants nothing: every write or run step keeps its own card.

- **View.** `get_task` condenses a brief to its objective, cards, case names,
  the current phase (`phase`, `phases` counts) and that phase's steps. Every
  step names its server-derived `limit` (`args_chars`, `result_chars` = the
  model-facing result cap, `wait`); resolved arguments over the limit are
  refused before dispatch (`task_reference_too_large`).
- **Card pause (COP-1).** When a step completes and the next step belongs to
  another card, the task is `paused_at_card` (`paused_at_card` names the
  card). `admit`/`begin_step` refuse the next step (`task_paused_at_card`),
  and `resume_task` refuses too (`task_pause_needs_user`). Only the user's
  "Continue to <card>" clears it: `/stream` with `continue_task_id` (no
  message, attachments or checked fields) calls
  `assistant_tasks.continue_at_card`, and the harness writes the turn's
  message. A refused continue is `plan_continue_unavailable`. Reads inside a
  card run without stopping.
- **Freshness (SC-11).** The task keeps the input fingerprint
  (`workflow_tools._network_input_fingerprint`) the brief was approved on;
  each completed effectful step replaces it with the inputs after it. When
  the current inputs differ (an edit by the user or an off-plan call), the
  view says `brief_stale: "inputs_changed_outside_plan"` and the next
  effectful step is refused (`task_brief_stale`); the model drafts a new
  brief for the user to review. A reconcile never advances the chain, so a
  reconciled effectful step leaves the brief stale (fail closed). An edit
  that lands during a plan step's own call is taken into the chain with that
  step; the window is one call long.
- **Reconciliation (SC-12, all plans).** `resolve_task_step(completed)`
  ignores `result`. The step resolves from its late worker receipt (a timed
  out call whose worker went on to succeed, recorded by `register_worker`),
  its job's published run (`run_evidence`, status, job id, objective and
  fingerprint, no `inputs_changed_before_publish`), or a fresh read-back of
  its edit receipt (`edit_card.reread`). Without one it is
  `task_resolution_unverifiable` and the step stays to review; `retry`
  stays the explicit way on. `resume_task` settles a waiting job this
  process never registered as uncertain first.
- **Queued run steps (slice 2, all plans).** `run_sensitivity_sweep` and
  `solve_queue_enqueue` steps wait on their solve-queue jobs
  (`assistant_tasks.QUEUE_WAIT_TOOLS`). `harness/loop.py` hands the jobs
  (`continuation.queue_jobs`) to `await_job` and releases the turn at once;
  one follower per step (`continuation.follow_queue_job`, its own thread with
  the caller's identity, a fixed poll and a 6 h cap) settles it from native
  records only (`continuation.queue_outcome`). A job is evidence when its
  `q-<id>` manifest is completed with its job id, kind `solve_queue`, an
  objective and intact sections, and the child's saved network carries the
  solve's input fingerprints unchanged (`workflow_tools.solve_freshness`,
  the stamp `_record_solve_inputs` wrote under the solve lock; the
  experiment refresh uses the same check). All jobs evidenced: completed.
  None completed (each failed or aborted): failed. A mix, drift or the cap:
  uncertain, since a retry would re-enqueue what landed. A cancelled plan
  stops the follower quietly. After a restart a waiting queued step has no
  follower and settles uncertain (SC-09); nothing is re-enqueued. Queue
  steps write no parent inputs, so they never advance the SC-11 chain;
  `_gate_brief` still runs before every effectful step after one settles.
  The evidence read takes the network lock the refresh takes; a busy lock is
  retried at the next poll, never judged. A receipt that started a job never
  completes the step by itself; a sweep whose every case was reused from a
  solved child (no job) completes from its receipt.
  A queued step that ends a card's phase pauses the plan; the continuation
  turn cannot pass `paused_at_card`.
- **What a brief can run (SC-10).** `start_task` refuses
  `brief_cases_not_runnable` unless the brief's cases and every
  `start_experiment` and `run_sensitivity_sweep` step fit `experiment_execution.runnable` (1 or 2
  network cases), the rule `advance_experiment` applies. Under a brief
  `wait_for_job` is no step (`invalid_task_tool`): run steps wait by
  themselves. A `refresh_experiment` step completes only on a `completed`
  case; a case still running is `failed` with "Case not finished; retry
  after it completes", an unavailable one names its native `last_error`.
- **Correction (SC-14, LC-19).** Under a brief, a failed or uncertain next
  step carries `next_step.correction`: the triage reads to draft a fix from
  (`get_simulation_log_history`, `diagnose_network`, `validate_network`) for
  a run step, the read-back for an edit. It runs nothing. A failed effectful
  step is refused (`task_step_needs_retry`) until `resolve_task_step(retry)`.
  After two retries, `task_step_retry_limit` leaves the failed step unchanged
  and the correction tells the assistant to stop and let the user decide.

### Harness runs (study harness issue 01)

A harness run is a task of file version 3 with a `run` block
(`.scratch/study-harness/design.md` §3–§5, §9). Issue 01 is step-by-step
only: no runner, no envelope, no loops.

- **Start.** `start_task(title, steps=[], request_id, brief, run={"profile":
  "eh_site@2", "mode": "stepwise"})`. The brief has `objective`, `cards` and
  optional `cases`, no `phases`: the profile's stages replace them. Any other
  mode, an unknown profile or caller steps is `invalid_task`. Version 1 and 2
  files are read as before and have no `run` block.
- **eh_site@2** (issue 07 B3b) is what the catalogue offers new runs:
  eh_site@1 with `run_coupling_loop` as the LOLE rule's engine, and the
  intake param `goal.target_lole_h` (h/yr). That param is never a creation
  param: the grant writes it to the new project's solver config before the
  freeze, and refuses `goal_missing` without it (`run_profiles.needs_goal`).
  eh_site@1 stays byte-equal and resolvable, so a run stored on it keeps it.
- **Profiles** (`services/run_profiles.py`) are data: per stage the actions
  the harness materialises on entry (`<stage>.<n>`, ≤ 24 steps and 32 000
  characters per stage) and the exit gate's rules. Stages a profile leaves out
  take `GENERIC` (§9.2); `skip` carries a reason. A stage a profile does
  set keeps every generic rule unchanged (refused at load): it may add rules,
  never drop or loosen one. The card scope is read from
  `flow_scope.preset_for` at setup. `load` refuses an unknown fact, a wildcard,
  a unit that is not the fact's, a never-tunable attr (§6.0, `NEVER_TUNABLE`)
  and a stage tool outside `BOUND_CONTEXT_TOOLS` (the §6.6 sweep test).
- **Gates** (`services/run_gates.py`). A closed registry (`FACTS`,
  `FACTS_VERSION`) maps each fact to one native reader and the key it reads;
  every gate result carries that source. Fail closed: a reader that raises
  or reads None or NaN is `not_evaluated`, which fails a `block` rule; so is
  a reading the reader marks `NoEvidence` (state and reason kept, e.g.
  `ic.counterfactual` reading `not_established` with the case's flags).
  `gate(rules, env)` takes the run project's context explicitly (`Env.ctx`;
  readers without a context argument run through `run_gates._on`, the turn
  cell cleared). A context of another project makes every rule
  `not_evaluated`. The gate is pinned to the inputs it judged: the input
  fingerprint is read before and after the readers, and a difference makes
  every rule `not_evaluated` ("inputs changed during evaluation").
- **Who writes the run block.** Only `assistant_tasks._advance_run`: it enters
  the stage, adds its steps, and once they completed evaluates the gate from
  native facts, outside the task lock, writing it only if the stage, its
  attempts and the inputs did not move meanwhile (racing evaluations advance
  once). It writes only for a caller who may edit the project (ACL, no other
  user's edit lock); otherwise `get_task` shows `run.gate_due`. It runs after
  `start_task`, `finish_step`, `resolve_task_step`, `continue_at_card` and in
  `get_task` and `resume_task` (a job settled on its follower thread is gated
  on the next `get_task`). `resolve_task_step(completed,
  result=…)` never reaches a gate (SC-12). A read step in a run completes once
  it returns: what it found is the gate's to judge.
- **Pass and fail.** A passed gate enters the next stage that is not skipped;
  the last one completes the task. A failed gate stops the run at that stage
  (`run.status: needs_user`, task `needs_review`), and no later stage's step
  exists, so nothing is enqueued. `resume_task` checks the failed gate again
  (attempts + 1) once the user fixed the inputs; no loop budget yet (issue 04).
- **Fix and re-run (L2, issue 05).** `harness/run_loops.py`. A failed
  result rule, or a solve step whose job ran and did not finish optimal
  (`run_loops.judged`: judged by the solve gate while L2 can run, else a
  failed step as before), starts L2 inside a live envelope: the harness reads
  the triage (job, log tail, diagnose, validate) fenced and capped, then one
  agent turn with `run_profiles.L2_TOOLS` and the profile's network-column
  tunables. At most `L2_ROUNDS` = 2 rounds and `L2_CHANGES` = 2 admitted
  changes a round (the third is `round_change_cap`, counted in `admit` under
  the envelope lock). A round with a settled change supersedes the stage's
  solve steps (`superseded`, never `_next`) and re-enters the input gate,
  then a new solve step; one with none ends `no_change`. Endings
  (`cap_reached`, `exhausted`, `no_change`, `triage_unreadable`,
  `inputs_changed`, …) fail the stage with that `reason`, run `needs_user`.
  Each round is an HH-06 cycle on `run.loop.history` (job, findings,
  changes, next job, outcome). `run_envelope.solves_used` is the one solve
  count: `_standing`, the re-check where `admit` records a solve, and
  `run.budget.used.solves` read it; a solve refused at pickup is not counted.
- **Engine loops (issue 05, PR C).** A result rule with an `engine` block
  (`run_margin_loop` or `run_coupling_loop`, `max_solves`, `restore`; only in
  the result gate) has fact `adequacy.loop.converged` and is out of L2's
  failing set: the harness starts the loop itself, one rule at a time, after
  the other result rules pass, and no agent turn runs. `run_loops.start_engine`
  calls the chat tool on the run's bound context; an `HTTPException` (422 goal,
  409 busy) is `engine_refused`, anything else leaves the step `uncertain`.
  `run_envelope.reserve_engine` clamps `max_solves` to the solves left after
  the probe and closing re-solve and to `MAX_LOOP_SOLVES`, and reserves the
  worst case; `restore: "final"` needs the granted envelope's `runs` to list
  the tool with it. That entry covers the harness's own engine step only: a
  model turn's call of an engine tool is refused `engine_only`. `continuation.follow_engine` settles the step from the
  loop's own record (identity: `started_at` and the study handle, under
  `solver_state_lock`), once (CAS), as the lease holder, under
  `runner._file_lock`; the charge is `solves_used + probe_solves` + 1 when the
  closing re-solve ran. At settle, under the mutation lock, an edit since the
  harness started the loop (beyond the loop's own hold) settles it not
  applied (`inputs_changed`); a met `final` hold joins the chain with a ledger
  row naming the engine rule. A step past its wall-clock `deadline_at` (set at
  start, `MAX_ENGINE_FOLLOW_SECONDS`) settles `timed_out` and its loop is
  stopped (`expire_engine`: the lease holder only; the boot sweep also on a
  lapsed lease). Each tick, and on a
  takeover, a waiting engine step with no live follower here is expired,
  settled or followed again (`recover_engines`); none is started again. Cancel stops the
  loop through the abort route. A loop that did not converge ends the run
  `needs_user` `not_converged`, never an L2 round. Terminal statuses are
  `coupling.LOOP_STATUSES`; any other status is `lost`.
- **The input gate holds until the solve.** Before a later stage's write or
  run step, the input gate's fingerprint is compared with the current inputs
  (on stage entry and after the user's Continue). An edit since then checks
  the input gate again; if it now fails, the later stage's unstarted steps are
  dropped and the run stops at the input gate.
- **Profiles are immutable once shipped.** A run keeps the `id@version` it
  started on; a changed rule set is a new version beside the old one.
- **COP-1.** Every step is an ordinary offered call with its own card, and
  the plan pauses (`paused_at_card`, the card is the stage id) before each
  stage holding a write or run step; only the user's Continue goes on.
- **`get_task`** returns `run`: profile, mode, status, current and next stage,
  the scope preset, and per stage its status and each rule's verdict, fact and
  value.

### The harness runner (study harness issue 02)

`harness/runner.py` advances harness runs with no chat panel open
(`.scratch/study-harness/design.md` §6.6). It starts from the `main.py`
lifespan after the solve queue and is off under pytest (tests build their own
`Runner`).

- **Ticks.** One worker thread; at most one action per run per tick. It wakes
  on a job settling, `start_task`, the user's resume or Continue, a cancel,
  or the 60 s scan (task files only, ≤ 200 per scan, never a network). The
  wake hook is `assistant_tasks._WAKE_LISTENERS`, because services never
  import the harness.
- **Lease.** `run.runner.lease_until`, which is wall time in the file and is
  renewed every 30 s. It is taken under the task lock and a sidecar file lock
  (`<task>.json.lease`). Another instance acts only after the lease has
  lapsed. A takeover counts as a restart; 3 restarts in an hour pause the run
  (`reason: restarts`), and 2 runner errors in a row pause it too.
- **Explicit context (B1).** Each tick resolves the project as the run's owner,
  so the ACL is checked again (a lost owner or ACL gives `reason: access`).
  It takes the project's context through `services.study.runner.base_context`
  and binds, in a copied context, the four request bindings
  (`PyPSAService.bind_request_scope`, shared with the middleware), the owner
  as acting user, the session `run:<task_id>` (rebuilt from its event log),
  `assistant_tasks.RUN_CONTEXT` and `harness_locks.enter_run`. The foreground
  context is never read or moved.
- **Dispatch.** Each step goes through `loop.dispatch_tool_call` (Guided) on a
  per-run helper thread, and every call and frame is in the run session's
  event log.
  - The helper takes `mutation_lock` then `solver_state_lock` after the
    decision, re-checks under them (the context's uuid is the run's project,
    the owner still resolves it, no foreign edit lock, no other run's hold),
    and releases them on `tool_running`.
  - The handler runs on the tool executor with its own locks; no lock is held
    across a card wait or a job.
  - A failed re-check ends the step with no effect (`reason: recheck`).
- **Cards.** A carded step nobody has decided is not issued. The run records
  `waiting = {kind: card, ref}` and goes `needs_user`; `task.status` is left
  alone, so the chat's stepwise path goes on, and the chat's `begin_step` or
  `continue_at_card` clears `waiting`.
  - `present(task_id)` (the companion, issue 08) issues the card with its TTL
    starting then. One live card per run: presenting again revokes the live
    one (its token is refused) and issues it anew. `drop_card(task_id)` (the
    plan card's Pause and Stop) revokes it and issues nothing until the next
    `present`; the step it waited on stays to do. The captured card
    (`live_card`) goes on resolve, expiry, pause, stop and re-issue.
  - `Runner(decisions=...)` is a test-only seam; the app's runner has none.
- **One holder per step.** A run step's `claim` is set by compare-and-set
  under the task lock: the chat's `admit` takes it before its card, the
  runner's `claim_step` before its own. Another holder's live claim refuses
  `task_step_claimed`. A claim lasts the card TTL plus 60 s. It guards only
  pending → running: once a step runs, its `running` status is the authority,
  so `admit` refuses another session `task_step_claimed` before any card
  even after the claim lapses. Plans of file version 1 (no `run` block) keep
  the chat's old path: no claim, and a repeat is refused at `begin_step`
  (`task_step_uncertain`; pinned by
  `test_oj07_edit_relaunch_walk_journey.py::test_a_process_restart_loses_the_job_and_continues_once_uncertain`
  and `test_assistant_capabilities.py::test_interrupted_write_requires_confirmed_reconciliation`).
- **The hold.** While an effectful step is decided, running or waiting on its
  job, `services/harness_locks.py` holds the project. The write middleware and
  `chat_tools._check_foreign_lock` refuse 409 `project_locked` ("a harness run
  is editing this project"), in local mode too, unless the caller is the
  runner itself. Reads and the chat routes stay open. `_enforce_project_lock`
  (the `/api/projects/...` writes: save, snapshots, studies) checks the hold by
  the path's project. `cancel_task`, `resume_task` and `resolve_task_step`
  naming a task the caller owns pass the hold, so the user can always stop
  the run; the runner's next tick lets the project go.
- **The lease file lock** is `harness/durable.file_lock` (msvcrt on Windows,
  flock elsewhere); `runner.py` imports no `fcntl`.
- **Restart.** On a takeover:
  - a waiting queue step whose rows are terminal settles from them;
  - a live one is followed again;
  - a lost one is `uncertain` (`_reconcile_lost`; nothing is requeued);
  - any uncertain step makes the run `needs_user` (`reason: uncertain`).
- **Stops.** `run.reason` names why the runner stopped the run:
  `waiting_card`, `budget`, `uncertain`, `locked`, `access`, `recheck`,
  `restarts`, `runner_errors` or `brief_stale` (a step the plan refused on a
  stale brief is not dispatched again, issue 08). `resume_task` clears a runner stop, and the
  runner's checks decide again.
- **Model cost.** `runner.charge(path, usage, model)` meters provider usage
  (input, cache read, cache write, output) in EUR on `run.budget`. The limit
  comes from the profile's `budget.cost_eur`, €5 by default. Rates are
  `DEFAULT_RATES_EUR`, or `PYPSA_GUI_MODEL_RATES_EUR`, which is validated.
  An unknown model, a missing count or an invalid table fails closed, and a
  spent budget is `needs_user`. Agent turns (issue 04) feed it.
- **Notices.**
  - One `attention` record (family `run`) per state change into `needs_user`,
    `completed`, `failed` or `paused`.
  - An email through `email_service` only when the deployment is configured
    and the envelope's `notify.email` is true (issue 03's file). At most one
    per change and 10 per run, with a server-built plain text: project,
    state and the app link. It leaves out the run title, which the model
    wrote, and never carries values.
  - `run.notices` keeps the log.
  - **`loop.notice`** (issue 25) is the email about an ended agent loop
    (`no_progress`, `exhausted`, `unverified_write`, `error`), in the run view
    as `loop.notice`: `{sent, error?}`. `sent` is `null` while claimed, `true`
    once sent, `false` with `error` `send_failed`, `no_address`, `no_mailer` (SMTP not configured) or `uncertain`
    (a claim with no result after 60 s; never re-sent). It is absent when
    `notify.email` was not granted. The chat's run card (`RunMonitor`) shows it
    on a `needs_user` run as one line: nothing while `null` or absent.

### Native actions and the data-centre profile (study harness 10a)

`services/run_actions.py` holds the runner's closed native-action registry,
`dc_campus_study` and `dc_grid_readiness`, which only `eh_datacenter@1`'s
solve stage uses.

- **Closed (GK B (36) D7).** The actions are absent from the catalogue,
  every tool list and allowlist, and the provider offer. A model turn that
  names one is refused `unknown_tool`. `run_profiles.load` refuses any args
  but the marker `{"frozen": "dc_grid_code"}`, any name outside the
  registry, and an action outside its stage. The seven `campus_*_grid_code*`
  chat tools are in `run_envelope.NEVER_LISTED`.
- **Frozen grid code (D1).** On solve-stage entry the run freezes one
  published profile: its id, label and digest
  (`profile_fingerprint`), the campus settings held to it (the saved
  settings, with the run profile's `campus_study` block, N-1 and invest,
  winning; GK B (36) F2), what the campus run writes and the solves it
  reserves. With more than one
  published, the user's pick on the campus card decides, never the runner.
  The stage's card is always the user's, in envelope mode too
  (`run_envelope._own_card`). Each dispatch compares the live digest. A
  republished profile stops the run with `grid_code_changed`.
- **Its own card (F1).** `dc_campus_study` writes, so it runs only on its
  own Confirmation card (`Runner._native_card`), issued on the run's
  session while the user is there, like a chat step's. The card is an edit
  card of note rows (`run_actions.approval_card`): the profile's label and
  id, its short digest, every frozen campus setting (GK B (37) F4), each
  write and the solves reserved. Its digest is the frozen record's, and
  dispatch refuses an approval with any other digest (`dc_card`). A deny
  stops the step for the user (`confirmation_denied`); an expired or
  revoked card leaves it to do, on a new card. `dc_grid_readiness` only
  reads and needs no card.
- **No envelope (F3).** `eh_datacenter@1` has no envelope block: 10a runs
  step by step only, and `run_envelope.decide` refuses a grant for it.
- **The campus run (D5, D6).** A solve-queue job of kind `campus` (the step records it as `dc_campus`), settled
  on a runner tick from its own job row and the published run's
  `profile_used`. It runs no PyPSA optimisation and writes only
  `campus_electrical/run/` and `campus_electrical/settings.json`. Its row
  carries no solve count, so it reserves and settles the stated bound
  `SOLVES = 1`. A lost job fails the step and is never queued again. With
  no campus file, the run asks the user to draft the campus.
- **The scorecard (D2-D4, D8).** `run_gates._scorecard` reads with the
  readiness step's frozen id, and gives no evidence on every row once the
  digest moved. A block row passing on assumed inputs is `not_evaluated`. A
  warn row reading `unknown` is "not evaluated". `ride_through:` and
  `dynamic:` and `ssci` never pass. `run_profiles.DC_SCORECARD` lists each row or
  family with its severity, basis and the run that produces its input;
  `lole` is listed as not gated.
- **Facts.** `dc.gridcode.published` (stage 2 waits on "publish the
  grid-code profile"), `dc.gridcode.frequency_match` (the campus frequency
  against the intake param `grid.frequency_hz`), `dc.gridcode.unchanged`,
  `dc.campus.study`.

### The microgrid island check (study harness 12b)

`mg_island_survival` is the registry's third native action, for the
microgrid profiles (12c). Each registry row names its record kind
(`dc_grid_code` for the two data-centre actions, `mg_island` for this one;
`run_actions.MARKERS` gives each kind's frozen marker). A step is frozen,
filled and dispatched only with a record of its own kind, and an unknown
kind refuses (GK B (46) M2). The data-centre record is unchanged (M1).

- **Record.** `{kind, version, settings_digest, solves: 1, digest}`, where
  `settings_digest` is the canonical digest of the validated island sidecar.
  No sidecar, or one that does not validate, leaves the step `unfrozen`
  (`mg_no_island`, `mg_island_unreadable`); a record without a digest of
  64 hex characters, or of another version, stops it (`mg_args`).
- **Run (GK B (46): M4-M8, C1-C3).** Synchronous, in the
  runner step, with no card: it writes nothing, and its one solve comes from
  the granted budget (`mg_island` ledger row, settled once on every exit
  with the solver calls it made). With no granted envelope it stops before
  it reads the network (`mg_no_grant`), and reserves nothing. The project is resolved in a database
  session that closes before the solve. Under the context's mutation lock it reads
  the edit counter, the sidecar and a copy of the live network together;
  a sidecar that changed since the freeze stops the step
  (`mg_island_changed`). `island_survival.survival` then solves its own copy
  on a `ProjectContext` of its own: plain HiGHS with
  `time_limit = MG_TIME_LIMIT_S` (60 s, inside the 90 s lease), the island
  rows of the project's own solve as a check, every size fixed. It does not
  go through `build_lp_chain`: no island apply, PoC writer, user code or the
  project's solver options. The result's `skipped` lists those of them the
  project's saved solver settings (`solver_config.json`, read with the other
  inputs) have on, each by the test its own solve step makes
  (`run_actions.mg_skipped`: `island_constraints` on an LOPF, a
  `commercial` config, user code that is not blank, `solver_options` not
  empty; `solver_config` when the settings cannot be read), and the
  `mg.island.survival` gate record names them in words in its `basis`
  (`run_actions.MG_SKIPPED`); a plain project lists none. A second solver
  call raises. While it solves it holds the runner's one worker thread, and
  neither the mutation lock nor the task lock. Both inputs are read again
  after the solve; a change makes the result `inputs_changed`. The result is
  written, and a stop recorded, only while this attempt still holds the run
  (step running under its attempt, lease still this instance's); a run
  taken over keeps nothing.
- **Facts.** Each is no evidence with words when it cannot be read (M10).
  - `mg.island.survival`: `survives` or `fails` (shortfalls in `detail`),
    current only at the live edit counter and sidecar digest (B4).
  - `mg.island.critical_served` (MWh): the critical load's unserved energy
    over the islanding contingencies of the EH study's `dtc_stress` stage,
    from the run's own current EH record (B6: its revision; the stress reads
    no island sidecar).
  - `mg.island.frequency` (h): the island hours the run's own campus run
    fails the frequency judge in, each (period, hour) once and named, not
    weighted, with that basis in the gate record (M11, C5); no evidence once
    the island sidecar is newer than the judgement (B6).
  - `mg.tie.open`: `open`, `closed` or `no_tie` on the live network (M12). A `no_tie` row names, as detail, each untagged internal link read as the island's own feeder (SH 54). An `open`, `closed` or `no_tie` row also carries, as detail after any carrying ties and that warning, the `idle_warning` naming each supply the island sidecar does not list that sits on an island bus and is never available (`p_max_pu` 0 in every hour), left out of the mainland check (SH 56); it is present only when there is such a supply.
  - `mg.critical.tagged`: `tagged`, `none` or `mismatch` (M12).
  - `mg.fuel.autonomy`: always no evidence: the gensets draw no modelled
    fuel (GK A Q5).

### The microgrid profiles (study harness 12c)

`eh_microgrid@1` and `eh_microgrid_staged@1` (`run_profiles._eh_microgrid`,
GK B (47) G1-G9). The scope is the template's (`flow_scope._MICROGRID`), the
archetype `off_grid` the template card's.

- **Solve stage.** The queued solve, the EH study with `dtc_stress` listed
  (the off_grid pack does not run it by default), then `mg_island_survival`.
- **K (G1).** The EH block's `contingency_solves` makes `run_eh.freeze`
  count the islanding contingencies K on the project's network
  (`run_eh.islanding`, as the study derives them), freeze them as the args'
  `dtc_config` (so the digest binds them) and set `budget_solves = 2 + K`,
  never capped down: too few solves left refuses the freeze. The step's
  `card` and the granted envelope's text show K and the links. `admit`
  derives them again before any reservation; a different set stops the run
  with `eh_contingencies`.
- **Budget (G1, G2).** `run_profiles.mg_budget(K)`: one pass is the solve,
  the study and the island check, `1 + (2 + K) + 1`, for the first pass and
  each L2 round, plus the coupling loop's 3 and its closing re-solve: 19 with
  the shipped K = 1. `run_envelope.counted` counts K on the open project when
  the plan card is proposed or read; the card shows K and the budget, held to
  the hard cap of 20 (K >= 2 then covers the first pass and one L2 round).
  The grant counts again and refuses `eh_contingencies` when K moved.
- **K and the task lock (#1345).** The card paths count K before
  `assistant_tasks._LOCK` (`run_envelope.counted_live` at propose,
  `read_for_card` and the grant in `decide`). `run_eh.islanding` still runs
  under the lock at three sites: `run_eh.admit` from `begin_step`, the
  `_eh_frozen` freeze in `decide`, and the `stage_frozen` freeze in
  `_advance_run`; each costs about 5 to 12 ms (GK B (48) A2).
- **The cap (GK B (47) Q1).** The card shows the arithmetic and, when the
  cap applies, the capped budget (Q1-iii). A K whose one pass, `1 + (2 + K)
  + 1`, is above the cap is refused on the card and at the grant,
  `eh_pass_over_cap` (Q1-ii). Every entry to the solve stage (the first pass
  and each L2 round's) checks `run_eh.pass_short`: a granted pass the solves
  left cannot finish never starts; the stage stays pending, any L2 loop ends
  and the run stops `eh_budget` (Q1-i). `mg.island.critical_served` reads a
  stress only when it covered all K contingencies the study was frozen with.
- **Result gate.** `mg.island.survival` (block; its levers are the
  `StorageUnit` `p_nom_max` and `max_hours` of the battery candidate),
  `mg.tie.open`, `mg.critical.tagged`, `mg.island.critical_served` (MWh),
  `mg.island.frequency` (h, warn; 12c runs no campus study, so it reads
  `not_run`), `mg.fuel.autonomy` (warn), LOLE on the coupling loop, and
  the investment rules `ic.counterfactual` and `ic.baseline_keeps` (warn).
  No scorecard and no SCR rule.
- **Envelope (G4).** The battery's cap up to twice the template's (MW) and its
  duration from 1 h up to twice the template's (h). An edit entry may carry
  `unit` and `source`; the card text shows them, and a narrowed envelope
  keeps the profile's.
- **Not evaluated (G8, all profiles).** `run_handoff.checks` counts the result
  gate's rules by verdict and names each one not evaluated. "Stated targets"
  is `partly`, never `covered`, while one is (the data-centre, H2 hub and
  microgrid profiles' warn rules; eh_site has none). The report's harness
  chapter carries the counts.
- **Reason words (G5).** `ic.baseline_keeps` keeps its typed state as the
  value; its reason is `ic.reason_words`, with words for
  `baseline_drops:<asset>` and `no_baseline_plan`.
- **Stage files.** The `harness/workflows/profiles/eh_microgrid*` stage
  instructions come with 12c's second PR. Until then an agent turn on these
  profiles has no instruction and does not run.

### The ammonia profile (study harness 13)

`eh_ammonia_staged@1` (`run_profiles._eh_ammonia_staged`; GK A (24) GO,
C1-C7). The scope is the template's; there is no EH study and no LOLE loop.

- **Inputs stage.** `process.units` lists the committable process units the
  user's form filled (a capacity, or one the solve sizes, and an efficiency
  above 0 to a product bus counted in tonnes; the display-only throughput
  unit and specific energy are never read). None filled holds the run at stage 2: the
  units are the user's (G2P-07), never a lever.
- **Result gate.** The core rules, `kpi.unserved_mwh`, and:
  - `process.binary_check` (`services.solver.process_uc.binary_check`, left
    on the context by the run's own solve): `ok` only when the status is `ok`
    and `flagged` is the bool False; `flagged` fails with the flagged period
    rows; `unverified`, a non-bool flag or a missing check is no evidence,
    except a missing check after a plan with binaries (exact MILP), which
    passes. The rule carries `unevaluated: needs_user` (`run_gates.check_rule`
    takes no other value, and only on a `block` rule; the loader refuses it
    outside the result gate): read as not evaluated, it ends the result stage
    with reason `not_evaluated` and no L2 round, before any loop or envelope
    check, even when another block rule fails too (`run_loops.after_failed_result`;
    GK A (24) Q2, GK B (51) F1–F3), since no lever supplies the evidence;
  - `process.delivery.shortfall`: per product bus with a `shortfall` role
    Generator and per period, the shortfall over the delivery target, both in
    t/d over the period's generator-weighted days; the worst row is the value,
    held to `NH3_SHORTFALL_MAX` (1 %, a delivery tolerance). The `buy_in` role
    (grey NH3) meets delivery and is shown, never counted;
  - `ic.counterfactual` (the grey-NH3 purchase), warn only.
- **Levers.** The per-year candidates (wind, PV, BESS, electrolyser caps)
  and the H2 and NH3 tanks' caps, each up to twice the template's cap. The
  process units, the process and delivery loads, the role Generators, the
  grid connection and the built assets are never levers. A second edit in
  one agent turn is sent to the preview card, which L2 does not offer, so in
  practice a round lands one change.
- **Chapters.** `sizing`, `investment_case` and `grid_risk` (the coupling
  report, g2p 13); a run whose `grid_risk` section is not established lists
  it as a gap.

### The concentrator profile (study harness 16)

`eh_concentrator_staged@1` (`run_profiles._eh_concentrator_staged`; GK A (28)
GO, Q1-Q8). The readers are `services/run_gates_concentrator.py`, registered
in `run_gates.FACTS` through `_concentrator(name)` (imported when read). No EH
study and no LOLE loop; the solve stage is the queued solve only. The
investment case stays out of the run (Q8): a run's case refuses its baseline
re-solve (`baseline_solve`), so the case rules read a case the user ran on
this network.

- **Result gate.** The core rules, `kpi.unserved_mwh` (electrical load only:
  concentrate short of the shipments is lost production, never served), and:
  - `process.mass_balance` (block, ≤ 1e-6): per tonne bus and period,
    Σ w·|Σ flows| over every component on the bus (one-ports by `sign`, Links
    at every port by −p_i) over the period's tonnes fed in from outside the
    site (supply Generators on tonne buses; a `shortfall` role and any LP
    slack, `slack_generator_mask`, are not a supply). Nothing fed in is no evidence. The LP enforces nodal balance, so
    this catches corrupt results, not a design flaw;
  - `process.motor_start` (warn, `eq pass`): the scorecard's own rows
    (`grid_readiness._motor_start_rows`) on the live network and the project's
    campus grid code (settings or a grid code it cannot read are no evidence,
    `grid_code_unreadable`, never the default); a FAIL names the unit, its ΔU and the limit; an unknown
    row with no fail is no evidence;
  - `process.restart` (warn, `eq 0`): the units that fail to restart after a
    grid trip (`gridspine` restart sequence on the units the dip classes trip,
    each start on the motor-start rows' PoC source);
  - `process.n_1.site_transformer` (warn, `empty`): the site transformers
    whose outage stops a process unit (`process_loss.units_cut_off`); the
    shipped template has none, so it is not evaluated and listed missing;
  - `ic.counterfactual` and `ic.counterfactual.basis` (warn): established,
    and against `site_today`, from a stored case current for this run's solve
    and inputs (`ic_counterfactual.read`); with none they are not evaluated
    with their reason, never a pass;
  - KPIs as warn rules that pass when read: `process.lost_production` (the
    grid-risk `connection` line, t/yr and EUR/yr per period),
    `process.shed_level` (least, peak, last per period) and `ic.returns` (not
    evaluated, no number, without that case). NPV by stage is listed missing.
- **Levers.** `pv_new_*`, `bess_new_*` and `coarse_ore_stockpile_new_*` caps,
  each up to twice the template's. The process units, the mine, the
  shipments, the services load, the grid import, the shed and the slack are
  never levers.
- **Solves.** The plan is the envelope's solve (`CONC_SOLVES = 1`). On @1 the
  case stays out of the run; `missing_tools` names it (`CONC_CASE_OUTSIDE`).
- **The case in the run (`eh_concentrator_staged@2`, study-harness issue 52).**
  @2 is @1 with `run_investment_case` after the queued solve in the solve
  stage. Its `runs` entry names `baseline_solves` (`CASE_BASELINE_SOLVES`,
  the bound: `solve_baseline` tries at most twice), so the envelope admits
  the case and reserves the baseline on its `used` row; `_ic_build_case`
  then solves the baseline in the run. `solve_baseline` reports the LPs it
  ran (`Baseline.solves`, `BaselineRefused.solves`: 0 on a cache hit); the
  build writes them into the runner's per-call `BUILD_STATS` and the case's
  record keeps them (`baseline_solves`). `run_ic.settle` settles the step's
  own `used` row (its call id, `runner.step_call_prefix`) from that record
  (`run_envelope.settle_case_solves`, clamped to the reservation). A record
  that does not say (a raise mid-solve, an abort, a fake), says no count, or
  is not the step's own keeps the whole reservation. `solves_used` is then the real LP count: plan
  plus baseline on a miss, plan only on a hit. An L2 round runs the solve
  stage again, the case with it, so the budget is the plan and its baseline
  plus, per round, the re-solve and its baseline, each at its bound:
  1 + 2 + 2 × (1 + 2) = 9. `ic.counterfactual` and
  `ic.counterfactual.basis` block again and, with `ic.returns`, read the
  run's own case. The issue-52 line leaves `missing_tools`.

### The IPP hybrid profile (study harness 14)

`eh_ipp_hybrid@1` (`run_profiles._eh_ipp_hybrid`; GK B (52) GO, I1-I10). A
renewables IPP with a battery behind one export connection: commercial-led,
no EH study, no LOLE loop. `run_profiles.scope_for` adds `skipped`: each card
the preset turns off (grid, control, reliability), with its reason, read from
`flow_scope.preset_for`.

- **Solve stage.** The queued solve, then `run_investment_case` (a
  `BOUND_CONTEXT_TOOLS` member with `solve_ppa_price`; no profile lists the
  latter, see the PPA price below). The case runs in a worker thread, so the step waits on its own job and
  `harness/run_ic.py` settles it from the case's record, the one whose
  `started_at` the start receipt names (the shape of `run_eh`; nothing
  polls, LC-45). A refused, failed or aborted case fails the step; a replaced
  or lost record is uncertain. `run_envelope.CASE_TOOLS` lets a
  grant list it, but only as the runner's own step (`session.run_step_call`;
  a model turn is refused `own_step_only`). It is never counted as a solve
  because it runs none: a case whose owner keeps an existing asset would
  re-solve the baseline (one or two LPs), so that case is refused
  `baseline_solve` (as is one whose plan cannot be read) rather than run
  uncounted. The check runs at admission (for the call's own `owner`) and again
  under the case builder's network lock (`_ic_build_case`, on a run's step), so
  a kept asset added in between is refused there too.
- **Result gate.** The core rules and:
  - `ipp.export.over_limit_mw` (block, at most 0): the peak export through the
    link the commercial config names (`export_link`) over every snapshot of
    every period, minus that link's rating. The flow is `p0` when the point
    of connection (`eh_poc`) is bus1 and `-p0` when it is bus0, so an import
    never counts. No named link, no rating, no tag or a non-finite flow is no
    evidence; no limit is assumed;
  - `ic.min_dscr` (warn, at least `IPP_DSCR_MIN`, an assumed 1.2 that is not the lender's covenant, labelled so on the rule and the card): the least
    DSCR over the years with debt service. No debt, or a year with service
    and no finite DSCR, is not established (the shipped template has no debt,
    so the rule is then not evaluated);
  - `ic.project_pre_tax_irr` (warn, present): the case's pre-tax IRR, or not
    established when it has no sign change. Both read the stored case only
    when it is current, its counterfactual established and the report read
    the one judged (`ic_counterfactual._current_report`).
- **Levers.** The battery (`bess` power up to 100 MW, duration 1-4 h, twice
  the template's). The plants are forced-size, and the connection and its
  prices are the user's. The PPA share is a commercial value no chat edit
  reaches (`missing_tools`).
- **Explore.** Skipped, with its reason, until the shipped `cases.json` run as
  explore cases (the next slice).
- **The PPA price (`eh_ipp_hybrid@3`, GK B (61) S-C).** @3 is @2 plus the
  native `ppa_price` step (`run_actions.REGISTRY`, reads only, 0 solves) after
  `run_investment_case`, and a record KPI. `harness/run_ppa.py` freezes the
  target from `finance.solve_ppa` at solve-stage entry (none set: not
  evaluated, never a default) and shows it on the step's card in words. The
  step reads the price the case solved from the report the run's own case
  step stored (its `started_at`, re-read after the report reads). Only status
  `ok` with no `solve_ppa_*` flag and a positive price counts. It writes
  `run.ppa_price`, bound to the run, the case, its assumptions hash, the
  network revision and fingerprint, the target and the price. A model turn
  never solves it: the stage allowlists do not offer `solve_ppa_price`, and
  `run_envelope.PPA_TOOLS` refuses it as defence in depth.
- **Record KPIs.** A profile KPI with `record` (not `section`) is read by
  `run_handoff.read_kpis` from the run's record only (`run_ppa.read`), never
  from retained results. A malformed record is not evaluated and a broken
  binding stale. `kpis_read` takes a not-evaluated record the run's own step
  judged, with the same reason as its row, as read back.

### The grid-only profile (study harness 15)

`grid_only@1` serves the `3bus`, `ieee14`, `belgium` and `ieee39` templates,
with no params, sidecars or levers (owner decisions SH-PILOT-1, SH15-PF-1).

- **Setup.** One action: `update_solver_config` with exactly
  `{"partial": {"run_ac_pf_after_lopf": true}}`, switching Load flow on. It is
  a `BOUND_CONTEXT_TOOLS` member, carded in stepwise mode; a grant admits it
  only through `run_envelope.SETTING_TOOLS`, as the runner's own step
  (`session.run_step_call`, else `own_step_only`) with those args alone (else
  `outside_entry`). Setup also refuses a template whose source is missing.
- **Result gate.** The core rules and the PF rules, read only from the stored
  AC PF result (`services/run_grid_pf.py`), never from LOPF flows; a stale,
  unknown or absent PF is no evidence. `grid.pf.converged` and
  `grid.pf.loading` (at most 100 %, apparent power) block and go to the user
  when not evaluated; `grid.pf.voltage` (each bus's own band, none set: not
  evaluated) and `grid.n1.secured` (the solver's N-1 option over every line,
  and every transformer when there is one) warn. A solve with Load flow on is
  fresh for a profile that sets `pf_results` only while `ac_pf_network_revision`
  is the network's and the condition is exactly `lopf+ac_pf_ok`
  (`run_gates.lp_condition`, `calculations.solve_matches_inputs(after_pf=True)`).
  An LP-only reader stays current through the flow (issue 50).
- **Report and hand-off (issue 50, PF-SAVE-1).** The flow restores the LP's
  tables into the live network, so the report and the hand-off's total-cost and
  CO2 KPIs read the LP dispatch. The chapters are `headline_results`,
  `dispatch` and `load_flow`; the load-flow chapter reads the flow's own result.
  The grant lists the report.
- **Scope (issue 51).** The four grid templates have their own preset in
  `flow_scope.TEMPLATE_PRESETS`: the grid card with Load flow, and no EH
  reliability study or investment case.

### The approval envelope (study harness issue 03)

`services/run_envelope.py` (design §7; SH-ENVELOPE-1). "Approve once, run
unattended inside it" for a harness run only; COP-1 is unchanged everywhere
else.

- **File.** `<task_id>.envelope.json` beside the task: owner, project, task,
  `edits` (tool, `{component, name glob, attr}`, numeric `bounds` or an
  `enum`, `at_grant` per matched instance), `runs`, `budget`, `research`,
  `notify`, `state` and its own `audit` (`granted|used|refused|expired|revoked`).
- **Proposal.** `_start_run` writes the profile's `envelope` block
  (`run_profiles.load` validates it: §6.0 attrs, write-tier edit tools only,
  no grid-code publish, one component class per glob, and no
  `run_sensitivity_sweep` or `run_eh_study` in `runs`, issue 08) as `proposed`;
  `start_task` and `get_task` return it under `envelope`, `detail` being the
  plan-review card's text.
- **Grant.** Only the `/stream` request's `envelope_decision` (verdict
  `unattended`, `stepwise` or `revoke`, the user's narrowing) reaches
  `run_envelope.decide`; no tool can. A grant is `approvals.decided(by="user")`
  with `envelope_id`, fails closed, and is never wider than the profile
  (`invalid_envelope`). `stepwise` grants nothing.
- **Admission.** `confirm._confirm_destructive_tool` asks `run_envelope.admit`
  before issuing a card. Only the runner's own session `run:<task_id>` is
  asked. Every dispatch re-checks, in order: native (not external, known),
  not grid-code publish, not a delete, not `destructive`, no researched value,
  `granted`, owner/project/task, `expires_at`, budget, the freshness chain,
  `brief_stale`, any `project*` argument naming a project but the run's
  (`wrong_project`: its uuid, or its name where that is not a uuid), then the tool and the edit card's typed rows (listed instance
  at grant, within bounds relative to `at_grant`). The runner's
  `decision_guard` then takes the locks and re-checks ACL and holds. A match
  is `approvals.decided(by="envelope:<id>")` plus `used`; a refusal is
  `refused` with its reason and the card path.
- **Runner.** A step the envelope lists dispatches without waiting
  (`decision="envelope"`); a refusal waits for the user's card on that step
  (`waiting.envelope_refused`). COP-1 card boundaries are crossed inside a
  live envelope (`continue_at_card`, on record). Expiry, an exhausted budget,
  a revoke, drift, an unreadable fingerprint or a stale brief pause the run
  (`reason: envelope_<why>`) and notify; nothing re-grants itself. Under an
  effectful step's locks the runner reads `chain_head`: an uncarded step
  (one the envelope never admits) that starts off the chain's last link
  pauses the run with `envelope_drift`. After the step, `settle` appends the
  chain's next fingerprint only when the step started on the last link.
  Links carry the edit counter (`network_revision`); a link that has one
  must match it too, so an edit then its undo is drift.
- **Atomic write (issue 22).** An envelope-admitted step of a covered tool
  (`run_envelope.ATOMIC_TOOLS`, one row per tool: `update_component` on
  eh_site@1's size caps, any attrs; the run's `solve_queue_enqueue`; and the
  data-gap tools `apply_generated_profile`, `attach_tariff`,
  `set_weather_choice` and `generate_load_profile`; and the planned write
  `apply_demand_from_excel`, issue 21c) writes inside
  `run_envelope.admitted_write`, on the worker thread that runs its handler
  (the runner and the L1 round set `session.write_guard`; `loop.py` enters
  it). Lock order: the project's `mutation_lock`, then its
  `solver_state_lock` (per project RLocks the handler re-enters; never
  process-global); `durable_conversation._LOCK` is taken last, under both
  (the brief re-check reads the confirmed requirements through
  `assistant_tasks._stale`; activating a requirement takes the network lock
  before it too); `assistant_tasks._LOCK` is never taken under them (the
  envelope and task files are read by atomic replace; the refusal's audit
  row is written after release). Under them it re-checks the run (ACL,
  owner, holds), the envelope (same grant, unexpired, budget, brief) and
  compares the identity the runner read under its own locks (exact
  fingerprint and edit counter, plus the dispatch seam's one own bump) with
  the current one, runs the handler and captures the after-identity
  receipt, all before releasing. A refusal (`envelope_pickup_refused`)
  writes nothing; drift and an unreadable identity pause the run. The chain
  settles only from that call's own receipt, so an edit landing after the
  lock is drift on the next step; a worker past its deadline leaves no
  receipt and the next step reads drift. The data-gap tools edit no
  network, so their pickup expects no own bump; a fill whose identity does
  not move (a weather choice, a profile-generator default the solve never
  reads) adds no link, and `generate_load_profile` (pending store only, not
  an edit) adds none either (FILL-10-6).
  Note (the transient-solve identity read was closed by #1133): the envelope-admitted runs `run_simulation` and
  `run_ac_pf_stage` (`run_envelope.RUN_TOOLS`) are not in `ATOMIC_TOOLS`,
  and a step the user approved on a card is not envelope-admitted; these
  still settle from a fresh read after the step, so a user edit landing
  during such a step is taken into the chain.
- **Create at grant (issue 21 §2, GK B A1-A3, R1-R3).** A plan whose
  proposed envelope carries a `setup` entry (`run_envelope.set_setup`, from
  `start_task`'s `run.intake`) hands over at the grant: `decide` checks the
  card's intake digest and each source's sha256 (`run_intake.check_grant`),
  then `run_handover.hand_over` runs its precheck under the hand-over lock
  (the run not over, the brief's inputs and requirements unmoved) and only
  then records the user's decision (`approvals.decided(by="user")`), once:
  a refused grant and its retry record nothing. It creates the project
  through the route's own first half (`_materialise_from_template`, no
  context swap) and starts the run there
  (`assistant_tasks.handover_starter`); the host task ends `completed`,
  reason `handed_over`. The new run's envelope is granted by
  `run_envelope.grant_handover` before anything can wake it: it carries the
  host decision id and grant digest, equal to its task's `run.origin`, or
  `_standing` refuses every admission with `handover_unbound` (A2); its
  chain's first link is the fingerprint after creation. Lock order (R3):
  the hand-over's cross-process `durable.file_lock` (`<task>.handover.lock`)
  first, then the new project's `mutation_lock` (held across setup, upload
  copies and the task start); the host's `mutation_lock` is never taken
  while the new one is held; `assistant_tasks._LOCK` and
  `durable_conversation._LOCK` last (`_start_run` and the brief re-check
  take them under the new project's lock). `decide` holds no lock when it
  calls `hand_over`.
- **Planned writes (issue 21c, GK B (21)/(22) G1-G8).** An intake row
  `{write: "apply_demand_from_excel", args, source}` (`run_intake`, param
  `load_series.<load>`) is on the plan-review card and in the grant digest.
  `grant_handover` lists the confirmed ones as `envelope["planned"]`
  (LOAD-SHAPE-1). Once the project exists, `_start_run` calls
  `run_envelope.pin_planned` on the run's own context (`run_gates._on`, G6):
  it mints the load's uid under the new project's `mutation_lock`, computes
  the tool's own edit card (`series_edit`, binding the load uid, upload,
  sheet, columns, the aligned series' and the replaced series' sha256) and
  pins `{uid, digest, series_sha256}` only when the binding is the granted
  row's; anything else (a card that cannot be computed included, G3) is
  `carded`. Stage 2 (`inputs`) runs the planned steps first, with the
  envelope's args (G1). `_match_planned` admits a pinned, unused entry only
  from a runner step (never an L1/L2 turn), when the live card's digest and
  the load's uid are the pinned ones (typed `plan_changed` / `uid_changed`,
  G5); it is used once, under the lease file lock with a live-lease check
  (`session.lease_holder`, G4). The tool is in `ATOMIC_TOOLS`; under the held
  locks `verify_planned_write` re-checks the series it writes and the
  upload's bytes (G2), and a handler that stops before that check passed
  wrote nothing and is refused as `plan_changed`. It is the one destructive
  tool an envelope admits, and only this way. Lock order: the project's
  `mutation_lock`, then the run's `<task>.lease` file lock, then
  `assistant_tasks._LOCK`.
- **Data request and answers (issue 21 §3-4, B1-B4).** When L1 ends without
  a pass, `_advance_run` reads the data items outside the task lock
  (`run_loops.data_gaps`: envelope gap targets still unset, profile
  `inputs.required` items still absent) and, under it, opens one request
  (`run_loops.data_request`): `run.waiting = {kind: "data", ref, items}`,
  no item asked twice in a run. A card write the owner approves in ordinary
  chat runs inside `run_envelope.answering`, which reads the identity before
  and after and runs the write under the project's `mutation_lock` then
  `solver_state_lock`, as `admitted_write` does, so no other write lands in
  between (B3). The diff is what the write changed in the network
  (`_inputs`/`_changed`: every static cell and time series, a component added
  or removed, the network-wide inputs), never the card's rows (B2).
  `settle_answer` makes it an answer row on the chain only when
  `run_answers.answer` admits it under the task lock (open request, owner,
  own project, card decision, whole diff inside the open items, chain head
  equal to the identity before the write). Anything else stays drift, as
  does a write whose locks or inputs cannot be had. A complete request
  clears `waiting` and calls `resume_task`, which checks the gate again from
  native facts.
- **Immutable queued solve (issue 05, HH-10).** Inside that admitted write,
  `solve_queue_enqueue` captures the input the identity compare just checked
  (`services/solve_capture.py`):
  - **What is captured.** Under `<project>/.harness/captures/<id>/`: the
    in-memory network, its time series, the job's solver-config snapshot and
    the edit counter. It also copies, byte for byte, every other file the
    queued solve reads, plus the template sidecars (`solve_capture.sidecars()`:
    the island config, cuts and campus input; `eh_template.json` and
    `grid_readiness_limits.json`). The directory is written under a temporary
    name, `manifest.json` (each file's sha256, the exact fingerprint, the
    edit counter) last, then renamed. The manifest's sha256 is the identity on
    the job row (`solve_jobs.capture`, migration 0011).
  - **Pickup.** The job checks the manifest against the job row and each file
    against the manifest; a difference or a missing directory fails it
    `capture_mismatch`, solving nothing. Otherwise it hydrates a private
    context from the capture, never registered or adopted, with `storage_dir`
    set to the capture so the island reads are the capture's. It then solves
    under `solving_context` through the ordinary `run_simulation` /
    `build_lp_chain` path. The pre-solve steps (modelling transforms,
    commercial PoC prices, energization, fixed sizes, island) are all
    reproduced: they read the network, config and storage dir. One is not:
    user code (`extra_functionality_code`, behind `PYPSA_GUI_ALLOW_USER_CODE`).
    Its text travels in the captured config, but what it reads while it runs
    is not captured. When the config carries user code, the capture record
    and the run evidence name `not_captured: ["user_code_reads"]`. The
    audit-hook test (no file of the project opened during the captured solve)
    runs with user code off. A file the manifest names that is missing from
    the capture is `capture_mismatch`; the loaders never fall back to the
    project's copy. `results_state.pkl` is not captured: the write-back saves
    the new solve's own results, never an older state.
  - **Write-back.** Under the project's locks, the result is saved to the
    project only when the full identity (exact fingerprint, edit counter,
    sidecar sha256) still equals the capture's. Otherwise nothing is written,
    and the job records `capture.applied: false, reason: inputs_changed`.
    Sidecar writers (campus and island routes, the island-cuts apply loop,
    grid limits) hold no context lock, so the compare and the save are not
    atomic for sidecars: after the save, still under the locks, the sidecars
    are hashed again, and any change also records `applied: false,
    inputs_changed` (the saved network then sits beside the newer sidecar,
    and is not the run's evidence). Only `applied: true` counts: the
    `solve.*` gate facts read anything else on a captured job as no
    evidence, so the run stops for the user, and the run evidence's summary
    names the capture.
  - **Refusals and cleanup.** A run's enqueue is refused
    `solve_already_queued` while another job of the project is active: it is
    never merged into one. One naming another project is refused
    `capture_project_mismatch` with nothing captured. At pickup, a solve
    input the manifest does not list must be absent from the capture. A settled job's capture is removed once its
    evidence is recorded. Boot removes any capture that no queued or running
    job row names and that is older than the runner lease. Bundle export and
    Save-As copy named files and directories only, so `.harness/` never
    travels.
- **End.** `cancel_task` revokes; the plan card's revoke pauses the run.

### Confirmed requirements (study harness issue 23)

`harness/requirements.py`; the records live on the durable thread
(`services/durable_conversation.py`, `requirements: {rev, items}`), written only
by `activate_requirement`, `retire_requirement` (both move `rev`) and
`mark_requirement_evaluation` (does not); `checkpoint_thread` refuses the block.
Closed, versioned predicates: `preserve_horizon` (a server-captured digest of
snapshots and weightings), `scalar_bound` (one instance by
`component_identity` uid, one of `Generator.p_nom`, `Generator.p_nom_max`,
`StorageUnit.p_nom_max`, `StorageUnit.max_hours`, in the native field unit) and
`advisory_note` (never evaluated). `set_requirement` is a carded edit: its
preview refuses unit-less, mis-united and contradictory proposals, and only the
user's approval activates, replaces or retires one.

At dispatch `requirements.annotate` runs right after the edit card is built:
on an ordinary chat session a violating call is refused `requirement_violated`
(no card, no write); on a run's session the card carries
`requirement_violations`, `confirm.py` never lets the envelope or a policy
admit it, and the headless turn withdraws the card as a refusal. Writers that
cannot show the field (`REPLACERS`, `CAPACITY_WRITERS`, an arguments card naming
the bounded instance) fail closed; `HORIZON_WRITERS` and an `undo_last` that
restores another horizon break `preserve_horizon`. The per-turn addendum
(`compose._requirements_addendum`, logged as `requirements`) shows them fenced
as data and marks an evaluation stale after a manual edit, which it never
blocks. A study brief records `{thread_id, rev, items}`; `assistant_tasks._stale`
reads a moved `rev` as `brief_stale`.

### The research step (study harness issue 09)

`harness/research.py`, the ledger in `services/source_ledger.py`, the provider
capability in `harness/providers/research.py` (the only place that names the
vendor's server tools). A profile's `research.gaps` mark what a run may look up
(eh_site@1: the import tariff, stage `inputs`, EUR/MWh, energy charge excl.
VAT). On entry to such a stage the runner runs one research turn
(`research.due`, checked on the tick after the stage's entry, before its
steps run; a confirmed value's steps carry the stage's prefix, so its gate
waits for them), and only when
the run's granted envelope has `research.allowed`: a run granted without it
never researches.

The turn's provider is `ResearchProvider(ReservingProvider(base))`; each send
runs inside `send_reservation.research()`, so the reservation holds it under
scope "research":
web search and fetch are added to its requests only (never to a chat, L1 or L2
request), and every send is held against `envelope.research.cost_cap_eur`
(SH-RESEARCH-CAP-1, €2 by default, €10 at most) and the run's total before it
goes out, server-tool fees included, so research never overshoots. A refused
send ends the turn `cap_reached`; the gaps are listed and the run goes on. A
provider without web search marks the step `not_available`.

The turn offers `READ_TOOLS` plus `record_source` (`STAGE_ONLY_TOOLS`: in no
other payload) and installs no write guard, so no write is reachable whatever
the envelope covers; fetched pages are framed as untrusted data.
`record_source` only proposes: `source_ledger.propose` refuses another unit or
basis and checks the url and quote against the pages fetched in that turn
(whitespace-folded only); anything else is an `unverified source`, never shown
as sourced and never confirmable. A verified row puts the run `needs_user`
with `waiting = {kind: research_confirm}`; `POST /api/chat/runs/{task_id}/research`
(`research.decide`) confirms or rejects it. Confirming rejects the gap's other
rows and adds two run steps, `put_library_item` then `attach_tariff`, each
carrying `research_ref`, which `run_envelope` never admits: each is the user's
own card. Rows, verdicts and listed gaps stay in `run.research` for the report.

**Follow-ups (issue 29).**

- **The fence (R3).** A research send that follows a client tool result
  (`record_source` or a read tool) never re-sends the provider's own search or
  fetch blocks, or citations, in the assistant role. `ResearchProvider` takes
  them out and adds one user-side `<untrusted_web_content>` block, built from
  this turn's retained pages and the search urls and titles. Any tag in the
  page that could close the fence is escaped (any case, spacing or
  attributes). A paused response has no client tool call, so the turn ends
  there and nothing is re-sent.
  Known limit: the escape matches the tag as written. A tag spelled with
  homoglyphs or zero-width characters is not a fence tag to the harness, and
  it is left as it is.
- **Nothing fetched persists.** The loop asks the turn's provider what the
  history keeps (`persistable`). A research turn keeps a stub per web result
  (`{type, tool_use_id, scrubbed: true}`) and no citations, so the event log
  never holds a page, even on a flush mid-turn. It also writes no `chat.jsonl`
  record (`display_record = False`), so `GET /history`, `list_chat_history`
  and snapshot bundles carry none of it. After the turn,
  `research._persisted_page_text` reads the event log and `chat.jsonl` (with
  its rotation) back. If any unstubbed web result or page window is left, or a
  file cannot be read, the run stops `failed` with `research_cleanup_failed`
  and lists the gaps, before any later round.
- **No fork into a research turn.** `eventlog.fork` refuses a seq inside a
  research turn, up to the history change that cuts it, and `replay.replay`
  refuses one's own `turn/start`. Both raise `ReplayRefused`, kind
  `research_turn_not_replayable`.
- **Sourced ranges (stage 6).** An `explore` gap may declare
  `shape: "range"` with `tool: null`. Its row has `value: null` and
  `range: {low, high}` (`record_source` takes `low` and `high`). It is
  verified only when the quote states both ends in the gap's unit, with
  low ≤ high. The user confirms it on the same research card. Confirming adds
  no write: `_tariff` refuses a range (`research_range_not_applicable`).
  `source_ledger.ranges(rows, gap_key)` returns the verified, non-rejected
  range rows with their status, for issue 06's case admission, which keeps
  only `confirmed` ones.

### The explore stage (study harness issue 06)

`harness/run_explore.py` (the module docstring holds levers, sources and
engines). On entry to `explore` (stage 6) of a profile with an `explore`
block, the runner runs one agent turn (`run_explore.due`, after any
`research.due` turn). It offers `run_profiles.EXPLORE_TOOLS`: reads plus
`propose_cases`, which is in `STAGE_ONLY_TOOLS` (in no other payload; a call
outside the turn refuses). The proposal is admitted into `run.cases` all or nothing, under
`runner._file_lock` with the live-lease check. A `research:` source is
re-read then through `source_ledger.ranges()` and must be `confirmed`.

- **Steps.** Network cases: `save_project` (the run project's own name),
  then one `run_sensitivity_sweep` whose cases come from `run.cases`, never
  from the model. Investment cases: one `start_decision_study` each, with
  set/run follow-ups. `check_step` (E1) refuses a step whose project args
  are not the run's own project; such a step puts the run `needs_user`
  (`explore_args`). Steps that run_envelope does not cover are the user's
  own cards, so a run granted before explore never sweeps unattended.
- **Advance.** `run_explore.advance` runs at the top of each runner step. It
  maps the sweep's jobs to cases `running`, and judges each case on its
  terminal job outcome with `case_gate` (`Env.case`: the case's own project,
  read from disk, never activated). An investment case is judged on
  `explore.study.status` (rule `ex.study.completed`). A study case's
  deadline settles on the runner's own tick (`advance`, with no user touch)
  and in the boot sweep (`run_explore.expire`); a network case settles from
  its queue job. Solves
  settle through `run_envelope.settle_engine_solves(event="explore")`.
- **Holds.** The stage gate waits while the turn or research is due or any
  case is `admitted` or `running`. `assistant_tasks._next` skips steps that
  carry `judged_by`.
- **Refusals.** A sweep refused at preflight leaves its step uncertain, and
  the run goes `needs_user`; no case is judged on a partial sweep. The kinds
  are `run_explore.ERROR_KINDS`.

### Send reservation (study harness issue 24)

`harness/send_reservation.py` writes a durable hold before each model send of a
harness run and settles it after the reply, so a crash between the reply and the
charge never loses spend. Only a run's own sends go through it: the runner wraps
its round provider in `ReservingProvider` (`Runner._round_provider`). Chat turns
are not reserved here.

Two environment variables:

- `PYPSA_GUI_CHAT_DURABLE_BUDGET_MODE` (`mode()`) = `off` (default) |
  `output_tokens` | `total_tokens` | `money_eur`. Any other value reads as
  `invalid` and `admit()` refuses every send (`invalid_mode`). With `off`,
  `ReservingProvider.stream()` passes run sends straight through and reserves
  only research. A hold is an upper bound (`bound()`, `amount()`): input is
  bounded by the request's UTF-8 bytes plus `FRAMING_TOKENS`, so an image or
  document block refuses `total_tokens` and `money_eur` (`unbounded_input`), a
  model with no price refuses `money_eur` (`no_price`), and a request with no
  output limit refuses every mode (`unbounded_output`).
  Known limit: `total_tokens` refuses every send (`no_cap`, which stops the
  run `needs_user` with reason `no_cap`), because `cap()` reads
  `run.budget.limit.total_tokens` and nothing sets it yet.
- `PYPSA_GUI_SERVER_TOOL_COSTS_EUR` (`server_tool_costs()`): a JSON object
  `{type prefix: {"fee_eur": per use, "content_tokens": per use}}` that replaces
  the owner defaults (SH-TOOL-COSTS-1), `DEFAULT_SERVER_TOOL_COSTS_EUR`:
  `web_search_` EUR 0.0093 and 10,000 content tokens per use, `web_fetch_` no
  fee and 50,000 tokens (a tool's own `max_content_tokens` wins). A
  provider-run tool adds `max_uses` × (fee + content) to the bound
  (`_tools_of()`); a type no prefix matches, or a tool with no `max_uses`,
  leaves the input unbounded, so `total_tokens` and `money_eur` refuse it
  (`unbounded_input`). `server_tool_costs()` returns a fresh copy each call.

The ledger is `task["run"]["budgets"]`, LV-09's shape
`{reservations, final_charges, cached_usage}`. Its rows are written by LV-09's
cores `durable_conversation.reserve_in` / `settle_in` (idempotent by key),
always inside `_locked()`: the runner's cross-process file lock and the task
lock. `admit()` passes a send only when `settled + open holds + this hold <= cap`
(`budget` otherwise), so two concurrent sends cannot together pass the cap.
`settle()` charges the reported usage (`actual()`): a reply with no usage settles
at the hold's whole bound (flag `no_usage`), and a missing or invalid usage part
at that part's bound (flag `partial_usage`). A hold left open settles `uncertain`
at its bound (`_settle_uncertain()`), never at zero. The run view's `summary()`
counts the `uncertain` and `no_usage` charges (`AT_BOUND_FLAGS`).

A send that fails after the provider started answering settles `uncertain` at
once (`ReservingProvider.stream()`). One that fails before any response byte
keeps its hold open, so the loop's retry reuses the key; the hold then closes in
one of three places:

- turn end: the round's `finally` (`Runner._agent_round`) calls
  `close_open(path, boot=...)` for this boot's holds, guarded so a ledger fault
  never keeps the runner from waking;
- the boot sweep: `Runner.boot_sweep()` runs `sweep()` over every run file with
  open holds;
- the takeover: when a runner takes over a run (`Runner`'s takeover path),
  `reconcile()` settles the holds other boots left open and stops a driven run
  `needs_user` (`uncertain`); the runner then stops the run `needs_user` too
  when any send was lost.

`reconcile()` (and so the sweep) skips a run while another instance holds its
live lease. Admission happens only under the live lease: `_admit()` refuses a
process whose lease is not current (expired or taken over) with `lease_lost`
("This process no longer holds the run") and writes nothing. Run rounds are headless (`run_loops.run_round`): only a
refusal's kind reaches the run's event log, so the `lease_lost` text reaches
neither a card nor the model.

Research (SH-09, SH-RESEARCH-CAP-1) is a second scope in the same ledger. Sends
streamed inside `with send_reservation.research():` are reserved by the
runner's own `ReservingProvider` under `scope="research"`, one hold each, and
count toward both the run's cap and the research cap. `research_cap()` reads
the granted envelope's `research.cost_cap_eur` (`run_envelope` defaults it to
EUR 2) and never exceeds EUR 10; an envelope that is unreadable, not granted
or does not allow research refuses (`research_unavailable`,
`research_not_allowed`). Research is reserved with the mode off. A research
step never nests a second `ReservingProvider`.

Tests: `tests/test_harness_budget_reservation.py`.

### Report revision drafts (study harness issue 07d)

`harness/run_revise.py` (the module docstring holds the rules). A completed
run drafts the edit for an open comment on its own report (07c), as a turn the
runner launches itself (SH07C-DRAFT-1; GK B (64) D1–D10).

- **Request.** `POST /api/projects/{name}/reports/{report_id}/comments/{comment_id}/drafts
  {task_id}` names the run: the caller's own, in this project, `completed`
  (`run_revise.REQUESTABLE`), and the report must be its stage-7 job's. It
  writes one `requested` row on `run.revisions.requests` and charges nothing.
  One request in flight (`requested` or `drafting`) per run, at most
  `MAX_REQUESTS` = 10 rows in all (`revision_draft_limit`).
- **Turn.** `Runner.tick` drafts before its idle return (`_revise`), never
  through `_act` or `_recover`, so a draft never changes `run.status`, and it
  takes no project hold. `scan()` also returns a completed run with a request
  due. The row is claimed under the live lease. The send has no tools,
  `max_tokens` 4096 and the run's own model; the comment and the anchored
  block are fenced as untrusted data. It goes through `ReservingProvider` with
  scope `revision`: held in EUR whatever the mode, against `budget.cost_eur`
  with the metered spend and the research and revision rows
  (`send_reservation.cost_eur`), and never metered by `runner.charge`. A
  refusal makes no call: the row is `refused` and the comment keeps
  `draft_budget` or `draft_unavailable`. A reply that does not parse, is
  truncated or fails 07c's invariants (`revisions.preview`) is `rejected` and
  cannot be confirmed.
- **Confirm.** `POST …/drafts/{draft_id}/confirm {task_id}` (and `/discard`),
  with 07c's address checks (project lock, report job slot). The row moves to
  `applying` under the lock before `revisions.address` runs against the
  draft's base digest, so one of two clicks wins; it ends `applied` or
  `refused` with 07c's kind, or goes back to `drafted` on any other fault.
  Chat never reaches these routes (`not_via_chat.d`, "out of chat").
- **Restart.** A `drafting` row of another boot is `lost`, only where that
  boot's lease lapsed or this instance holds it (the boot sweep, and `_revise`
  after a takeover); its comment gets `draft_unavailable`, and its hold
  settles `uncertain` through issue 24's reconcile. Nothing is re-sent.
- **The run card (PR B).** The run view carries `monitor.revision_drafts`
  (`run_revise.view`) and, where a request can be made, `monitor.revision_report`
  (`run_revise.offer`: the report id, `max_requests`, `in_flight`, and `may_act`,
  false for a viewer). The offer and `request()` read one predicate,
  `requestable_report`, so the card never offers what the route refuses.
  `RunMonitor`'s `RevisionDrafts` lists the report's open comments with Draft a
  fix, and the drafts with Confirm and Discard, as plain text.

Tests: `tests/test_harness_revision_drafts.py`; the card in
`frontend/src/components/runMonitor/RevisionDrafts.test.tsx`.


## Recorded runs, load flow, and experiment plans

These tools live in `services/run_evidence.py`, `services/loadflow_summary.py`,
`services/experiments.py`, and `services/durable_conversation.py`. Each is a
catalogue entry dispatched from `services/chat_tools.py`. Each name except
`get_loadflow_summary` is in `toolsets.CONTROL_TOOLS`, so a reduced toolset
still offers it; `get_loadflow_summary` reaches a reduced toolset only through
the `results` domain (keyword `loadflow`). They require
an activated saved project (`run_project_required` or
`experiment_project_required` otherwise). The model supplies ids and typed
fields. It does not supply filesystem paths, and it does not supply the
numbers these tools publish.

### Run evidence

One run is the directory `<project>/run_evidence/<run_id>/`. Section artifacts
are written first, under `sections/<name>.json`, at most 16 KiB each. The
terminal `manifest.json` is written last, atomically, and is not rewritten.
Its presence is what makes the run terminal. A crash before that write leaves
at most a `running.json` marker and orphan sections. Each manifest section
entry stores a SHA-256 and a byte length. A later read re-checks both. A
mismatch, a missing file, an unknown section, or a still-running run returns
`evidence_unavailable` for **that** `run_id`, with a reason
(`artifact_missing`, `artifact_corrupt`, `section_not_recorded`,
`run_not_finished`). The answer stays on the requested id. The newest run and
the live network stay out of it.

Retention keeps section artifacts for the 20 newest manifests and manifest
records for 200 runs. Older section directories are removed; a later read of
a pruned section is `evidence_unavailable`. Orphaned running markers (below)
count toward the 200 and are removed with the rest. Runs are ordered by
`started_at`, or by the file's mtime when that is missing or unparsable.

A running marker is live only while the process that wrote it still owes the
manifest. The app runs one worker, so after a restart or crash every leftover
marker is read as `interrupted` with the warning `process_exited`. It has no
`finished_at` and no evidence. That reading is derived when the marker is read.
Nothing is written, so reads stay read-only. A queued job restored at boot
claims its run id again and is live once more.

A session abort ends the foreground solver monitor's log bridge, but not the
solve. The monitor keeps waiting for that solve, identified by the log queue
and thread the solver state held when the monitor started, and publishes it
once. If another solve replaces it first, the run is published `interrupted`
with `outcome_superseded`; the other solve's outcome is never attached to it.

Publishers are best-effort. An unsaved scratch network produces no record, and
a recording failure does not fail the solve.

| Source | When a record opens | Run id |
|---|---|---|
| Foreground `run_simulation` / `run_ac_pf_stage` | `start_foreground_run`, then `publish_foreground_run` | `fg-<job hex>` |
| Solve queue / GridSpine | `start_queue_run` on claim, `publish_queue_run` on terminal finish | `q-<job id, dashes removed>` |
| Adequacy / study mesh | `watch_study_run` from `routers/results.py` `_publish_study` | `ad-<study key>-<nonce>` |
| Report jobs | `start_report_run` when the report job starts running, `publish_report_run` on terminal finish | `rpt-<report id>` |

The study watcher polls for up to six hours. If the study is still running at
the deadline, the running marker stays and no terminal status is invented.

Statuses are `running`, `completed`, `failed`, and `interrupted`.
`list_project_runs` pages newest first (default 10, maximum 50) and accepts
an optional status filter. `get_run_evidence` returns warnings, the error,
software-computed metrics as `{value, unit}`, and each section's
availability. Pass `section` (lowercase snake_case, from that list) for the
stored JSON. An unknown id is `run_not_found`.

`compare_project_runs` computes `delta = run − baseline` from recorded
metrics only. Both runs must be `completed`, share a mode, and share an
input fingerprint. `allow_input_changes=true` still compares when the
fingerprints differ and sets `inputs_differ=true`. Any other mismatch
returns `comparable=false`, an empty `deltas` object, and
`incomparable_reasons` (`run_not_completed`, `mode_mismatch`,
`mode_unknown`, `fingerprint_mismatch`, `fingerprint_unknown`). A metric
missing on one side, or stored in different units, is listed in
`unmatched_metrics` and left unestimated. `delta_pct` is null when the
baseline value is zero. The two ids must differ. Optional `metrics` accepts
1–20 recorded names. Comparing a run whose section artifacts fail
verification returns `evidence_unavailable` for that run.

### Discussed run

`discuss_project_run` binds the chat session's `discussed_refs` after
`get_run_evidence` succeeds for `run_id` (and for `baseline_run_id` when
that argument is set). The binding stores project, run, status, mode,
fingerprint, and whether evidence is still available. Optional `results_tab`
is stored as `source`. Optional `section` is stored as given.

`open_ui` defaults to true and emits a `ui_event` with `kind=open_run_result`
so the Results chrome selects that run and the optional tab. The event
carries identifiers. It leaves the live network's inputs where they are.
`open_ui=false` returns `{ok: true, discussed, ui_navigated: false}`.

When the episode has a durable parent thread, the same identifiers are
patched onto `refs.discussed` with generation compare-and-swap
(`durable_conversation.set_discussed_run`). That patch does not bump the
thread generation. Omitting `baseline_run_id` clears a baseline previously
stored on the thread.

`resume_episode` drops the previous episode and its approvals, mints a new
session, and copies `refs.discussed` onto that session's `discussed_refs`.
When the run is still readable under the current project ACL, status, mode,
fingerprint, and `evidence_available` are refreshed from `get_run_evidence`.
When that read fails, the durable identifiers alone are restored. Export and
later turns keep that run without another `discuss_project_run`.

`export_run_evidence` writes one run as a JSON agent-export chip. Omit
`run_id` to export the discussed run. With no `run_id` and no discussed run
the error is `discussed_run_required`. Download the chip with
`get_file_delivery`.

`discuss_project_run` and `export_run_evidence` are write-tier. Expert mode
leaves write-tier tools uncarded. Guided mode cards every write, and
`AUTO_APPROVE_TIERS` never includes `write`.

### Current view (live-voice 03a)

Each admitted turn records the view it was asked from in the durable thread's
`refs.current`, through `durable_conversation.record_current_view`, called once
in `loop.py` after the turn has passed every refusal and its user message is
kept. The loop reads the bound thread's generation before `session_init`
(`current_view_generation`) and passes it on; the write re-checks it under
`_LOCK`, so a rebind during the turn, an obsolete utterance or an unreadable
start generation records nothing. `refs.discussed` is never
touched by it: what the user is looking at and the run under discussion stay
distinct, and a resumed episode keeps both.

The record is built from the request's `ui_context`, which is client input.
Every value is checked on its own: `panel` and `results_tab` against
`SAFETY_PANEL_ENUM` and `RESULTS_TAB_ENUM` (a tab only under Results), run ids
against the run id pattern, `section` against a bounded id pattern, `source`,
`scope` and `mode` against closed sets, the window as two whole numbers in
order, and the asset as a known component class plus a bounded name. A value
that fails is dropped. `at` is server time.

The write never refuses or delays a turn: no context, no bound thread, another
episode, a stale `generation`, another replica, or a disk or JSON error writes
nothing and returns False. It does not bump the generation. The loop holds no
session or provider lock at the call; the function takes only `_LOCK`.

`get_file_delivery` also returns `expires_at`: for an `agent_export`, the last
instant the download is served (`uploaded_at` + 7 days, as
`upload_service.refuse_expired_delivery` measures it); `null` for every other
kind, which never expires.

### Current load flow

`get_loadflow_summary` ranks lines and transformers on the current solve. It
uses the same source selection, dispatch-freshness gate, rating (`s_nom_opt`
for an extendable branch, otherwise `s_nom`), and snapshot weights as the
Load flow tab. The default list is 5 branches, the maximum is 25, and the
payload is trimmed to stay under 3800 characters.

The native `GET /api/results/loadflow-view` uses this same oracle for branch
tables, loading chart points and CSV. It requires recorded exact solve-input
provenance; input drift or missing provenance requires a new solve. Both ordinary
chat summaries and native projections refuse that drift. The UI projection caps
rows and unavailable entries at 500 and chart series at ten branches × the first
800 selected snapshots, with visible truncation; full-window statistics are not
downsampled. Unknown ratings and unaligned AC convergence are unavailable.

`GET /api/results/run-view` reads owned retained evidence and an optional owned
baseline reference. Missing/corrupt sections remain unavailable. A section kept as a
`not_kept` stub (`{status, reason, bytes}`: a multi-period or price-less digest, or
a section over the 16 KB cap) lists as unavailable with its reason, and every read
of it (run view, export, `get_results` with `run_id`, checked reads) refuses with
that reason and `section_status: not_kept`, never its bytes as data. No live fallback,
input restore, arbitrary historical slicing or implicit comparison is performed.
The Results chrome shows the source; per-turn UI context carries only source
identifiers/window positions, fenced as untrusted hints. Tools re-read evidence.
The source-bound current walkthrough adapter covers branch loading in Expert;
historical walks use available sections and explicit Next. Other current tabs and
historical harness completion ACKs need their own source adapters. Guided tours
report that gap without switching modes. See the
[CP-03 implementation boundary](../../../.scratch/chat-companion/issues/03-source-navigation.md).

Peak utilisation is the larger terminal flow divided by `rating * s_max_pu`.
`source=lopf` (the default) is an active-power proxy: the larger of `|p0|`
and `|p1|`. `source=ac_pf` uses apparent power where reactive flows exist
and excludes unconverged snapshots. `claims.full_ac_thermal_compliance` is
false: the summary has no N-1 check and no voltage limits. An unsolved,
stale, running, infeasible, or failed solve returns `status: unavailable`
with a typed `unavailable_kind`. Branches with a missing or zero rating, or
with no flow data, appear in `skipped` and stay out of the ranking.

`ui_open_panel(panel_id='results', results_tab='loadflow')` takes optional
`loadflow_source`, `window_from`/`window_to` (both or neither) and
`highlight_branch` `{component: Line|Transformer, name}`, normally copied from
the summary's `ui_reference`. With any of them, `harness/navigation.loadflow_target`
reads the view once: an unavailable view refuses `loadflow_view_unavailable`
(with its `unavailable_kind`) and a branch outside the network refuses
`unknown_branch`, both with no event. The model's result says whether the
branch is ranked and shown; a skipped branch (no rating, no flow data) is
neither loaded nor unloaded. `navigation.issue` repeats that read under the
guard that issues the ACK, binds the view's `binding` verbatim and adds the
highlight to the ACK `target`. Without these arguments the call is unchanged.

A `run_id` argument reads a stored `loadflow` section when that artifact
exists. With no such section the result is
`unavailable_kind=historical_loadflow_unavailable`. Omit `run_id` for the
live results. `window_from` and `window_to` are snapshot indexes;
`window_from` must not exceed `window_to`.

### Current energy flows

`get_energy_flows` (`services/energy_flows_read.py`) reads the current solve's
Energy flow tab through the same `services/results/energy_flows.py` payload
the tab draws: Source → Via → Destination MWh, the largest rows first (default
12, maximum 40, trimmed under 3800 characters), the conservation check and the
window. It computes nothing of its own. `not_delivered` carries
`unserved_product_mwh` (process shortfall per load) and `unserved_mwh` (shed
load) as energy NOT delivered; neither is ever a row or a source. Before a
solve it is `unavailable_kind=not_solved`; an attribution the module cannot
prove to conserve energy is `not_established`, with no rows. Current results
only; `inputs_changed_since_solve` says when the inputs moved after the solve.
The `flows` result view (`services/result_views.py`) goes live with this tool.

### Current load shape

`get_load_shape` (`services/load_shape_read.py`) reads the current solve's Load
shape tab through the same `services/results/load_shape.py` payload the tab
draws, one view per call (`summary`, `heatmap`, `week`, `monthly`, `annual`),
trimmed under 3800 characters; `period`, `window_from` / `window_to` (the
heatmaps), `week` and `series` pick what is returned. It computes nothing of
its own. A group the network does not model, or the run cannot establish,
keeps its `not_modelled` / `unavailable` state and reason, never a missing key
that reads as zero. Before a solve it is `unavailable_kind=not_solved`; a run
whose dispatch cannot be read as energy is `not_established`. Current results
only. The `loadshape` result view (`services/result_views.py`) goes live with
this tool.

### Experiment plans

`start_experiment` writes `<project>/experiments/<uuid>.json` plus
`experiments/index.json`. The returned view has `status: "planned"`,
`executed: false`, `execution_available: false`, empty `job_ids`, and no case-execution receipts. The call
does not queue a solve or apply a change. A later slice is what advances a
case, through ordinary harness tools and approvals.

- `domain` is one of `network`, `commercial`, `reliability`, `gridspine`.
- One to eight cases. Each `id` matches `^[A-Za-z][A-Za-z0-9_-]{0,31}$` and is unique inside the plan. An optional `label` is 1–120 characters.
- Each case has 1–12 changes: `{path, value, value_type}` and an optional `unit` of 1–24 characters.
- `value_type` is `number` (finite, and not a boolean), `boolean`, `string`, or `enum`. String and enum values are 1–120 characters.
- `path` starts with an identifier of at most 32 characters, then one to six dotted segments.
- `title` is 1–120 characters. `request_id` is 1–64 characters. The same owner/project/request returns the existing canonical plan; changed payloads return `experiment_request_conflict`.
- `baseline_run_id`, when set, is stored as a string of 1–64 characters. This call does not look the run up.
- `limits` contains bounded `max_cases`, `max_tool_attempts`, `max_elapsed_seconds`, `max_cost_usd` and `failure_policy`; omitted fields receive explicit defaults. Unknown fields and invalid caps refuse. These are caps, not permission to run cases or incur charges; see the prerequisite contract above.
- `list_experiments` (`limit` 1–20) returns the newest owned plans, without case bodies, and the complete owned count. The project store caps at 100 records without discarding old plans. `get_experiment` returns cases, limits, `job_ids` and preflight state. Bad ids/missing or foreign records return `experiment_not_found`; corrupt/uncertain checkpoints or inconsistent indexes return `experiment_checkpoint_unreadable` rather than creating replacements.

```json
{
  "title": "Battery sensitivity",
  "request_id": "req-1",
  "domain": "network",
  "baseline_run_id": "run-base",
  "cases": [
    {
      "id": "case-hi",
      "label": "Higher battery cap",
      "changes": [
        {"path": "Generator.battery.p_nom", "value": 7.5, "value_type": "number", "unit": "MW"}
      ]
    }
  ]
}
```

`prepare_experiment` validates supported network prerequisites on private copies,
stores exact current/candidate input digests and warning counts, and leaves
execution unavailable. Legacy reads remain compatible; successful explicit
preflight upgrades compatible records. Old ambiguous caps must be replanned.

`start_experiment` and `prepare_experiment` are write-tier, with the same Guided confirmation rule as
`discuss_project_run`. `list_experiments` and `get_experiment` are read-tier.

New single-case submissions also carry a native fence and bounded submission
checkpoints. `reconcile_experiment` is a destructive-tier, exact-receipt-bound
metadata control: current owner/project access precedes edit-lock checks and
ordinary confirmation is mandatory. Software derives the outcome by reading
the matching native child/job/input/evidence records. A native child receipt
binds the original job/attempt; a later same-input job cannot substitute.
No-effect settlement requires a positive handler-close checkpoint before the
first effect; a free lease alone cannot prove it. Legacy/missing/corrupt proof,
lost queue receipts and source drift stay unresolved. The original reservation
and caps remain; no retry, solve, abort, activation or deletion is executed.
This does not add a checked-answer profile or a two-case adapter. See
`.scratch/chat-companion/issues/05a-uncertain-case-reconciliation.md` and the
single-case contract for the native proof and remaining-scope boundaries.

`compare_experiments` reads two distinct owned single-network-case plans in the
active baseline project without executing or refreshing their receipts. Each
current result must pass the existing exact saved/job/run oracle. Deltas require
intact referenced baseline evidence matching the frozen preflight digest and
the same prepared baseline, full horizon, snapshot/investment weights, solver
configuration, mode and objective units. Declared candidate changes are included;
failed/unavailable sources retain their own state without a fabricated delta.
The sole metric is the recorded solver objective, not certified full cost.
`export_experiment_comparison` re-reads sources and requires the inspected report
SHA256, then uses the ordinary write/lock/authenticated-download contract. An old
export is a historical report; it does not certify current evidence. No strict
profile expansion, shared two-case advancement or stop/continue scheduling is
added. See `.scratch/chat-companion/issues/05b1-case-comparison.md`.


Two prepared network cases can now share one explicitly armed plan. The version-2
parent execution ledger binds two version-1 case receipts without migrating old
single-case ledgers. Each next_call is still one separately admitted ordinary
sweep or bounded wait, never an internal execution loop. Combined attempts and
one start time/cancellation cover both cases and survive recreated chats.
A verified terminal job failure follows the frozen stop/continue policy;
uncertain, partial or unavailable effects block both policies. Explicit fenced
case reconciliation can establish matching native receipts or positive no-effects
proof, but never resets a reservation or authorizes retry. Native submissions
share one parent lease; separate case proof files preserve their exact origins.

For two-case plans, reconcile_experiment requires the inspected case_id, and
compare_experiments/export_experiment_comparison require explicit case_id and
baseline_case_id selectors for their respective two-case plans. Two distinct
cases of the same plan are allowed. The existing exact source/basis/digest export
checks still apply. No strict checked-profile expansion or broader domain adapter
is introduced. See `.scratch/chat-companion/issues/05b2-shared-two-case.md`.

LC-18 compares a base with several sensitivities in one read.
`compare_sensitivities(baseline_project_id, case_project_ids?, metrics?,
rank_by?, rank_order?, compare_case?)` (`harness/sensitivity_comparison.py`)
reads the saved base and up to 8 of its LC-17 cases (children with
`sensitivity_case.json`) as the acting user, through the results-summary
engines in `services/compare/`; a project the user cannot open is not found.
It returns, per metric, each value, the signed delta (case − base) and delta %
with the Compare view's label and unit; a case that is unsolved, out of date,
changed since branching, or on another horizon, mode or solver settings
(`experiment_comparison.basis_digests`) is listed in plain words with no
deltas. `rank_by` gives a qualified preference or no defensible preference
under a 0.1 % tie tolerance, with at most 12 `why` facts; `show` carries the
existing Compare navigation, offered only. `export_sensitivity_comparison`
writes the same report while its `comparison_sha256` is current. See
`.scratch/live-copilot/issues/18-sensitivity-comparison.md`.

## Job holds across replicas

Assistant-assurance issue 16 S2 (GK B (35) H1-H3, H9; K1-K6), in
`harness/job_holds.py`:

- The lease. The process that owns a hold record (`owner_replica_id`,
  `security.replica_id()`: pid plus boot nonce, so a restart is a new owner)
  writes `lease_until` = now + `runner.LEASE_SECONDS` (90 s). One renewer
  thread per process (`ensure_renewer`, started on the first hold write and
  keyed by pid, never at import, so a preload fork starts its own) renews every
  30 s with `UPDATE ... WHERE id AND owner`: a row cleared elsewhere is logged
  "job hold lost" and never written again. Every exception in a tick is caught;
  the next tick tries again.
- Another owner's row holds while its lease runs. Once lapsed, it clears by its
  tool's worker kind (`JOB_KINDS`, one entry per job tool): `inproc` and
  `inproc+solver` work died with its owner and clears; `queue` work (a
  `solve_jobs` row) clears only when that row is terminal (a restart's
  `reconcile_on_boot` marks a dead owner's running job `interrupted`), or, with
  no job id, when no live row of its kinds was enqueued from a tool timeout
  plus one lease before the hold opened. A missing job row, an unknown tool or
  a failed read holds; the repeat card still releases it.
- Every clear of another owner's row is a compare-and-delete on (id, owner,
  lease_until), so a renewal that lands first wins. The renewer also sweeps
  other owners' lapsed rows by the same rules. Nothing clears on boot.
- A NULL lease is an S1 replica's row, live during a rolling deploy. It lapses
  `NULL_LEASE_BOUND_SECONDS` (1 h) after the later of its opening and this
  process's start: an S1 hold has no finite end, so the bound rests on how long
  a deploy keeps an S1 replica running, not on hold length.
- Clock. Renewal and lapse compare `time.time()` on different replicas, so the
  replicas must share wall time (NTP). A replica whose clock runs ahead by more
  than the 60 s between the last renewal and the lapse can clear a live
  owner's in-process row early; the queue window allows one lease of skew.
- Renewer stall. A renewal that hangs longer than 60 s (a stuck DB call, a
  long GIL stall) lets a peer read the lease as lapsed and clear a live owner's
  in-process row; the owner's own chat keeps its hold. On SQLite a renewal waits
  at most the 30 s busy timeout (`db/session.py`); on Postgres nothing bounds
  it: no `statement_timeout` is set, only the pool's 30 s checkout wait.
- A queue record whose job id names no `solve_jobs` row (the row was deleted,
  or the id is no queue id) holds until its repeat card is approved.
- Residuals. A lapsed in-process solve may leave its cbc/glpk child running:
  CPU spent with no one to read the result (K1). A dead orchestrator thread
  (run_decision_study, campus_apply_island_cuts) may leave the per-case solves
  it queued to run out. Neither writes the held operation's result.
