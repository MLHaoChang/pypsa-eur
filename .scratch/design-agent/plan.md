# CX-163-r1: first design agent

## Decision and boundary

Build one durable design-agent run for a user-approved goal.  It takes a
typed goal and limits, works on a private scenario, and returns either one
engine-checked design or a typed unmet/blocked result.  It never edits the
open project before acceptance. Implementation starts after owner approval.

The recommended control model is a typed, fixed state machine with the model
choosing only among the next declared steps.  Free-form tool choice is too
hard to bound and reproduce.  `assistant_tasks.start_task` already validates
ordered steps, references and ordinary catalogue tools
(`pypsa-gui/backend/services/assistant_tasks.py:704-753`), while harness runs
write their stage and gate in native code (`assistant_tasks.py:786-789`).
Reuse those seams with one new run profile.

## What exists and what is missing

* Durable task JSON is owner/project scoped and idempotent by request id
  (`assistant_tasks.start_task`, lines 758-783); `get_task` advances and
  re-reads runs (`assistant_tasks.py:1173-1181`).  Lost waiting jobs become
  `uncertain` on recovery (`assistant_tasks.py:1813-1834`).
* A finished job can continue once after a closed tab/restart, but the
  continuation carries no approval (`harness/continuation.py:1-12,24-38` and
  `assistant_tasks.due_continuations`, lines 1837-1848).  Cards still need a
  click.
* Goals have a durable event-log trajectory, bounded unattended rounds, and
  user-only resume (`harness/goals.py:1-20,77-151`).  `after_turn` pauses or
  blocks on budget, uncertainty, review, errors, or a card
  (`goals.py:217-267`).
* Confirmation, access, saved restrictions, locks, and per-turn/session/daily
  budget gates already exist (`harness/confirm.py:49-75`, `access.py:14`,
  `restrictions.py:145-176`, `budget.py:103-173`, `approvals.py:105-152`).
  They are authorization and accounting, not a typed design-agent contract.
* `assurance_scope.RequestScope` is strict typed input with bounded profiles,
  entity, metrics, windows, cost basis, evidence and comparison IDs
  (`harness/assurance_scope.py:23-65,75-120`).  `assurance` has checked
  drafts/receipts (`harness/assurance.py:61-167`), and `publication.export`
  emits the same validated answer/evidence (`harness/publication.py:20-88`).
* The engineering chain already runs the no-addition baseline, bounded
  upgrade search and compliance. Reuse `services/integrated_design/engine.py`
  `design` and `_compliance`, `search.py` `search`, and `grid_checks.py`
  `run`. The engine explicitly returns `NOT_VALIDATED` from `design`.
  `job.py` `execute` copies inputs, checks write access, and stores its
  result. `store.py` `read` rechecks fingerprints. Use the existing
  `services/project_registry.py` `create_scenario` for the agent's copy.
* The optional reviewer is read-only, receives only a fenced packet, has no
  tools, and can only pass/withhold (`harness/reviewer.py:19-79`); it is not
  the numerical check.  The missing piece is a mandatory native recalculation
  and exact-design comparison before publication, plus one task-page view of
  goal, progress, questions and result.

## Proposed typed contract and workflow

Persist `DesignAgentSpec` in the task run: `goal` (typed objective and target
metric), `template`, immutable input fingerprint, `allowed_changes` (typed
path, unit, lower/upper bound), `limits` (`max_elapsed_seconds`,
`max_model_tokens`, `max_engine_attempts`, `max_cost_usd`), and
`failure_policy=stop`.  Reject unknown paths, unit mismatches, NaN/inf,
non-finite bounds, lower > upper, and limits outside server ceilings before
creating the task.  Store the accepted spec and revision; do not trust later
model text.

Stages are fixed and typed: `intake -> baseline_solve -> propose -> solve`
(`solve` may loop only while attempts/time/cost remain) `-> exact_grid_check
-> independent_check -> result|unmet|blocked`.  The model may select one
allowed proposal or ask a typed question; it cannot add stages, tools,
changes, or limits.  Each transition writes a task checkpoint and native
receipt through the existing task lock/save path (`assistant_tasks._save`,
`_advance_run`, `run_model`), and is resumed through `get_task`/`resume`.

At intake, read the active template and facts on the private scenario, then
freeze the baseline fingerprint. Recheck the baseline and the expected
candidate revision before each effect (the existing input gate
does this in `_gate_now` and `_inputs_moved`, `assistant_tasks.py:933-956`).
The engine searches the allowed design catalogue for least investment. The
model can request another permitted engine action or clarification. It neither
ranks candidates by prose nor computes numbers. Apply approved bounded writes
only to the scenario copy.  Every engine result is read back; a missing, stale, or contradictory
receipt is `blocked/needs_review`, never a successful number.

