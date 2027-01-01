# CX-163-r1 — owner opening and plan

You type a goal such as “reach 3 hours of loss of load a year without changing
the gas engines”. The app asks only for missing facts, shows limits and price,
and asks for one “Approve and run unattended” click. It runs the existing
Guided study and shows progress on its existing run page. It checks the site as
it is, searches offered design sets, checks the chosen design on the grid, and
shows exact changes before the existing “Use this design” click. It never
changes the open project by itself.

The first useful package is a generic chat start for every template supported
by integrated design, with `eh_microgrid@1` as the first full test, plus the
integrated-design step, ending on the existing checked design page. It does
not create a second scenario system, stage list, adoption path, or model
planner. Closing the browser is fine; today a design job does not survive an
application restart (`integrated_design/job.py:execute`), so restart means
reconcile a receipt and start again, never pretend it finished.

Questions and consequences:

1. **Use the microgrid profile first (recommended):** it is already a nine-
   stage Guided run; other templates wait for compatible evidence.
2. **Adopt into the open project through “Use this design” (recommended),**
   with its existing list, fresh check and undo; a separate copy adds another
   destination and rights path.
3. **Set the chain deadline to 12 hours (recommended):** integrated search is
   capped at 8 hours (`integrated_design.engine.BUDGET_S`), the profile allows
   a 10-hour design run, and the owner allows 24 hours for the chain. Three
   hours remains a user example/goal limit, not an engine deadline.

## Existing pieces and one gap

`run_profiles.STAGES` is the fixed nine-stage graph: intake, setup, inputs,
input_gate, solve, result_gate, explore, report, handoff. `eh_microgrid@1`
already runs solve, reliability study, island check, result gate and report;
`harness/catalogue.py` currently offers chat starts only for `eh_site@2`–`@7`.
Add a generic integrated-design step to each supported profile (microgrid first)
and one native step, not a new state machine. `assistant_tasks.start_task`
validates ordered steps and request-id idempotency
(`services/assistant_tasks.py:704-783`); `run_envelope.py` grants the run from
the user’s stream card and checks every dispatch again.

Integrated design already does “site as-is -> least-cost offered design -> grid
checks of that design”: `integrated_design/engine.py:design`, `search.py:search`,
and `grid_checks.py:run`. `job.py:execute` copies inputs, checks write access
and stores the result; `store.py:read` rechecks fingerprints.
`integrated_design/take.py` builds the change list, checks it is current,
applies it, and provides undo. The chat gap is
`not_via_chat.d/claude-integrated-design-run.json`.

The model turns user words into the typed goal, asks a bounded question, and
explains native results. It never proposes units, computes figures, runs a
grid check, or adopts a design. The initial independent reliability check uses
the existing Reliability-page study (`run_profiles`/`run_eh_study`) because
integrated-design microgrid limitations can yield `NOT_VALIDATED`; only when
evidence contracts interoperate will a code-only fixed-design recalculation be
added. A model reviewer is optional prose review (`harness/reviewer.py:19-79`),
never numerical authority.

## Typed grant, stages, and limits

Persist one typed goal, metric and time basis, locked levers (gas engines stay
fixed), profile, input fingerprint, and user-visible limits. Profile validation
rejects unknown/never-tunable paths (`run_profiles.NEVER_TUNABLE`), wrong units,
non-finite values and reversed bounds. The nine profile stages own their
allowlisted tools; the model cannot add a stage, tool, lever or limit.

Only the owner’s click on the existing envelope card grants unattended work;
no tool call grants it. The grant is bound to the displayed spec digest and
one project/task. Every effect checks the allowlist, owner edit right, current
project lock and spec/fingerprint under the same write lock; lost rights stop
before the effect and again before storing its result. Delete, other projects,
external tools and adoption are outside this grant. A higher limit or wider
lever list needs a new card; stop revokes the grant immediately. Reuse
`run_envelope.reserve_engine`/`settle_engine_solves`, its `CAPS` (currently
20 solves, 20 rounds, 72 h wall and €10 research), and existing server budgets;
proposed 12-hour chain and aggregate ceilings are new policy, not current
facts.

Allow one active design run per user/project and propose a server aggregate
model/research cap of 12 hours and 100,000 input plus 10,000 output tokens per
user/day across all projects (ceilings to be approved, not current capability).
The existing daily token cap is project-scoped and defaults off
(`harness/budget.py:81-173`). Count every model call (questions, explanations,
review and retries); unknown calls consume their full reservation. Use EUR for
research and provider-confirmed rates for model spend. Durable key:
owner/project/request_id/spec_digest. One record owns grant, dispatch,
reservation and settlement. After a crash reconcile job and budget receipts
before retrying; unknown effects are `uncertain`, never repeated.

