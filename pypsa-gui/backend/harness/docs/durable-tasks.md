# Durable assistant tasks and file delivery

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
[prerequisite contract](../../../../.scratch/live-voice/experiment-prerequisites.md).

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
  harness started the loop (beyond the loop's own hold), a save of a settings
  file the loop read, or a study rule newer than the loop
  (`study_state.edited_since` on the loop's whole record) settles it not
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
  `settings_digest` is the canonical digest of the validated island sidecar
  with what the solve reads from the campus file: its nominal frequency and the
  steady limits that the two files hold differently (`island.with_campus`).
  No sidecar, or one that does not validate or whose campus file cannot be
  read, leaves the step `unfrozen`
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
  - `mg.island.frequency` (h): the hours, of all hours of the plan, that fail
    the frequency check of the run's own campus run, each (period, hour) once and named, not
    weighted, with that basis in the gate record (M11, C5); no evidence once
    the island sidecar is newer than the judgement (B6).
  - `mg.tie.open`: `open`, `closed` or `no_tie` on the live network (M12). A `no_tie` row names, as detail, each untagged internal link read as the island's own feeder (SH 54). An `open`, `closed` or `no_tie` row also carries, as detail after any carrying ties and that warning, the `idle_warning` naming each supply the island sidecar does not list that sits on an island bus and is never available (`p_max_pu` 0 in every hour), left out of the mainland check (SH 56); it is present only when there is such a supply.
  - `mg.critical.tagged`: `tagged`, `none` or `mismatch` (M12).
  - `mg.fuel.autonomy`: no evidence while the fuel tank's size is assumed, as in
    the templates (`not_checked`), or not entered; an entered size passes or fails (FUEL-TANK-1).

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
    `grid_code_unreadable`, never the default); a FAIL names the unit, its ΔU, the limit and the ΔU of
    each start method the screen knows; an unknown
    row with no fail is no evidence, and its reason names the units with no motor data and the computed starts;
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
- **The aged solves (`eh_ipp_hybrid@4`, E5-21).** The investment case solves each
  side again with aged solar and wind, so @4 grants `run_investment_case`
  `baseline_solves: 10`. Its budget is the hard cap of 20 solves; the worst case
  ((1 + 2 rounds) x 11 + 2 forks = 35) is above it, and a case that finds too few
  left states the ageing as not established. @1 to @3 grant none of them.
- **The aged solves of a site or concentrator run (E5-21).** `eh_site@8` and
  `eh_concentrator_staged@3` grant `baseline_solves: 10`: the baseline's two and,
  for each side, two loss points and, where the aged side misses a yearly target,
  the refused solve and one at full output without the targets. The case is
  admitted when the baseline's two fit and reserves what is left of the ten. The
  concentrator's budget is the hard cap of 20 (its worst case is 33). Earlier
  versions grant 2: their case solves the baseline only and states the ageing as
  not established, unless the aged solves are cached.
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
    `grid_readiness_limits.json`) and the common-cause groups
    (`solve_capture.captured_only()`: a contingency rule reads them, but they
    are no sidecar, so only a rule that uses them puts them in the compare,
    through the exact fingerprint). The directory is written under a temporary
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
    the new solve's own results. Of the older state it carries over only the
    finished Energy Hub study record; while a study runs, the finished one on
    disk stays.
  - **Write-back.** Under the project's locks, the result is saved to the
    project only when the full identity (exact fingerprint, edit counter,
    sidecar sha256) still equals the capture's. Otherwise nothing is written,
    and the job records `capture.applied: false, reason: inputs_changed`.
    Sidecar writers (campus and island routes, the island-cuts apply loop,
    grid limits) hold no context lock, so the compare and the save are not
    atomic for sidecars: after the save, still under the locks, the sidecars
    (and, with a contingency rule, the common-cause groups) are hashed again, and any change also records `applied: false,
    inputs_changed` (the saved network then sits beside the newer sidecar,
    and is not the run's evidence). Only `applied: true` counts: the
    `solve.*` gate facts read anything else on a captured job as no
    evidence, so the run stops for the user, and the run evidence's summary
    names the capture. The config saved is the project's own at that moment,
    not the job's: the compare showed they agree on everything the solve
    reads, so a finance or business-case edit made meanwhile is kept. A
    pending market-pack pin is written beside it; if that write fails, it
    stays pending.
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

Open-web research is also gated per send (LG-21, `harness/providers/research_egress.py`):
the deployment env `PYPSA_GUI_RESEARCH_OFF`, the super-admin
`live_fetch_settings.research_suspended` and the org's
`organizations.research_fetch_enabled` (off by default) are read before each
send. A refusal makes no request, the step reads `switched_off` (kind
`research_switched_off`, with its `switch_key`) and the run goes on. Each send
carries the reviewed host list (`research_hosts.json`) as `allowed_domains`.
Results whose final host is not exactly on it are dropped and named on the
step (`off_list_hosts`). An attempt row and an outcome row go to
`live_fetch_audit` (channel `research`).

The turn's provider is `ResearchProvider(ReservingProvider(base), spec, hosts=, gate=)`; each send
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
