# The five faults that can show a false pass

Status: ready-for-agent
Blocked by: 01

Package A0 of `../plan.md`, step 2 of its order. Builder track: **Checks (A0)**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass), GridSpine for grid files.

## What

One PR each, first look whether the fault still exists: `offgrid-running-diesels/issues/02`, `walkthroughs/e2e-2026-12-22/grid` 24, `genset-proof-spare/issues/01`, `integrated-design/issues/02-cable-loading-passes-without-a-result.md`, `template-e2e` 76. They go before the open PRs that share their files (`static/frequency.py`, `campus_invest.py`, backup proof, PSS/E pack). `template-e2e` 76 is a wrong import limit, not a false pass. #3594 does not wait for this task: whichever is ready first lands, the other takes master in.

## Done when

For each: a test that passed wrongly before and now fails or says "not decided"; all templates before and after.