There is one original project/task by default. The engine already uses private
working copies in its own run folder; do not add a new shareable scenario or
network-copy service. Stored results remain visible to existing project
editors; the task is owner-only, and any editor change stops it. An optional
copy is a later adoption choice with the same user rights, fresh check and
undo, not a second run substrate.
Stop preserves only the best fully checked result already stored; it does not
invent a best-so-far design. At the 12-hour chain deadline, minimally extend
`integrated_design/job.py`/`store.py` to persist a fully checked incumbent
before cancelling; show “Stopped at the deadline; not proved to be cheapest”.
If none is fully checked, show no design and the measured reason. A failed or
undecided reliability result is not
“reached”. A deadline ends in `stopped` with that checked result or honest
`not_decided`/`unmet`.

## Exact design and independent check

Each stage records baseline `{project_id,input_digest,revision}` and candidate
`canonical_design_digest,scenario_revision,network_artifact_digest,units,
time_basis,engine_version,effective_settings`. Baseline checks compare only
baseline identity. Solve, grid check and publication match exact candidate and
artifact; drift blocks publication. A new approved candidate revision gets new
receipts; same-scenario/different-artifact and stale-grid-receipt pairs reject.

The reliability study runs the selected fixed design with new native draws and
compares hours, investment and yearly cost within stated tolerances. It is
application code, never a model; it sees the first result only afterwards. It
does not prove no cheaper design exists: the result says how many offered sets
were inspected. Later, a fixed-design grid check uses the same identity and
tolerance contract. Any uncertainty remains `not_decided`.

## Worked honest example

On shipped `eh_microgrid` (three diesel units, no gas engines), the app shows a
3 h/year critical-load goal. The actual integrated engine measured site-as-is
at 68.6 h/year (60.2–81.2); its grid-without-grid check failed and other checks
were undecided. The integrated-design measurements (not the Reliability-page
study) found the fixed switchboard contribution alone reaches 9.2 h/year at
the upper end as-is and about 5.5 h/year at best in 20 tested diesel/battery
combinations. This is current integrated-design evidence, not a definitive
reliability verdict: the page says “Not decided: the checked evidence is
incomplete; no design was proved” and names missing evidence. It never reports
a pass.

Measured on four cores with other work running: site-as-is about 1 minute, one
design look about 70 seconds, one grid check about 8 minutes; a search is one
engine run, not one attempt, and may inspect 38 of 80 sets under its 8-hour
cap. Full-year repetition may take longer. These are measurements, not
production ceilings.

## User journey and packages

Existing page words should be plain: start “I’ll check this site first and then look for the least-cost offered design. Nothing changes without your approval.” Running “Checking the site (1 of 9).” Question “I need X to check this; choose a value or stop.” Reached “The checked design reaches your goal. Review the changes, then choose Use this design.” Not reached “The checked designs did not reach the goal; here is the measured limit.” Stopped “Stopped at your limit. I saved only the last fully checked result.” No receipt/digest/candidate/baseline jargon appears.

Package 1 (useful alone): expose every supported profile (first test `eh_microgrid@1`) through the existing Guided run, add the native integrated-design step/grant, and link the existing task/run page to the design result page. It yields checked baseline and, when available, checked design; no adoption. Test start, grant, rights, active/aggregate caps, close/reopen reconciliation and exact page text.

Package 2: wire the reliability study as initial independent check and record native fixed-design receipts, tolerances, inspected-set count and honest undecided/unmet states. Retry only failed attempts with fresh budget; restart reconciliation never duplicates dispatch. Test altered artifacts, stale receipts, deadline, stop and uncertain worker.

Package 3: reuse `integrated_design/take.py` only. On the owner’s separate
click, it takes the existing project lock, rebuilds the plan and fresh preview,
checks the `seen` revision, pushes undo, writes the network/settings and saves,
then records the receipt. A restart reconciles or stops; it never claims an
atomic file/DB transaction. Rights loss or concurrent edit blocks. Test two
tabs, two users, fresh review, undo, and stop-after-settlement.

## AGENT-1–3 points and evidence

Use provider-neutral `harness/protocol.py` and `providers/`; measure model
choice later on identical cases. Read the consumer contract first; test a
small independent expected outcome and counterexample; keep units/time basis
exact; use affected-test mapping; preserve bounded output and omitted-coverage
notes; record durable handoff evidence; compare correctness, reopened findings,
elapsed time and usage together. Independent review inspects engine/app
boundaries, not prose alone.

Required evidence: fake-provider red/green tests for bounds, drift, restart,
rights, caps and stop; one real microgrid run; one exact receipt comparison;
one browser trace of fresh “Use this design” review and undo. No live provider
or paid call is part of this plan.
