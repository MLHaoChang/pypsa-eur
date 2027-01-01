# CX-163-r1 — owner opening and plan

You type a goal such as “reach 3 hours of loss of load a year without changing
the gas engines”. The app asks only for missing facts, shows limits and price,
and asks for one “Approve and run unattended” click. It runs the existing
Guided study and shows progress on its existing run page. It checks the site as
it is, searches offered design sets, checks the chosen design on the grid, and
shows exact changes before the existing “Use this design” click. It never
changes the open project by itself.

The first package adds a chat start for templates that have both a supported
design engine route and a native reliability check. Unsupported requests stop
before approval. The microgrid is the first full test. Eligible runs end on
the existing checked design page. It does
not create a second scenario system, stage list, adoption path, or model
planner. Closing the browser is fine; today a design job does not survive an
application restart (`integrated_design/job.py:execute`), so restart means
reconcile a receipt and start again, never pretend it finished.

Owner-approved choices:

1. **Use the shipped microgrid for the first full test.** The honest answer
   for this site today is “not reached”. The hospital depends on one feeder.
   A second test site with two feeders shows whether the goal can be reached.
   Other templates use the same entry when they meet both conditions above.
2. **Adopt into the open project through “Use this design”,**
   with its existing list, fresh check and undo; a separate copy adds another
   destination and rights path.
3. **Set the chain deadline to 12 hours:** integrated search is
   capped at 8 hours (`integrated_design.engine.BUDGET_S`), the profile allows
   a 10-hour design run, and the owner allows 24 hours for the chain. Three
   hours remains a user example/goal limit, not an engine deadline.

## Existing pieces and one gap

`run_profiles.STAGES` is the fixed nine-stage graph: intake, setup, inputs,
input_gate, solve, result_gate, explore, report, handoff. `eh_microgrid@1`
already runs solve, reliability study, island check, result gate and report;
`harness/catalogue.py` currently offers chat starts only for `eh_site@2`–`@7`.
Add one native integrated-design step to the existing supported profiles.
The template supplies input to that step. `assistant_tasks.start_task`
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
grid check, or adopts a design. Initially the reliability and result gate used by `eh_microgrid@1` judge
the goal. `run_eh.evidence` reads that run's own study. Run it on the base
first, then on the exact network artifact selected by `engine.design`, with sizes fixed.
The integrated evaluator's rank is advisory until both native checks agree.
`engine._compliance` checks the selected row. If that grid check or either
reliability check rejects it, stop and report the reason and inspected-set
count. This first package has no automatic retry of the next candidate.
The optional reviewer (`harness/reviewer.py:19-79`) reviews wording.

## Typed grant, stages, and limits

Persist one typed goal, metric and time basis, locked levers (gas engines stay
fixed), profile, input fingerprint, and user-visible limits. Profile validation
rejects unknown/never-tunable paths (`run_profiles.NEVER_TUNABLE`), wrong units,
non-finite values and reversed bounds. The nine profile stages own their
allowlisted tools; the model cannot add a stage, tool, lever or limit.

Only the owner’s click on the existing envelope card grants unattended work;
no tool call grants it. The grant is bound to the displayed spec digest and
one project/task. Package 1 shows an empty project-edit list on that card and
admits no explore-stage writes, including battery size-limit changes by the
current microgrid run or its repeat rounds. A test compares the open network
and settings before and after the run. Every effect checks the allowlist,
owner edit right, and current project lock and spec/fingerprint under the
same write lock. Lost rights stop the effect or prevent storing its result.
Delete, other projects, external tools and adoption are outside this grant.
A higher limit or wider lever list needs a new card; stop revokes the grant
immediately.

The approval card shows two limits. The existing profile reserves full
optimisations separately through `run_envelope.reserve_engine` and
`settle_engine_solves`, with its existing limit of 20. Package 1 omits the
profile's change-and-repeat rounds because it leaves project inputs unchanged.

A new entry in `run_envelope` grants one design run. Its own card line names
the set limit (up to 80 on the microgrid), an eight-hour search limit and
the remaining time for the independent reliability and grid checks. The
whole chain has a 12-hour ceiling. The search can dispatch each offered
set more than once. Count its actual dispatches and those of the independent
and grid checks on the design receipt, alongside the set and sampling counts.
Those dispatches use the design run's own limits. Full profile optimisations
still use the 20 on the card. Reserve both entries before approval, stop each
when its limit is reached, and test that one cannot extend the other.

Allow one active run per user and project. The approval card explains that
all users and projects share one design queue and one search can hold it for
eight hours. A queued user sees that an earlier design is running, their
current phase and time since progress, with an option to stop waiting.
Propose €10 of model and research spend and 12 engine hours per user per day
across all projects, subject to
owner approval and any lower server or grant limit. Admission requires a
priced model and a reservation within both limits.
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

