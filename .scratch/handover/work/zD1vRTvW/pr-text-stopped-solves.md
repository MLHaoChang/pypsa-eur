## Changes proposed in this Pull Request

E8-10, as its own small PR: the reliability studies refuse a solve that a limit stopped.

Master's E1-56 decides what a stopped solve is in the main run: a stop with a valid plan in hand stays a plan and keeps the solver's condition, a stop without one is a failure. A study is different. It compares the figures of several solves, and a plan that may be dearer than the optimum by an unknown gap cannot be compared. On master the studies still take such a plan as a result (`test_a_stopped_frontier_point_has_no_numbers[terminated_by_limit]` fails there).

**Replaces: T4 of 22 December (a stopped linear solve always fails) in the main solve, by master's E1-56.** The other points of the plan of 22 December (T1 to T3, T5 to T10) hold, with one change: a failed run keeps the solver's own word as its condition (`time_limit`), as master's tests pin it, and the log names the window or the period. Before, the name was part of the condition.

**Rule (plan A, agreed with the gatekeeper).** A study solve counts only with a proven optimum. Every other ending is refused: a time, iteration or other solver limit, and "suboptimal" too. The ending is judged on the termination condition, never on linopy's status. A refused solve has no figures, names the limit, and names the gap where the solver gives one.

| Study | A stopped solve with a plan on master | Now |
|---|---|---|
| Cost curve (frontier) | a point with cost and unserved energy | "no result", with the limit and the gap |
| Both reliability loops | sampled as a round; could end "unreachable" | no round; the loop ends "unsolved" and says how many solves did not finish |
| Outage sweep | a severity from an unproven plan | the base is refused; a stopped row has no severity |
| Lever, redundancy, island stress and island planning tables | a row with figures | a refused row without figures |
| Energy-hub study | a cost | cost "not established" |
| Sizing loop, relaxed rounds | a round | no round, named in the verdict |
| Binary check | two costs subtracted | "unverified" |
| Operational gap | measured against a stopped reference | no gap, with the reason |

**Unchanged on purpose**
- A binary round of the sizing loop that stops with a plan still passes and is named in the basis note (`_classify_mip`, an earlier gatekeeper decision).
- The cost of islanding: master already takes only the condition "optimal" (`island.not_checked_reason`), so this layer adds nothing there.
- The island survival check: the same, on master.

**Also in the main run.** A run in windows or period by period in which some solves stopped with a valid plan read "optimal" on master. It now reads, for example, `time_limit: 1 of 4 windows stopped before the optimum`. An AC power flow after such a solve no longer hides the stop (`time_limit; ac_pf_ok`).

**Who reads the loops' new end.** The record keeps its status and gains `unsolved` (`no_result` or `not_decided`). Readers: `LoopPanel`, `MarginLoopPanel`, `activityWords.loopStatusWord`, the cost curve's summary, and the run's page (`run_gates._missed_words`, which no longer says that the budget was spent). `assistant_activity` and `run_evidence` map the status alone and keep "partial".

**Every solve a study starts** is pinned by `test_every_solve_of_a_study_goes_through_the_refusal`: a source test keyed on file and function. A new place that starts a solve fails it until the place hands its ending to `sweep.refuse_stopped` or `stopped.optimum_only`, or is listed with its reason (the run itself, a closing restore, master's own check).

**Tests** (`tests/test_time_limited_solves.py`, HiGHS 1.16.1)
- Real stops, no figure of the stopped plan pinned: the cost curve and both loops through their routes; the sweep's solve, the redundancy table, the island stress table and the energy-hub study on 1, 2 and 4 threads, with the same ending on each.
- The lever table and the island planning table keep a simulated stop at the solve's return. On every network I tried, HiGHS proved their plan at the root, so no option gave a real stop with a plan there.
- The refusal removed at one call site at a time (9 sites): each is caught by that study's own test.
- Loops at runner level: a stopped round is not sampled, the search does not end "unreachable" or "met", and the verdict's words name the limit.

**Changed tests of the former branch.** The cases that expected "a stopped linear solve fails" now give the solve no valid plan (status "warning"), which is what E1-56 hands on. The tests of the removed `stopped.judge` are gone; master's `test_stopped_solves.py` covers that rule. `test_lc06_d05_foresight.py` is as on master.

**Two of master's source tests gain an entry.** `test_energization_extendable.py` and `test_inactive_parts.py` list every function that touches the solve call. The counter of the rolling windows (`stopped.counted_windows`) stands in that call, so it is listed in both, and its module installs the wrapper for inactive parts as every other solve site does.

**Texts.** As agreed with UX on 22 December (`.scratch/time-limited-solves/ux-texts.md`, shots beside it). New since then: none on the page; the run's page now shows the loop's own verdict (text 7 or 8) where it said "The search used up its solves before a plan met the goal."

**Not in this PR.** The search loops' other changes (E8-06 to E8-09) follow in #3170. The mutation run of 22 December (151 of 158 killed, `.scratch/time-limited-solves/mutants.txt`) was on the code before the merge and was not repeated; only the nine call sites were mutated again.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. This description is AI-generated.

Session: session_01G7qCukYsqu9y1jzD1vRTvW

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukYsqu9y1jzD1vRTvW