Identity is explicit: `baseline_input={project_id, input_digest, revision}`;
`allowed_revision` is the only permitted mutation set; and each candidate
stores canonical payload/digest, scenario revision, solved-network artifact
digest, units, time basis, engine version and effective settings.  Baseline
checks compare only baseline_input. The solve records the candidate and
artifact digests. The grid check matches both, then records its receipt.
Publication matches the candidate, artifact and grid receipt digests. A new
approved candidate revision passes with its own receipts. An artifact change
within the same scenario or a grid receipt mismatch blocks publication.

## Limits, failures, restart, and ownership

The user who owns and can edit the saved project may start a run; ordinary
project ACL/lock checks remain authoritative (`assistant_tasks._authority`,
`_may_write`, lines 140-169 and 920-934).  The existing run page surface is
`routers/chat.py:2386-2450` (`run_view`, present, pause, resume, stop); the
agent page should extend that projection rather than inventing a second task
API.  A viewer may inspect a task but
cannot start, resume, accept, or apply it.  The task's scenario/project id,
owner id, input fingerprint and spec revision are checked at admission and
worker pickup.

* Time, model-token, engine-attempt and money caps are hard stops.  The
  runner reserves the maximum model charge before dispatch, settles to reported
  usage, and returns `blocked/budget` without a new call if authorization or
  pricing is missing. Reuse `harness/budget.py` `_turn_budget_block`,
  `harness/run_model.py` `rate`, and `services/run_envelope.py`
  `reserve_engine` and `settle_engine_solves`. Persist the deadline across
  restarts. The earlier of the approved deadline and 24 h governs the chain.
  Cancel the in-flight job where supported and keep its settlement state.
* A card, changed inputs, lock loss, unavailable provider, failed read-back,
  uncertain worker, or stale check pauses/blocks before the next effect.  The
  user can inspect and resume only after the current gate is satisfied;
  `resume` already refuses cancelled tasks and card pauses
  (`assistant_tasks.py:1190-1235`).
* Engine error: retain the immutable attempt receipt, mark failed, and try
  the next fixed recovery step only if policy and caps permit.  Timeout or
  worker loss is `uncertain/needs_review`, not a retry; `_reconcile_lost`
  provides the restart precedent.  Cancellation stops future effects and
  reports what was verified (`cancel_task`, `assistant_tasks.py:1279-1335`).
* Use `owner/project/request_id/spec_digest` as the durable idempotency key;
  one record owns scenario-copy creation, dispatch, budget reservation and
  settlement.  After any crash, reconcile by read-back of that record and
  native job receipt before acting; an unknown effect is uncertain and cannot
  dispatch a second action.  Every transition is an atomic checkpoint.
  Adoption is separate: approval carries `task_id`, candidate digest and live
  destination revision; compare-and-set both destination and scenario
  revisions in one transaction, refusing concurrent adoption or drift.
* Goal unmet after the allowed search is a successfully persisted
  `unmet` terminal result containing the best checked candidate, target,
  limiting metric, attempts, and next human action.  It is not converted to
  pass by the qualitative reviewer.

## Mandatory exact-plan grid verification

The accepted candidate is serialized as a canonical typed design and its
scenario input fingerprint.  `exact_grid_check` must independently load that
scenario, apply no new design choice, run the grid engine on exactly those
assets/settings, and read back the required grid metrics and units.  It
refuses if candidate digest, scenario revision, solver inputs, period/window,
or engine receipt differ.  Reuse checked calculations and scope validation
(`harness/calculations.py`, `assurance_scope.validate`) and the existing
current-result/rerun guard (`harness/run_lifecycle.py:34-162`).  A grid check
failure is `blocked` or `unmet`, never an approximate pass.

`independent_check` is a separate native worker/provider context.  It receives
only the frozen design, engine receipts, target, and limits; it recalculates
the required metric and checks units, bounds, conservation and target.  It
must not receive the proposing model's hidden chain-of-thought, must not use
tools to repair evidence, and must withhold on disagreement.  The existing
reviewer can check qualitative interpretation after this gate, but cannot
replace it (`reviewer.review`, lines 19-79).

## Worked microgrid examples

Use the hybrid `eh_microgrid` template with a strict cap of 3 h loss of
load per year, a three-hour deadline, a fixed model budget and locked gas
engines. These figures are synthetic test expectations. “99% reliability”
first needs the user to name the reliability metric and time basis.

