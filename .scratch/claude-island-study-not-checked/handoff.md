# Hand-off: False passes, PR 2a (#3078) and 2b

PR #3078: head `a6d1d7a07a438cd71c579210c6c56ba359f5e1df` on `claude/island-study-not-checked`. All four reviewers said NOT OK on it, each with a complete list. The fixes are on the holding branch `claude/island-study-not-checked-fixes` (it starts at the PR head, so the PR branch fast-forwards to it). Keep it off the PR until finished: one push.

## Asks and state (verdict comments on the PR)
- Security (8) 7942732268: done. One shape check in `settled_study` (`_variant_readable`), odd shapes tested, one through the route.
- UX (60) 7942919735: asks 1-3 done, 4 fixed-plan scorecard shots retaken. Lists of units name five, then "and N more" (UX and Security suggested it; tell the engine gatekeeper, M1 asks for the names).
- GK A (71) 7942946030:
  1. known shortfall fails both lines: done.
  2. `_fuel` counts only parts in service, per period: done.
  3. 0 MW critical load is not checked: done (`_no_demand`).
  4. `unchecked` always written, a stored study without it reads "run the study again": done.
  5. "large enough, when full": done.
  6. mutant results on the PR: NOT done, see below.
- Second pass 7943016906:
  1. 13 failing tests: my mistake (I removed `IslandMultiPeriodRefusal.error_kind`). Restored; `test_energization` and `test_island_presets` pass.
  2. staged project with a stored study: `unrun` is read first, facts dropped when refused, test added.
  3. a tank the study had to enlarge: reads `unknown` with both sizes (`fuel_not_held`, `have_mwh` = e_nom_opt or e_nom). SUPERSEDED by the ruling below: must be changed.
  4. 0 MW: as GK 3.
  5. guards: staged test and three `survival` clauses added.

## Ruling by GK A (72) on second-pass ask 3 (enlarged tank): NOT built yet
Compare the need with the project's own tank, not the size the study chose in its copy:
- project's tank covers the need: pass;
- project was solved and its tank is smaller: "Fuel on site" reads FAIL, with the project's size, the need, and that the study had to enlarge the tank (a solved 0 MWh against 300 MWh is a fail);
- project was never solved: Not checked, "solve the project first".
Details:
- project's size = the sum over the tanks in service on that bus, `e_nom_opt` for an extendable tank, `e_nom` for a fixed one, read before any study solve and stored beside `need_mwh` (`have_mwh` does this);
- a stored `row` without that size reads Not checked. The code now treats it as 0 (`fuel_not_held`), and one test case pins that: change both;
- "was it solved" must hold after save and reload: PyPSA drops all-zero series, so a solved size of 0 can lose its evidence (M7);
- the ride-through line stays as it is, with a pointer to the "Fuel on site" line only when that line fails.
Tests: an enlarged tank after a solve (solved size 0), the same after save and reload, a solved tank that is big enough, a project never solved.
The built version says unknown in both the solved and the never-solved case.

## Left for 2a
0. Build the ruling above.
1. `tests/test_lc06_d15_control_models.py::test_a_grid_following_bess_does_not_enter_the_gfm_rows` FAILS (4 cases). I gave its hub `load=9.0, crit=1.0` because 0 MW critical now reads Not checked; a grid-following BESS with a critical load is rightly refused at the instant (no grid-forming MVA). `test_island_presets::test_under_grid_following...` had the same and shows one fix: assert the refusal, then read the old numbers with crit=0 and `settled_study` patched out. No test may get weaker.
2. The ride-through note on an ok study beside unknown fuel now ends "it does not confirm the fuel, see the ... line". UX has not seen that sentence, nor the "project's own tank is sized for" one.
3. The before/after table in pr-body.md and the raw rows in `tables/` were made before these fixes. Re-run `tables/tables.sh`; shipped templates have no fuel tank, so I expect no change. Not verified.
4. Update pr-body.md (the two questions are answered; the fuel lines; the 0 MW rule; the tests run) and the release note (0 MW, parts out of service). PATCH the PR body.
5. Tests not finished on the last code: see below. Then `prepush.sh`.
6. Mutants on the final code, then post on the PR with each clause of the rule named with the test that catches it.
7. Remove this note, `par.sh` and `mutshard.py`, fast-forward the PR branch, push once, send the full sha to all four reviewers. Then `ready for batch <sha>` to Merge lead (3) session_01G7qCuiejXLJ1vjkHp5zzjq when all are current.

## Tests on the holding branch's last code
Passed: `test_energization`, `test_island_rows` (90), `test_campus_island_service` + `_report` (32, before its hub got crit=1), `test_island_survival` (50, plus 5 re-run with the 3 new cases), the re-run failures of `test_island_study` and `test_island_presets`, `test_island_not_checked` without the odd-shape cases (82 of 84; the 2 failures were fixed after and not re-run).
Not finished: `test_grid_readiness`, `_rules`, `test_results_workbook_views_grid`, `test_run_action_island_survival`, `test_campus_island_controls`, `_report_hours`, `_tables`, `test_chat_tools_campus_island`, the odd-shape cases, `test_run_separability` (hub changed after its failure), `test_lc06_d17`.
Earlier, before the engine fixes: 224 island tests and 417 in the wider set passed.

## Mutants (on a6d1d7a0, the code before the fixes)
island.py 97 of 106 killed; campus_island_report.py 27 of 29; grid_readiness.py stopped at 19 of 53 with 3 survivors, all at `unrun or v is None`. Survivors: island.py 677, 700, 713, 769, 782 (3), 803, 815; report 130, 131. A test for each is written on the holding branch, not yet confirmed by a re-run.
`mutshard.py <worktree> <k> <n> <src> <target>` runs one shard of `mutants.py`; `par.sh <new dir> "<pytest args>"...` runs suites 3 at a time.

## Reviewers
Engine: GK A (72) session_01G7qCujmpSkvVG7mvu9UhMB (also for 2b). UX (60) session_01G7qCukjttFaB8nNhbF5H8w. Security (9) session_01G7qCunSmo2XaqqKuVuQz3Y. Second pass session_01G7qCukEmfmJhZSqxTxcg5z.

## 2b
Plan GO by GK A (70) with F1-F9, recorded on `claude/island-study-freshness` (pushed, no code) with a design note in `.scratch/claude-island-study-freshness/handoff.md`. That branch starts at the old PR head: merge 2a's new head into it. New for F2: `_fuel` now reads the project's `e_nom_opt` (`have_mwh`), a solver output, so a re-solve can change the fuel line and it must go into the record.
