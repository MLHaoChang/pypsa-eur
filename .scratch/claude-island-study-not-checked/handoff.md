# Hand-off: False passes PR 2a (session 3 of the package)

Branch `claude/island-study-not-checked`. All code, tests, shots, tables, release note and follow-up issue are built and pushed. **No PR is open yet.**

## Verified
- At 26c1b7c0: `test_island_not_checked`, `test_campus_island_service`, `test_campus_island_report`; ControlChapter vitest.
- Before the last fixes (59617e2c or earlier): `test_grid_readiness`, `test_island_survival` (its three pins updated since, not re-run), `test_run_action_island_survival`, `test_energization`, `test_island_presets`, `test_results_workbook_views_grid`; CampusIslandSection and StudyChainStepper vitest; `tsc` had no output but its exit code was not read.
- `mp-code-review` ran on 59617e2c. Fixed: old study on a staged project, `ok` beside an infeasible condition, infeasible baseline's reason, "not established" in the Word costs table, malformed studies, solver endings in words, word parity test, no "No island limit was reached" beside a failed scenario.
- `test_island_study` and `test_island_rows` never finished.

## Left for 2a
1. `scripts/coord/affected-tests.py` on the head (206 files). It was stopped early; `affected-tests.txt` lists only what had finished. Then `test_island_study`, `test_island_rows`, `test_island_survival`.
2. `scripts/coord/mutants.py` on `solver/island.py` (106 mutants), `campus_island_report.py`, `adequacy/grid_readiness.py` against `tests/test_island_not_checked.py`. Stopped before a result. M8: each M1 clause dropped must fail a named test (`test_each_clause_alone_makes_a_variant_not_checked`). Use a separate git worktree: it edits the source in place.
3. `scripts/coord/prepush.sh`. It has not been run on this branch.
4. Open the PR with `pr-body.md` here (put in your session id, tick what is true, add the mutant result and the attribution lines).
5. Ask GK A, UX and security (a route's answer changed: `GET /island` has `study_refusal`, `POST /island/study` has a dict 422). The two questions are in the PR body.
6. Shots were taken before the last review fixes; those changed no wording shown in them.

## Not fixed, stated in the PR body
- Refusals that do not start with a limit's engine name keep the engine's sentence ("needs unit_mw in the island sidecar").
- `dc.fuel_on_site` is a warning gate; with no fuel autonomy asked it reads "no evidence", as `grid_former` does.
- Reviewer's judgement calls left: `ControlChapter.UNCHECKED` matches display words (pinned by the parity test), `refusal_words` parses the message because stored studies hold only text.

## Facts
- `_multi_invest` in a saved file is 0 until a multi-period solve; the stage check reads `snapshots_period`.
- Reviewers: UX (60) session_01G7qCukjttFaB8nNhbF5H8w (from the coordinator). GK A (70) session_01G7qCujuKtYkpsvjzAaDyB6 wrote that it replaces (69) and that the GO with M1-M8 stands; the coordinator has not confirmed it to me.

## 2b
Answered by session_01G7qCumJqnAwfJ1q8rcANjW ("Microgrid fixes", PR #3072): it adds no record of what the island study ran on and plans none, so 2b adds its own in `run_island_study`. That PR does not touch the island study files; in `routers/campus_electrical.py` it changes only `_quiet_read`. Nothing built. Plan to GK A first (M9).
