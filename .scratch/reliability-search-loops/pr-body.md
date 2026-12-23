<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

## Changes proposed in this Pull Request

**Stacked on the time-limit PR** (`claude/time-limited-solves`), which waits for #3081 and merges first. Until then this diff holds its changes too. Only this PR: https://github.com/MLHaoChang/pypsa-eur/compare/claude/time-limited-solves...claude/reliability-search-loops

The two reliability loops look for the loosest energy cap, or the lowest reserve margin, whose plan meets the reliability goal. On master they searched on one side only and could give a wrong verdict.

| Finding | On master | Now |
|---|---|---|
| E8-06 | the cap loop stops at the first infeasible cap: "could not be reached", although a looser cap meets the goal | searches between the miss and the infeasible cap |
| E8-07 | the answer depends on the size of the network (a fixed 1 MWh floor) | same rows and same answer at 100 kW, 100 MW and 10 GW |
| E8-08 | the margin loop can report a margin far above the one needed | narrows between a miss and a pass, and names the next lower margin and its result |
| E8-09 | "unreachable" without solving the largest margin | the largest margin is solved once, and the verdict gives its result |
| E8-32 | each run of the margin loop on its own kept result makes the plan bigger: 26,280 EUR to 340,959 EUR after six runs | a second and third run change neither setting, sizes nor cost. One shared test for both loops |
| E8-31 | after a loop keeps its plan, the status bar shows the cost of the run before | shows what solving by hand gives; no cost when the closing solve gives no plan |
| E8-30 | after "Use this design" with an asset left unbuilt, every solve is refused | the asset is set inactive with a solved size of 0, so no cost counts the size of an earlier plan; its limits stay, and the page and the assistant name it |

**Rules**
- Both loops solve the user's own plan first. If it meets the goal, the loop says so, stops and changes nothing. With a cap or margin set by the user, the text adds: "The plan was not checked for a cheaper one." There is no button for that search yet.
- The user's own cap or margin is never loosened.
- When the plan without a cap or margin meets the goal, the loop says that none is needed and writes nothing.
- "Unreachable" needs a proof from solved plans: the strictest value misses (`tightest_missed`), nothing is left between a miss and an infeasible value (`bracket_closed`), or no plan is feasible at all (`none_feasible`). If the sampled range of any solved plan that misses still reaches the goal, the loop reads "Not decided" and names that plan. Hours can rise while a cap tightens, so a stricter clear miss does not answer for it.
- A slack plan holds down to its tightest cap, per period and zone; no value in that range is solved again.
- `infeasible_or_unbounded` proves nothing. The value is solved once more without presolve, as its own row, inside the solve budget and with the same time limit.
- New record fields: `search_version` (2), `start`, `own_margin`, `standard_needed`, `proof`, `bracket`, and `presolve_off` on a row.

**Readers of the loop status**

| Reader | Change |
|---|---|
| `run_gates` | an `unreachable` record without `search_version` is not evaluated: run it again. An old `met` stays a pass, with a note that a cheaper setting may exist. A loop cut short by the envelope still reads as that |
| `harness/run_loops.engine_applied` | none: with no standard needed, nothing is held |
| `run_evidence`, `assistant_activity`, `harness/activity_history`, `job_adapters` | none: no new status word |
| `study_chain/feedback.py`, `eh_study.py` | none: neither reads this status |
| both loop panels | start row, value solved again, one total of solves; the cap loop's table reads "no cap" for the plan without one |

The gate's stored copies hold no rows, so it cannot tell whether an old `unreachable` had solved the strictest value. All of them ask for a new run.

**Pictures** (`.scratch/reliability-search-loops/shots/`) show stored answers of real loops; `cap-own-*` is the new stop at the user's own cap. Filled in by hand: the unclear first answer in `cap-again-*`; its second solve is real. `front-applied-*` is the notice after "Use this design" with an asset left out.

**The closing solve** (E8-31) is one function for both loops, `private_study.closing_solve`. It publishes the way a normal run does: old results and cost go first, then status, cost and solve time, and the project counts as having unsaved results.

**Changed tests**
- `test_adequacy_coupling.py`: the first infeasible solve bounds the search; a miss under 1 MWh is tightened; the search goes on after a repeated plan; three clamp tests became `tightest` tests in the new `test_adequacy_search.py`; the result has the keys `start`, `proof`, `bracket`.
- `test_adequacy_coupling_endpoint.py`: six fakes that passed at every cap now miss without one, with assertions unchanged except solve counts; the three-mechanisms test uses plans that miss; the end-to-end test allows no cap when none is needed; the plateau test samples 400 draws.
- `test_adequacy_margin_loop.py`: the ceiling is a solved value, not a refused row. Six fakes that passed at every margin now miss at the start. The two clamp tests became `test_the_ceiling_as_the_answer_is_the_margin_that_was_solved`. The live test samples 400 draws, was 32.
- `test_time_limited_solves.py`: controller tests give the outcome by the value asked for. "Never unreachable after a failed solve" became two tests: a failed value outside the proof takes nothing from it.
- `test_studies_off_shared_lock.py`: the cap loop runs on a network that needs a cap; the figures of the old network are updated with a comment.
- `test_run_profile_microgrid.py`: the hand-off run's loop finds in its one solve that no cap is needed.
- `test_run_profile_h2_hub.py`: the hub's plan without a cap meets the goal in the one solve. The staged hub reads `budget_exhausted` with the proof `undecided`, was `unreachable`: 36.2 h against a goal of 36 h, with an interval of 15 to 57 h. The rule still fails and the run still stops at the result gate.
- `test_run_profile_datacenter_staged.py`: the fake misses without a cap, so there is a cap to hold; assertions unchanged.
- `test_lc40b_reader_stale.py`: the fake misses without a cap, so there is a cap to hold; assertions unchanged.
- `MarginLoopPanel.test.tsx`: the number of solves counts the start.

**Overlap.** #3060 changes the same loop files. Whoever merges second runs the loop tests of both on the trial merge.

**Tests.** Mutation check of the changed loop code: 604 changes to single conditions and statements, 533 caught by a test. I read the 71 that were not. They compare values that are never solved twice, repeat a condition that another one implies, guard a missing value no caller sends, or only save a solve. The first solve of the user's own plan was added later and checked by hand: 6 changes, all caught.

Run here and passing: the search, cap loop, margin loop, front and time-limit test files, the shared-lock and stale-record tests, the run profiles of the hydrogen hub, the staged data centre and the microgrid, the loop and front pages' tests, and `scripts/coord/prepush.sh` (its two long steps stop at 10 minutes by design; CI runs them in full).

## Checklist

**Required:**
- [ ] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