Use the existing `normal_operation` solve path with the selected sizes fixed,
then independently run the native reliability calculation with new draws.
The independent worker gets the exact artifact and effective settings. Its
receipt belongs to this run and candidate; it never replaces the open
project's stored study. Its calculation finishes before it reads the first
study result. Compare the same load scope, horizon and cost basis. Compare
only what both studies simulate, with the integrated design's fixed additions
listed separately. For independent draws, combine the two 95% sampling
half-widths in quadrature. Agreement requires a difference no greater than
that combined error, which may be at most 15% of the goal. Use enough draws
to reach that precision within the admitted budget. Return `not_decided`
if precision is insufficient or either comparison exceeds its tolerance.
At a 3 h/year goal the error ceiling is 0.45 h/year. The feeder-only estimate
with 64,000 and 320,000 draws is about 0.39 h/year; the standard 500 draws
are insufficient. Retain max(€1, 0.1%) for investment and yearly cost
comparison. Both studies must establish the threshold and the exact design
must pass grid validation before showing reached. The result names how many
sets were inspected and which sets support the cost comparison.

## Worked examples

The shipped `eh_microgrid` (three diesel units, no gas engines) is the first
full test at 3 h/year. It demonstrates an honest “not reached”. The hospital
depends on one feeder. Its assumed failure data alone give about 1.9–5.8 h/year
of lost supply, regardless of which diesel sets or batteries the search adds.
Better measured failure data could change that estimate. A second feeder
could change the exposure, but the current search does not offer one. Before
this site can show reached, address the feeder and switchboard contributions
and count diesel failed starts and joint failures in the integrated design.
Name measured inputs and assumptions separately.

The A2 all-load comparison with fixed sizes measured 65.3 vs 59.2 h/year for
the site as-is, and 5.7 vs 5.8 h/year with two more diesel sets and seven more
batteries, integrated design first. The integrated design also reports fixed
additions of 9.2 and 6.5 h/year respectively at the upper end. The figures
describe those runs and their different draw counts, not proof of precision
or of reaching the goal.

Package 1 also tests reaching the goal on a separate two-feeder site made
from the microgrid, with entered failure data and an independent cable route
and switchboard section for the hospital's second feeder. Record those
inputs and their provenance. Show reached only if the actual checks support
it; otherwise the fixture has exposed a gap in the proposed positive test.

On four cores with other work running, a measured search inspected 79 of
80 sets in 64 minutes. It reported no further phase for 46 minutes and the
reader stopped it at 110 minutes without a result. Allow more than 110
minutes for that example; the stopped run gives no completed duration.
Report progress after the first look too, including looking again at the
best sets and checking the chosen design. Show elapsed time since the last
reported step and the current phase while work continues.

## User journey and packages

Existing page words should be plain: start “I’ll check this site first and then look for the least-cost offered design. Nothing changes without your approval.” Running “Checking the site (1 of 9).” Question “I need X to check this; choose a value or stop.” Reached “The checked design reaches your goal. Review the changes, then choose Use this design.” Not reached “The checked designs did not reach the goal; here is the measured limit.” Stopped “Stopped at your limit. I saved only the last fully checked result.” No receipt/digest/candidate/baseline jargon appears.

Package 1 (roughly 300–450 lines): extend `harness/catalogue.py`,
`services/run_profiles.py` and the existing integrated-design job/store and
run view. A chat goal and one grant lead to the existing checked result page.
Before offering a grant, require an existing profile with a native reliability
gate and an integrated-design-supported template and electrical-hours goal.
The first verified case is single-period LOLE in h/yr for an interruption of
any length. `engine.refuse/not_judged` reject staged and unsupported requests
before dispatch. Apply both checks before showing a design as reached.
Test both the shipped site's not-reached path and the two-feeder positive
case, unchanged open project inputs and stored study, separate design-run and
full-optimisation limits, shared queue visibility, later-phase progress,
rights, close/reopen, deadline
incumbent and exact page text. Readers: GK app,
GK A2 and Security.

Package 2 (roughly 200–350 lines): qualify additional template fixtures and
restart recovery in the existing job/store and task settlement. Test
altered artifacts, stale receipts, uncertain workers and stop. Retry only
known failed attempts with fresh authorization. Readers: GK A2 and Security.

Package 3 (roughly 100–200 lines): link the existing `integrated_design/take.py` action. On the owner’s separate
click, it takes the existing project lock, rebuilds the plan and fresh preview,
checks the `seen` revision, pushes undo, writes the network/settings and saves,
then records the receipt. A restart before any write needs fresh confirmation.
If any write is partial, use the verified undo state under the lock or stop
for repair when it cannot be proved. A completed save with a missing receipt
is recorded only after verifying the stored change ID and exact resulting
files. An uncertain write blocks another apply. Rights loss or an unexpected
difference blocks. Test two
tabs, two users, fresh review, undo, and stop-after-settlement. Readers: UX and Security.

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
