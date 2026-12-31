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
  experiment_commercial.py one commercial sensitivity case: the carded IC step, its wait and evidence-bound completion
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
  restrictions.py revisioned personal saved-project tool restrictions; fresh admission/pickup checks, no grants; the open project and each one the call names count together, the strictest rule and lowest role first
  named_projects.py which argument of a non-read tool names a project (changes, only reads, creates); `tests/test_named_projects.py` fails on a tool in no table
  approvals.py    every card's asked/decided record per owner and session; an approval that cannot be recorded does not run
  eventlog.py     the session event log: every model-visible input, append-only per owner and session; derive_messages, fork, torn-tail repair; the source of truth (the deque is its fold, a chat not in memory is rebuilt from it, interrupted turns are read off it, also read-only by the durable thread's restart reconcile, chat.jsonl is its projection)
  replay.py       fork a recorded session before one turn and run that turn again on another provider (smoke/replay_session.py)
  mcp_server.py   local MCP exposure (issue 11): the protocol behind /api/mcp (routers/mcp.py), the exposed catalogue, one `mcp-` chat session per agent, the per-launch token, the cards waiting in the panel
  mcp_client.py   external tools from admin-listed MCP servers (issue 19): the server list, the stdio and HTTP JSON-RPC client, the per-session tool list and tiers, the dispatcher
  goals.py        a goal with a round budget: set/pause/complete, what stops it after a turn, the per-turn goal block (rounds run in loop.run_turn)
  ratelimit.py    the /stream token bucket
  turn_pool.py    the places for running turns: a turn steps on its own thread allowance and is refused (`chat_server_busy`) when the server or the user has no place left (CHATBOT.md, "How many chats can run at once")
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
- Timed-out writes (issue 46). An issue 11 S3 write hold on a saved project is
  a record too. Another chat's call of that tool on the project is denied, and
  the hold is never adopted there, so its late result and ids stay with the
  chat that made the call. The worker's done-callback deletes the record for
  every chat, and time alone never does. A record whose owner stopped renewing
  it (a restart) clears once its lease lapses, because a write is in-process
  work.

## Feature reference

Read the section a change touches, not the whole set. Each file is one feature's reference, moved out of this README so the contract stays short:

- [`docs/edit-cards.md`](docs/edit-cards.md): Edit cards (LC-04).
- [`docs/harness-tools.md`](docs/harness-tools.md): The harness tools.
- [`docs/durable-tasks.md`](docs/durable-tasks.md): Durable assistant tasks and file delivery.
- [`docs/recorded-runs.md`](docs/recorded-runs.md): Recorded runs, load flow, and experiment plans.
