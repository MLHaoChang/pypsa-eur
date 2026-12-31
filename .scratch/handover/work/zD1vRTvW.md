# zD1vRTvW: builder, wave 2 take-over (closed 31 December 2026, about 12:30Z)

Session `session_01G7qCukYsqu9y1jzD1vRTvW`. Order: bring #3301, #3279, #3273, #3304, #3170, #3324 to "ready for batch". Successor: `session_01G7qCunEoU4EQ21Nzw9RPkd` (coordinator's message); WRAP-UP.md names `session_01G7qCuivkC63sLKhvoffYqe` for the engines. PR text drafts are in `zD1vRTvW/`.

## PRs and branches
| What | Branch | Head | State |
| --- | --- | --- | --- |
| #3301 | `claude/bus-carrier-by-name` | `3f16c76b80680ce9351b27040a8cab8683657511` | Done. All four verdicts on this head; in batch 88 (#3676). Push nothing. |
| Stopped solves (E8-10), no PR yet | `claude/time-limited-solves-wip` | `dc13592102698d056d3af676bbb89728f730401a` | Built on master 01dbd662 + #3301. Needs its affected tests to the end, then a PR. |
| #3304 | PR `claude/elcc-small-assets` @`9a4504ce3d0fa89e6f15dddf21187325fe7fdda6`; new work `claude/elcc-small-assets-wip-1231` | `ea206188f194a2c8fae58180f860fa2edf338db5` | Rebuilt on master's table. Not on the PR. Security NOT OK on the old head is answered in code, not yet in a comment. |
| #3170 | PR `claude/reliability-search-loops` @`75164a76c8e37baf1a8333673e760d6512c166fe`; join `claude/reliability-search-loops-wip` | `a69a430a940a7d1c72381545eb795c9406e01c45` | Joined with the stopped-solve layer and master. Not on the PR. |
| #3273 | PR `claude/readiness-reactive-row` @`05406e16aa5cdd7d2e59924f410674dcdb6cae2c`; new work `claude/readiness-reactive-row-wip-1231` | `d87de6511073f8eecc017ac86948836a9c433fb7` | Two commits ready. Waits for #3269. |
| #3324 | `claude/fuel-tank-runs-empty` @`e07d81adde6dfdd08be885bb300f4a1b0b5972bf`; join `claude/fuel-tank-runs-empty-join` @40ca3dab | | Not touched. Waits for #3314 #3328 #3331 (batch 93). Task 82 follows it. |
| #3279 | `claude/one-random-stream-per-machine` @`2b023feed41c91d114d3f68c537bc67de0fa956d` | | Not started (last in the order). |

Unpublished: nothing. The side branches `...-wip` of #3304 and #3273 without the date are the former builders'.

## Stopped solves (E8-10): next steps
1. `scripts/coord/affected-tests.py --base origin/master --jobs 3 --wait` to the end (547 files, about 4 h on 4 cores). My run was stopped at 245 files, all passing, after the last fix. Two of master's source tests needed an entry for `stopped.counted_windows` (`test_energization_extendable.py`, `test_inactive_parts.py`); both are in the head.
2. Merge master (a trial merge with 20b89ef80 had no conflict), prepush, push, open the PR on master with `zD1vRTvW/pr-text-stopped-solves.md`, label `lands-in-batch`. It needs no engine revision (tell the merge lead: it asked).
3. Reviews: GK A3 (plan A, conditions A1 to A6 in `.scratch/time-limited-solves/handoff.md`, "Comments"), second pass, UX, Security. Say: the lever table and the island planning keep a simulated stop; a failed run's condition is the bare word; binary sizing rounds keep the earlier rule; the mutation run was not repeated.

