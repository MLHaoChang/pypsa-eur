# Billing and value flows: a test with a non-trivial saved backup spec

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Gated: GK.

## What

PR #2409 (provenance-graph 14) saves the solve's backup spec (reserve floors, strings, headroom) with the solve-time copy. `reserve_products.project_backup` reads it back for reserves, billing and value flows on a stale run. `test_the_reserves_read_their_solve_time_backup_spec` checks billing and value flows against an edited spec, but the spec does not move their figures much. Add a case where the saved floors and strings change the billed reserve revenue and the value-flow rows, and assert both are the solve-time ones.

## Why

GK A (46) nit on #2409 (GK OK @fba66ebf), accepted as follow-up.

## Done when

- one HTTP test edits the backup spec after a solve, in a way that changes billing and value flows, and asserts both still show the solve-time figures on the stale run.