1. The baseline receipt gives 6.4 h/yr. The copied scenario's candidates keep
   the gas fleet fixed and use the allowed diesel, battery and renewable choices.
2. Battery A costs €0.8m and has a 2.4–3.5 h/yr interval. Battery B adds
   4 MW / 16 MWh, costs €1.1m and has a 2.0–2.6 h/yr interval. The engine
   selects B as the least-cost proved candidate within this bounded set.
3. The grid check reads the exact B network revision and returns each required
   metric and its target. The independent worker repeats the reliability,
   investment and grid checks against that same revision. The task page shows
   B with the engine receipts and asks the user to adopt the scenario.
4. If the area or investment bound rules out B, the known baseline misses and
   A is undecided. The task stops and explains the limiting bound and the
   judged interval. It keeps the result as a scenario with the existing project
   untouched.

## Packages, evidence, and estimates

1. **Resumable baseline (useful alone).** Extend `services/assistant_tasks.py`
   and `routers/chat.py` task view to create one scoped scenario, run only the
   existing no-addition baseline, and publish a durable `baseline_only`
   terminal receipt (`input_digest`, scenario pointer/revision, artifact,
   engine/settings/time-basis metadata). No recommendation, candidate
   publication, or adoption control exists in this package. About 300–450
   lines plus restart, owner, budget and route tests. Journey: POST start ->
   GET `/runs/{id}/view` -> close/reopen -> same baseline receipt and exactly
   one solver dispatch -> present. User can inspect/export the baseline or
   wait for later packages; it cannot change the project.
2. **Bounded candidate and verification.** Extend the profiled stages in
   `services/run_profiles.py` and job steps in `services/integrated_design/`.
   About 250–450 lines plus exact receipt and fallback tests. App, GK A2
   and Security review. The user receives one checked candidate, unmet
   result or reason to resume. Add each template through its checked
   registry contract. Unsupported templates name the missing engine input.
3. **Scenario adoption and task details.** Extend `routers/chat.py` and the
   existing task monitor. About 200–350 lines plus API and browser checks.
   App and UX review. One revision-bound adoption can succeed. A competing
   adoption, a restart after dispatch, or a stop after settlement before
   publication cannot make a further change to the project.

Planning estimate for one microgrid run: 10–30 min, 3–12 engine attempts,
80,000 model input and 8,000 output tokens across bounded calls (illustrative
rates $3/$15 per million imply $0.36). Admission uses confirmed provider
rates and the approved spend limit; record phase times and usage. Estimates
do not set production limits.

## Later measured model recommendation
The task start page shows the recommended app preset, tested families, last
evaluation date and estimated cost; the view records preset/model per attempt.
Reuse `harness/run_model.py` `record`/`resolve` with `backend/presets.json`.

Defer this to the later measured packages. Rank eligible models by
engine-verified completion and correct stops under the same case set and
limits. Break ties by completion time and spend.
Measure each model against the same template, frozen engine inputs, exact
case revisions and tool set. Publish pass counts and failure modes rather
than inferring parity from wording. Keep a previous model recommendation
only for the tested configuration. Re-run the suite before recommending a
new model/version and whenever the instructions, tools or decision gates
change. Retain the run's chosen model with its receipt.

## Verification and open questions
Boundary tests are exact red/green pairs: (1) baseline-only second GET after
restart dispatches zero additional solves and returns the same receipt; (2)
out-of-bounds proposal red, bounded proposal green; (3) changed candidate
revision red, legitimate new revision green; (4) same-scenario different
artifact red, matching artifact green; (5) grid receipt drift red, matching
receipt green; (6) crash after dispatch before checkpoint reconciles without a
second action; (7) concurrent adoption gives CAS to one caller; (8) stop after
settlement leaves no publication. Add one real `eh_microgrid` run under
declared caps, judged only by engine receipts, and a close/reopen browser
trace. Defer provider/model comparison until the measured package.

Questions for the owner (recommendations first):

1. **Should the first profile be `eh_microgrid` only (recommended),** or all
   templates? Microgrid keeps the adapter and evidence surface small; the
   typed registry can add templates later.
2. **Should adoption retain and select the checked scenario (recommended),**
   or copy its checked changes onto the original after a revision check?
   Retaining the scenario gives the user both versions.
3. **Should three hours be the prefilled deadline (recommended),** or
   require an entry on every run? Show the deadline on the grant and apply
   the 24 h ceiling to the full chain.

## Evidence for implementation review

Require the schema diff, a failed-then-passing fake-provider test, one
restart trace, one exact-grid mismatch refusal, one real `eh_microgrid`
receipt and a browser trace of explicit adoption.
