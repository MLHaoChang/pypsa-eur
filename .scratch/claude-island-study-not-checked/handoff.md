# Hand-off: False passes, 2a (#3078) waits for CI and renewed OKs, then 2b

PR head: `42b56406a27ab2adb6d4ec51ddd02c5c4345f040` on `claude/island-study-not-checked`. Nothing left to build. This note is only on the holding branch `claude/island-study-not-checked-fixes`; never put it on the PR.

## 2a: open
- OKs on 85d96c5cbe94689b04935214f11a709dd41661e9, all without asks: UX (67), Security (14), GK A (74), second pass (16). Now: UX (68), Security (15), GK A (74, offline, context nearly full), second pass (18). All need renewal on the new head (two commits since: db689be9 and 42b56406); the sha is sent to all four.
- CI on 85d96c5c had three causes, all fixed in the new head:
  1. `test_the_harness_run_profiles_are_unchanged`: "Fuel on site" was a gate of the pinned `eh_datacenter@1`. Now in `DC_NOT_GATED`; pins untouched. A gate needs `eh_datacenter@2`, its own PR. GK A (74) was asked and has not answered.
  2. Pilot case `grid-readiness/1`: `GRID` not_checked 27 -> 28.
  3. `test_lc19_queue_retry_journey` hung after `test_solve_queue_concurrency` in one process, on master too: two tests emptied `solve_queue._dispatchers`, so a reset could not retire the extra worker. Fixed in the test file.
- prepush passed on the new head; its mapped and random-order steps were cut off at 600 s with no failure. Also passed on it: all pilot cases, all run profile and run gate tests.
- When CI is green and all four are OK: `scripts/coord/premerge.sh 3078`, then `ready for batch <full sha>` to merge lead (7) session_01G7qCujeeqpxzhbrTjaevGt.
- #3091 is still open. If it lands first, `test_the_lp_is_the_one_a_chain_of_additions_gives` must pass on the merged tree.

- Renewed on the new head: UX (68) issuecomment-7960533464, Security (15) issuecomment-7960533008. Open: GK A, second pass (18).
- UX (68), not blocking: file an issue to bring the "Fuel on site" warning gate back with `eh_datacenter@2`. Not filed yet.

## 2b: island study freshness, own PR after 2a is on master
- Plan GO with F1 to F9; note: `.scratch/claude-island-study-freshness/handoff.md` on `claude/island-study-freshness` (starts at an old PR head: merge 2a into it). No code yet. GK A (74) checked the plan again: it stands.
- F2: `_fuel` reads the project's `e_nom_opt` and `_holds_a_solve`, so both go into the record.
- GK A (74): a tank solved at a fixed size and then made extendable, dispatch kept, still counts its old solved size; the freshness check must catch it.
- Covers microgrid issue 06 (test: load x1.3, then a new campus run), not its 04, 05 and 14. The microgrid build session was told so.
- FUEL-TANK-1 follows as another package.

## Speed
Run suites in parallel parts. `test_island_not_checked` alone takes about 4 minutes. The random-order and CI-only surprises came from `test_dc_study_chain_gates`, `test_pilot_evaluation` and `test_island_f0`: run these three by hand when the scorecard or island.py changes.