## #3304: next steps
- **The merge lead changed the plan at 08:59Z and 10:13Z:** #3304 comes directly after #3656 @`82082a04dff704eb549f88c6cc91b1854628264c`, and its engine revision is **18** (my branch says 20; #3497 gets 19, #3276 gets 20). Join that head locally, change `ENGINE_REVISION`, the docstring, the rule `_made_with(record) < 20` and row 20 of `tests/test_reliability_engine_revision.py` to 18, and remove the line marked `TODO-MERGE` there. Push only when the merge lead says so. #3301 may be taken in as its PR head, never as a batch commit.
- What the rebuild does: `services/adequacy/copt.py` keeps master's table and adds an exact table per kind of unit when the sizes do not fit a step, within limits (`MAX_CELLS` 2,000,000, `MAX_WORK` 1,000,000,000, `MAX_TABLE_STEPS` 1,000,000). `MAX_WORK` is my choice from a measurement (work 4e7: 1.3 s; 6.9e8: 20 s; 6e9: 186 s under load, and the route holds the project lock): GK A3 and Security have not seen it.
- GK A3's conditions B1 to B9 are in `.scratch/engine-check-2026-12-22/issues/e4-44-*.md` on the branch. Findings for them: nothing takes a verdict or a firm credit from the table; rule 20 spares no template (all nine have links); a load within 0.000001 MW above a state counts as met on every table; #3547 passes a 0.1 MW step to `build_copt`: check when it lands.
- **Template figures (B8) are not measured.** `smoke/template_numbers.py against <master> --jobs 1` takes 6 to 10 h; my run was stopped with master's side at 8 of 9. The approved figures are in the PR's present text (data centre 0.52673 to 0.52677 h; staged 7.223 to 7.043 h). A figure that moves against them goes to the coordinator first. In the draft the places `TEMPLATE-TABLE` and `CHECKS` are still empty.
- Passed on ea206188: `tests/test_adequacy_small_sites.py`, `test_adequacy_copt*.py`, `test_adequacy_plant_units.py`, `test_reliability_engine_revision.py`; a run of 114 adequacy test files had 8 failures (tests that pinned master's 1 MW import step), each moved and green alone; frontend tsc and vitest of the touched files. Not run: prepush, parity fixture, tripwires, QA drivers, scanners, affected tests, `npm run build`.
- Then: PR text, one push, renewals from GK A3, second pass, UX, Security.

## #3170: next steps
- The join keeps the loops' search on both sides and takes master's rules (outages drawn until a plan is decided; a plan that cannot be judged ends the search with its reason and keeps a pass in hand; the sentences on what a search did not try). `margin_loop_runner.py` drops master's `_ceiling_missed`, `_last_at_ceiling`, `_solved_margin`: the loops never ask beyond the ceiling.
- Tests changed for the join (name them in the PR text): two outage draws per search with master's arguments; staged hydrogen hub and microgrid [2.0] end "unreachable" as on master with 3 solves, not 2; an old stopped or failed search reads "not evaluated" (master); margin cost 42409.3374; `closing_solve` in the list of solves that follow another rule.
- Passed on a69a430a: coupling, coupling endpoint, margin loop, run profiles (hydrogen hub, microgrid), `test_studies_off_shared_lock.py`, `test_time_limited_solves.py`, run gates, both source tests; vitest of the loop panels (7 files, 230 tests); tsc. A wide run (129 files) was stopped at 90 % with one failure that I did not get to read: rerun `pytest tests/test_adequacy_*.py` first.
- Not run: QA drivers, prepush, affected tests, `npm run build`. New sentence combinations in the verdict go to UX. Push after the stopped-solve PR exists; it builds on that head.

## #3273
Rerun prepush when #3269 is live, push the two commits, add `zD1vRTvW/pr-text-3273-addendum.md` to the PR text, then GK, UX, second pass, Security.

## Open remarks that can wait
- #3301, UX: the note could name the effect ("This sweep ran before it, so its unserved energy can be too high or too low.").
- #3301, second pass: no test hands the sweep rule a record without rows.

## Files only the successor should change
`services/adequacy/copt.py`, `engine_revision.py` (for #3304), `coupling.py`, `coupling_loop_runner.py`, `margin_loop_runner.py`, `services/solver/stopped.py`.
