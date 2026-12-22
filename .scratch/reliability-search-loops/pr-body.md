<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

## Changes proposed in this Pull Request

The two reliability loops look for the loosest energy cap, or the lowest reserve margin, whose plan meets the reliability goal. On master they searched on one side only and could give a wrong verdict.

| Finding | On master | Now |
|---|---|---|
| E8-06 | the cap loop stops at the first infeasible cap: "could not be reached", although a looser cap meets the goal | searches between the miss and the infeasible cap |
| E8-07 | the answer depends on the size of the network (a fixed 1 MWh floor) | same rows and same answer at 100 kW, 100 MW and 10 GW |
| E8-08 | the margin loop can report a margin far above the one needed | narrows between a miss and a pass, and names the next lower margin and its result |
| E8-09 | "unreachable" without solving the largest margin | the largest margin is solved once, and the verdict gives its result |

**Rules**
- The user's own cap or margin is the start and is never loosened. If it passes, the search stops there.
- When the plan without a cap or margin meets the goal, the loop says that none is needed and writes nothing.
- "Unreachable" needs a proof from solved plans: the strictest value misses (`tightest_missed`), nothing is left between a miss and an infeasible value (`bracket_closed`), or no plan is feasible at all (`none_feasible`). If the sampled range of the last miss still reaches the goal, the loop reads "Not decided".
- `infeasible_or_unbounded` proves nothing. The value is solved once more without presolve, as its own row, inside the solve budget and with the same time limit.
- New record fields: `search_version` (2), `start`, `standard_needed`, `proof`, `bracket`, and `presolve_off` on a row.

**Readers of the loop status**

| Reader | Change |
|---|---|
| `run_gates` | an `unreachable` record without `search_version` is not evaluated: run it again. An old `met` stays a pass, with a note that a cheaper setting may exist. A loop cut short by the envelope still reads as that |
| `harness/run_loops.engine_applied` | none: with no standard needed, nothing is held |
| `run_evidence`, `assistant_activity`, `harness/activity_history`, `job_adapters` | none: no new status word |
| `study_chain/feedback.py`, `eh_study.py` | none: neither reads this status |
| both loop panels | start row, value solved again, one total of solves |

The gate's stored copies hold no rows, so it cannot tell whether an old `unreachable` had solved the strictest value. All of them ask for a new run.

**Pictures** (`.scratch/reliability-search-loops/shots/`) show stored answers of real loops. Filled in by hand: the unclear first answer in `cap-again-*`; its second solve is real.

**Changed tests**
EXPECTATIONS

**Overlap.** #3060 changes the same loop files. Whoever merges second runs the loop tests of both on the trial merge. Stacked on the time-limit PR.

**Tests.** MUTANTS

SUITES

## Checklist

**Required:**
- [ ] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
