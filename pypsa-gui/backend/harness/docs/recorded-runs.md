# Recorded runs, load flow, and experiment plans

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

A chat sensitivity step (live-voice 24) is ONE driver step of the investment
case's sensitivities, re-solved on a copy of the saved project. Its row's
metrics are the step's absolute post-tax NPV and IRR, never the base case's;
its `step` section states the driver, side, the server's step and mode, the
basis (`absolute`), `base_case: false`, the base and step assumptions hashes
(`assumptions_digest`) and the saved input fingerprint the card bound. A
stale, failed, refused or stopped step publishes its outcome row (`failed` or
`interrupted`, a `sensitivity_step_*` kind) with no metrics and no sections.
The Results panel's ten-step chain still records no run evidence.

| Source | When a record opens | Run id |
|---|---|---|
| Foreground `run_simulation` / `run_ac_pf_stage` | `start_foreground_run`, then `publish_foreground_run` | `fg-<job hex>` |
| Solve queue / GridSpine | `start_queue_run` on claim, `publish_queue_run` on terminal finish | `q-<job id, dashes removed>` |
| Adequacy / study mesh | `watch_study_run` from `routers/results.py` `_publish_study` | `ad-<study key>-<nonce>` |
| Report jobs | `start_report_run` when the report job starts running, `publish_report_run` on terminal finish | `rpt-<report id>` |
| Chat sensitivity step (`run_investment_sensitivity_step`, kind `ic_sensitivity_step`) | `ic_sensitivity.queue_step` when the card's job is queued; the step's job publishes on terminal finish (`run_step`, `job_cancelled`) | `ics-<nonce>` |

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
[CP-03 implementation boundary](../../../../.scratch/chat-companion/issues/03-source-navigation.md).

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
- A `commercial` plan, or a change whose path starts with `commercial`, `finance`, `business_case`, `investment_case` or `settings` (also under `solver_config.`, case-insensitive), is persisted but never runs: no isolated commercial recalculation is reachable from chat. The one exception is described below (commercial sensitivity cases). Its view carries `unsupported: {error_kind, reason}` and stays `planned`; `prepare_experiment`, `advance_experiment` and a brief's `start_experiment` step refuse it with `experiment_domain_unsupported` before writing anything, and a comparison reads it unavailable.
- A `reliability` plan, or a change whose first segment is `reliability`, `adequacy`, `voll`, `ens_cap_permyriad`, `target_lole_h`, `mc_draws`, `site_archetype` or `redundancy`, or starts with `scuc` or `reserve_` (whole segment, also under `solver_config.`, case-insensitive), is refused the same way with its own reason: no isolated path applies a reliability setting change to a case. `services/experiments.py` `UNSUPPORTED_DOMAINS` holds one row per domain; commercial is checked first. GridSpine still reads `experiment_adapter_unavailable`.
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

#### Commercial sensitivity cases (live-voice 24 PR-B)

A `commercial` plan of ONE case with ONE change at `commercial.sensitivity.<driver>`
(`value_type: enum`, value `low` or `high`; a driver of `services/finance/sensitivity.py:DRIVERS`)
is the one commercial shape with an adapter (`services/experiments.py` `commercial_step`,
`harness/experiment_commercial.py`). Every other commercial shape keeps `experiment_domain_unsupported`.

- `start_experiment` refuses an unknown driver (`experiment_commercial_unknown_driver`), a non-enum
  value such as a free numeric step (`experiment_commercial_numeric_step`) or another side
  (`experiment_commercial_unknown_side`) before writing anything.
- `prepare_experiment` goes through the Results panel's guards (`ic_sensitivity._binding`, each
  refusal its own `ic_sensitivity_*` kind) and freezes the saved input fingerprint and the investment
  case's assumptions hash in the preflight (`baseline.kind: investment_case`). A recorded-run baseline
  refuses (`experiment_baseline_unavailable`). A later edit, or a guard that refuses on content
  (unsaved, no case, case stale, campus), reads the preflight `stale`; a busy or held binding
  (`ic_sensitivity_network_busy`, `ic_sensitivity_case_running`) or an unreadable saved project reads
  `{status: unchecked, reason}` (could not check). Neither is current, so advance refuses both.
- `advance_experiment` arms the ledger (`commercial-sensitivity-case-ledger`) and offers exactly
  `run_investment_sensitivity_step {driver, side}`, then the bounded `wait_for_job`. The step still
  shows its own card; a declined card queues nothing. The attempt is recorded before the handler runs,
  so an interrupted or repeated submission is never replayed; reconciliation does not apply.
- The case completes only when its `ic_sensitivity` job completed and its `ic_sensitivity_step` run
  evidence is intact and binds the preflight: the same key, driver, side and server step, basis
  `absolute`, `base_case: false`, the frozen base assumptions hash and input fingerprint. An aborted,
  failed or stale step reads `failed` with no values.
- `compare_experiments` pairs only two commercial cases (protocol `commercial-case-comparison/1`,
  NPV and IRR deltas) on the same prepared baseline; a commercial case beside a network case is
  `comparison_kind_differs`. Its `delta_pct` is `delta / |baseline| * 100` (null for a zero baseline or
  when not finite), so a gain on a negative NPV reads positive. This differs on purpose from the
  network pair's objective `delta_pct` (`harness/experiment_comparison.py`) and run evidence's
  (`services/run_evidence.py`), which stay `delta / baseline * 100`, signed: a solver objective is a
  cost and does not change sign, while an NPV often does.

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
