# hvoffYqe: builder, off-grid frequency and reserves

Session session_01G7qCuivkC63sLKhvoffYqe. State of 31 December 2026, 08:10 UTC.

## Tasks

| Task | Branch | Head | PR |
|---|---|---|---|
| Issue 49: the off-grid plan keeps the frequency in range after a loss (current) | `claude/island-settled-frequency` | cfc4c5d0f493b9fcba7fcb271675c12e709ef4e5 | none yet |
| E8-36 + E4-44: ELCC of small assets | `claude/elcc-small-assets` | 9a4504ce3d0fa89e6f15dddf21187325fe7fdda6 | #3304 |
| the same, one commit with tests only, kept apart so approvals stay | `claude/elcc-small-assets-wip` | 1e9d0fe51e4b1d7a788de686641acea31a4adee8 | goes into #3304 with its master merge |
| E9-01 PR 3: static island checks at every hour | `claude/island-static-every-hour` | 24a0fbe78988199d04197d19c3ec056437de3dca | none; waits for #3216 on master |

## Done

Merged: #3095 #3124 #3172 #3219 #3241 #3261 #3267 #3290 #3318 #3329 #3436 #3480 #3493.

## Unpublished

Only throwaway measuring scripts. The issue 49 head is work in progress: a merge of master 20b89ef806 whose tests are still running, and no pre-push check yet.

## Next steps

**Issue 49**
1. `tests/test_microgrid_island_frequency.py::test_a_microgrid_that_lacks_stored_energy_is_told_so` fails on the branch: it expects a note "runs empty after 20 s". Cause not known. Compare the notes in `recommendation["capacity"]` on master and on the branch.
2. Tests of the merge: `test_campus_island_cuts`, `test_cut_origin`, `test_cut_origin_shown`, `test_island_cuts`, `test_island_settled_rows`, `test_solve_rules`, `test_damaged_campus_files`, `test_island_study`.
3. `scripts/coord/prepush.sh`, then `scripts/coord/mutants.py` on `services/solver/island.py` against `tests/test_island_settled_rows.py`, and on the other changed service modules. Survivors go into the PR text.
4. Open the PR (label `lands-in-batch`). Reviews: GK GridSpine (12), second pass (18), UX (68), Security (15, because `solver/island.py` conflicted in a merge). Then the head to the Merge lead.
5. Tell the planning lead the figures and #3561's builder the result for hour 134.

**#3304**: no master merge until the Merge lead names the batch and the engine revision number (12 in the branch, 13 void, master was at 15). It lands after #3277. Seven conflicts: `copt.py`, `copt_endpoint.py`, `engine_revision.py`, `views_adequacy.py`, `FmeaTab.tsx`, `adequacy.tsx`, `fmea.ts`.

**E9-01 PR 3**: after #3216, merge and use its `planning_hours.hour_ranges`; list every reader of the six result tables in the PR text.

## GK GridSpine on issue 49 (by message, 31 December, 03:39 UTC)

1. Loss of the grid while exporting: a genset counts at most with its output, and with droop at most with its droop gain. Test against the check itself, failing on master's rows. Done.
2. Import with an isochronous genset: two tests, just above and just below the room the battery leaves open. Done.
3. Loss of a charging battery: the batteries' power row as on master, plus a settled row with the running gensets. Only the settled row where there is no genset. If the solve time grows measurably, send the numbers first. Done; it does not grow.
4. A campus run without the record of the plan's rule refuses its cuts and its recommended grid-forming settings. Done.
5. Gensets of several units in hours already off the grid: an issue of its own. Done, issue 54 on the branch.

No approval of any head exists yet. UX (68) finds the row names fine and wants the head when the PR is open.

## Measurements for issue 49

HiGHS 1.16.1, solve and frequency check of the example. "Before" is master cf449f89f5, for the two fixed cases an older master. "After" is the branch before its last two master merges.

| Case | Yearly cost, EUR, before and after | Failing hours |
|---|---|---|
| One year, own sizes | 3,642,289.09 both | 0, then 0 |
| One year, 5 MW new battery, fixed | 3,357,586.69 both | 1, then 0 |
| One year, 3 MW new battery, fixed | 3,981,800.03 both | 5, then 0 |
| Staged | 38,462,235.94 both | 0, then 0 |

- Staged example: solve 20.9 s before, 20.2 s after. NPV before tax 41,588,017, then 41,577,294 EUR.
- Hour 134 of the integrated design's microgrid example (two new 1 MW batteries): failing hours 1, then 0; without the sharing between equal batteries 3, then 0. Running cost 4,410,726.94, then 4,411,058.85 EUR a year. The verdict stays "not decided", since some hours can't be judged.
- The hour cases in `test_island_settled_rows.py` on master cf449f89f5: the export, charging-battery and several-unit cases fail, as they should.
- Test groups on 5af22a8361: all near groups pass except the failure under "Next steps" and two tests corrected in a7e5cfe83f.

## Only this session changes at the moment

`services/solver/island.py`, `campus_island_cuts.py`, `campus_island_verdict.py`, `campus_island_tuning.py`, `services/solver/cut_origin.py` (the plan's rule), `tests/test_island_settled_rows.py`. The files of #3304 until it lands.
