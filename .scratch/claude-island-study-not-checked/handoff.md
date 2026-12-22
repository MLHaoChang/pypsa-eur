# Hand-off: False passes, PR 2a (#3078), then 2b

PR head: `4a8ca19322e1df3247a3fad06d0a85dad9bb5573` on `claude/island-study-not-checked`. All four reviewers answered; every ask so far is fixed on the holding branch `claude/island-study-not-checked-fixes` (a fast-forward of the PR head). NOT pushed to the PR yet: one push for all.

## Asks on 4a8ca193, all built
- UX (64) 7950032469: "the project has no current solve" (one and two buses); each refusal after the first starts with a capital.
- Security (14) 7950354182: a number too large for a float, and text that is no UTF-8, read Not checked (`_number`, `_writable`).
- Second pass (13) 7950640488: after an infeasible study "Fuel on site" gives the true reason (`no_reason_words`), tested through the real study.
- GK A, by message, "list so far", the verdict comment is still to come:
  1. `_fuel` uses each period's own peak. Three tests through a real two-period solve; each was seen to fail on the old code. The third also covers the order of `row` before `pass` in `keep`, so that mutant now has a test.
  2. Follow-up issue only: issues/02.
  GK A confirmed: without a solve only fixed tanks count; "solved" = objective plus dispatch; five names then "and N more".
- Mine, asked by nobody: a battery with no size limit put an infinite rating in `facts["events"]` and GET /island answered 500, on master too; `_finite` in `settled_study` gives null.

## Left for 2a
1. Read GK A's verdict comment for anything beyond the two points.
2. Run again on the final code, because `_fuel` changed last: `test_island_not_checked`, `test_island_rows`, `test_island_study`, `test_island_survival`, `test_island_presets`, `test_grid_readiness`, `test_run_separability`, `test_lc06_d15_control_models`, `test_eh_datacenter_staged_case` and the other staged-project solves. Only the five staged tests of `test_island_not_checked` ran after that change. Before it, at 9bd22997, the island, scorecard, workbook and separability suites passed. `test_lc06_d15_control_models` last passed on 4a8ca193.
3. `scripts/coord/prepush.sh`. The run started at 12:24 UTC overlapped my edits of island.py: ignore its result.
4. `mutants.py` on the lines of island.py changed since 4a8ca193 is not run. The PR comment 7949999052 says `keep`'s status order has no test and is out of reach: correct that (GK A: a staged project's own solve reaches it).
5. pr-body.md: the `Session:` line and the two session links need the new id; check the Tests section; PATCH the PR body. The PR's body is still the one of 4a8ca193.
6. Remove this note, fast-forward the PR branch, push once, send the full sha to all four. When all are OK and CI is green: `ready for batch <full sha>` to Merge lead (4) session_01G7qCumfDd3YhRP8nAfQtun.
The "Test" workflow on 4a8ca193 was cancelled at 12:17 UTC, not by me; I don't know by whom.
Master overlaps in grid_readiness.py only, in another function; the trial merge was clean at 11:55 UTC, so master is not merged.

## Reviewers (ids change often; the latest message wins over docs/agents/coordinator.md)
GK A session_01G7qCujQa1YKCu7idUBQATp (also 2b). UX (64) session_01G7qCuiSTqehPvM8WzCxDBb. Security (14) session_01G7qCuiPp6L8uoeexymAxFr. Second pass (13) session_01G7qCuke7dA6VAMsKM68PT5.

## 2b, island study freshness (after 2a lands; no code yet)
Plan GO with F1-F9, on `claude/island-study-freshness`; design note `.scratch/claude-island-study-freshness/handoff.md`. That branch starts at an old PR head: merge 2a into it.
- F2: `_fuel` reads the project's `e_nom_opt` and whether it holds a solve (`_holds_a_solve`): solver outputs, so both go into the record.
- I told the microgrid build session (session_01G7qCunXkhHr1fBQiaieAM3) that 2b covers its issue 06 (branch claude/e2e-microgrid-1797911202), with its case as a test: load x1.3, then a new campus run. 2b does not touch its 04, 05 and 14.
- The owner's fuel tank package (FUEL-TANK-1) waits for #3078.

## Speed
`mutants.py` on island.py takes about an hour on 4 cores even with the fastest tests first and 4 worktrees. Run it on the newly changed lines only (`--base 4a8ca193`).
