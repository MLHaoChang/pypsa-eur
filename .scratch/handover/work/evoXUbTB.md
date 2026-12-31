# Builder, task 26 (load flow for every stage)

- Role: builder. Session `session_01G7qCunZf3A2sevoXUbTB8R`. Written 2026-12-31 about 08:50Z (heads as of then).
- Order: integrated-design issue 43 (`.scratch/integrated-design/issues/43-*.md` on `claude/reliability-network-spec`), STAGED-AC-1. Both PRs land in one batch (issue point 8).

## Tasks and PRs

| PR | Branch | Head | State |
|---|---|---|---|
| #3601, first PR (the flow per period) | `claude/ac-pf-per-stage` | `4bc584b40634bf455374c1c64585e117851365a9` | GK OK (GK GridSpine), SECOND PASS OK (comment 8245890593), SECURITY renewal (comment 8245736691), all on this head. Waits for #3615. |
| #3615, second PR, slice a (readers) | `claude/ac-pf-per-stage-readers` | `6a3adc086a0a3402deb4b7d17378366b793bc640` | (After `86dd94099`: one test line, `test_integrated_design_inputs.py:110`. Verdicts asked on this head 09:27Z.) (SECOND PASS NOT OK on `e6794b4a`, one ask: two callers that only ask which run is shown; fixed in `86dd94099`. Verdicts asked on this head 09:02Z.) (GK NOT OK on `c5b48524`, one ask: a request resolved its run twice; fixed in `e6794b4a9`.) GK, SECOND PASS and SECURITY were NOT OK on `285bdfcc`, SECOND PASS again on `a9300e0c` (one point); all asks are answered in the four commits after `285bdfcc`. New verdicts asked from all three on `e6794b4a9` at 08:47Z. Full prepush on it running. |
| #3632, second PR, slice "outside" (readers outside the results routes) | `claude/ac-pf-per-stage-outside` | `2eec021eb74dc6d88d04be1e2b4c857ae86a253f` | Sits on #3615 (merged its `6a3adc086`, `routers/results.py` by hand); GK GridSpine's two points before review are in (a kept copy refused; the campus asks `_held_run`). Opened 08:15Z, no review asked yet (prepush running). Same batch as #3601 and #3615 (GK GridSpine's condition). |

## Done

- #3601: master merged once (`cf449f89f`), review fixes, prepush rc=0, CI green.
- #3615: the flow's record in `n.meta["ac_pf_by_period"]` (`pf_stages._record`: `alone`, per period refused / snapshots / unconverged / slacks, and what was out); `services/results/flow_periods.py` as the one place readers ask; readers: loading summary, losses, grid check (voltage, loading), per-asset results, report chapter, `/results/ac_pf/status`; one guard on every router under `/api/results` (409 `flow_period_missing` after a flow alone with a period missing).
- After the three verdicts on `285bdfcc`: commits `ae79c4b22` (guard follows the run, not the settings; a solve without a flow clears the record; losses and load-flow view refuse after a flow alone; no 0 MWh for an unsolved period; report sentence), `8635e2ce4` (record must be of the network's own periods; `peak_total_mw`; idle branches named), `a9300e0c1` (record values and size checked; `standing` for one name), `c5b485246` (the guard reads `alone` first and asks only where a run with results is held).

## Unpublished

- Nothing: code is pushed, the PR text is on #3615.

## Next step, and what I wait for

1. Wait for the prepush on `c5b485246` and for the verdicts of SECOND PASS (SP18 `session_01G7qCuo2Nt1LAKgWndJ6jns`), GK GridSpine (`session_01G7qCujzn3gxLA6b6KvCYQb`) and Security (`session_01G7qCujAQDSLirD9kF13t6G`).
2. Mutants on `flow_periods.py` (`python scripts/coord/mutants.py <src> <one test file>`; never `git add -A` while it runs). GK's named mutants: an unconverged hour counted, a refused period summed as 0, the record of a flow alone left out, the status order changed, the first period's mask used for all.
3. #3632: wait for its prepush, then ask GK GridSpine, SECOND PASS and Security. What it does is in its PR text: the refusal sits in `_results_run()` / `_results_ready()` of `routers/results.py` and in `_drop_unopened_staged_flow` of `routers/projects.py`. Not traced: every adequacy module that asks only `n.is_solved`.
4. Slice b: the N-1 screen and the exports state the period or refuse; plus GK GridSpine's condition (by message, in no file): "A stored flow that is dropped on load must not leave its loading, voltages or losses in the report, the workbook, the maps or the grid readiness card. One test per reader."
5. Slice c: the Load flow page, only a wrong figure or a false pass (coordinator's decision, option 1): "not in service" and "not calculated" as words, not only a colour. The rest of the UX verdict is in #3615's text as acceptance points for task 56.
6. When all are approved: `scripts/coord/premerge.sh <pr>` and `ready for batch <full sha>` to the merge lead for the PRs together.

## Findings not on GitHub yet

- After a flow alone, `/api/results/ac_pf/status` answers `{"available": false}` (no stored flow beside the plan), so it names no period; it shows no figure either.
- To file: the optimisation's own loading (source `lopf`) reads 0 % for a link or line that is not built yet; the report chapter reads `max_loading_pct`, which the summary's rows do not have (`util_pct`), as on master; a generator's empty `p_set` stays empty in a flow without stages.

## Measurements and local tests

- #3601 `4bc584b4`: `PREPUSH_MAPPED_CAP=1500 bash scripts/coord/prepush.sh` rc=0 (mapped tests PASS, random order cut with no failure).
- #3615 `285bdfcc`: prepush rc=0 (mapped and random order cut at 1500 s, no failure); the 51 unfinished mapped test files run by hand with `-n 4`: rc=0.
- #3615 `c5b485246`: the four `test_flow_periods*` / `test_ac_pf_no_stages` files rc=0; on `a9300e0c1`: `pytest tests/test_flow_periods.py tests/test_flow_periods_readers.py tests/test_flow_periods_routes.py tests/test_ac_pf_no_stages.py tests/test_ac_pf_stages.py tests/test_stored_flow_fields.py tests/test_loadflow_summary.py tests/test_run_profile_grid_only.py tests/test_losses_validity.py tests/test_ac_pf_honest_hours.py tests/test_pf_seed.py -n 4 -p no:randomly` (in `pypsa-gui/backend`, venv python): rc=0. Full prepush: running.
- Hand figures in the tests: two 33 kV lines, the second from 2040: 66.96 % in 2030, 33.4 % in 2040; losses 0.148 MW and 0.074 MW.
- Mutants on the first `flow_periods.py` (before the record): 32 killed, 4 survived and closed but one equivalent. Not rerun on the present file.

## Files only I should change at the moment

`pypsa-gui/backend/services/results/flow_periods.py`, `services/solver/pf_stages.py`, `services/solver/inactive_parts.py`, `tests/test_flow_periods*.py`, `tests/test_ac_pf_stages.py`, `tests/test_ac_pf_no_stages.py`; the per-period parts of `services/loadflow_summary.py`, `services/results/losses.py`, `services/run_grid_pf.py`, `services/asset_results/compute.py`, and `_whole_periods` in `routers/results.py`.

## Found outside this work (told the coordinator 09:27Z)

`tests/test_integrated_design_inputs.py::test_a_build_without_the_campus_study_has_rules_too` depends on test order: it passes alone and serially, and fails with `-n 4` on that file (also on #3601's head, without the readers' change), because `inputs.rules` is cached and can be filled under the test's monkeypatch.
