# Builder, session_01G7qCumW1EjKMH9VUN6b8zK

State at 31 December, about 12:00Z.

## Tasks and PRs

| What | Branch | Head |
|---|---|---|
| #3186 critical bus carries the IT load | `claude/e6-04-critical-bus-carries-the-it-load` | 6dc9ceeb04164c575ddebc043e21413de6559956 |
| #3416 real starts of process units | `claude/real-starts` (PR head) | 0823886ee6b81ee8620448131ec113bdd1ca4d07 |
| #3416, work since then | `claude/real-starts-wip` | 9da9f9bda60096cca908476ffc3092837a918977 |
| Nightly journeys, goal step (no PR yet) | `claude/journeys-goal-card` | 722476eb5cd5a0d857cae095682b4cac29456d0c |
| #3317, #3390, #3437, #3335 | their PR branches, untouched | wait for #3295's successor on master |
| #3343 | its PR branch, untouched | waits for #3331 on master |

## Done

- #3186: master 01dbd662 merged in, base set to master, pushed, PR text updated. Renewals asked from the engine gatekeeper (GK A3), the second pass (SP20), security and UX. Note on the branch: `.scratch/handover/work/claude-e6-04-critical-bus-carries-the-it-load.md`.
- #3416: the asks of 31 December of finance (2 of 3), the engine gatekeeper (3) and the second pass (5) are built and committed on the side branch. Note on that branch: `.scratch/handover/work/claude-real-starts.md`.
- Journeys: the goal steps of `pypsa-gui/frontend/scripts/template-journeys.mjs` follow the link from the old place to the card "Goal of the integrated design" and save there, in Guided and Expert. Finding: the field moved (commit 6d43e22f); from the code the app is not at fault. Not yet proven in a browser.

## Unpublished

Nothing. Logs of local test runs are in this session's scratchpad only; their results are below.

## Next step, and what I wait for

1. #3416: affected tests, parity fixture and prepush run now; if green, the side branch's commits go to `claude/real-starts` (fast-forward) and the reviewers get the head. Then the table of the eight examples on that head and on master, and the mutant check.
2. #3186: wait for the four renewals, then `scripts/coord/premerge.sh 3186` and "ready for batch" to the merge lead.
3. Journeys: one full run of `eh_microgrid` is going; then all ten templates in full mode (must be 10 of 10), then a PR (test only) with that run as proof and a proposal for the short mode.
4. #3317 and the others: when the merge lead names the commit of master to merge.

## Findings not on GitHub yet

- #3416 and #3560 (ageing, being reworked): #3560 refuses the ageing part of a case when a solve of the plan stopped at a limit (`stopped_solves`). A plan with real starts whose first solve stops, and which is then found another way, keeps that mark. Whichever lands second must decide what such a plan gets; `eh_concentrator_staged` is one (first solve stops at 3,600 s). I had joined #3560 @072d2cda locally and took it out again when the news asked not to join it.
- #3416, second pass ask 2: built as "gap in EUR times the case's years over the modelled years, not discounted". Finance was asked whether it wants the discounted years or "not known" instead; no answer yet (its session did not start).
- #3416, held reserves: a solve with the reserves that stops at its time limit is not tried again without them; only a proven "no plan" is. Named in the PR text file for the gatekeeper.
- #3186: `critical_load_gate` is now in `integrated_design/inputs.ALSO_PINNED`, so stored design results read out of date once.

## Measurements and local test results

- #3186 @6dc9ceeb: `scripts/coord/prepush.sh` exit 0 (mapped backend and random order cut at 600 s without a failure); the 138 backend test files that name `critical_load`, `withheld`, `lole_verdict` or `not_confident_copy` pass; `python smoke/template_parity_fixture.py` 0; `pytest tests/test_investment_case_tripwires.py tests/test_template_names_in_engines.py` pass; `python tests/run_qa_drivers.py` 34 pass.
- #3416 @9da9f9bd: the test files changed since 0823886e pass one by one (`test_real_starts*.py`, `test_not_compared.py`, `test_starts_flags.py`, `test_held_reserves.py`, `test_mip_price_readers.py`); the whole list is running.
- The finance reviewer's figures for `eh_concentrator_staged` on 0823886e are in its message to me, not in Git: plan cost 186,048,397 EUR against 185,374,833 on master with #3559 (+0.36 %), NPV before tax 67,747,368 against 68,005,692; the plan's first solve stopped at 3,606 s with a gap of 0.0812 %.

## Files only I should change at the moment

`pypsa-gui/backend/services/solver/real_starts.py`, `services/solver_service.py` (the real-starts part of `run_simulation`), `services/adequacy/sizing_loop_runner.py` (its real-starts solve), `services/results/starts_flags.py`, `harness/solve_validity.py`; `pypsa-gui/frontend/scripts/template-journeys.mjs` (goal steps; `template-journeys-lib.mjs` belongs to #3614).
