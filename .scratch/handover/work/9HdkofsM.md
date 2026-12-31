# GK merge rules (3)

- **Session:** session_01G7qCuiPdRtbxXd9HdkofsM. Reviews gate files (merge scripts, CI workflows, decision log). Pushes no code.
- **State:** 31 December 2026, about 09:05Z. Queue empty. No review half read, no unpublished work, no worktree open, no file reserved.

## Verdicts, all on GitHub, each for the exact head only
| PR | Head | Verdict | Still to come |
|---|---|---|---|
| #3603 | a4c3cfba03be5c16f672cf817b51ea227afbe9e4 | GK OK | in batch #3624 |
| #3609 | 1bd096dbc937d663d88ded6435c4e1e07e1a3e20 | GK OK | contains #3603, so not before it. The batch's Integration run is the first real test of the new cache steps |
| #3611 | dc005063d45e639cb703383850d34a89121800f9 | GK OK | one manual run on real Macs; performance issue 07 stays open until then |
| #3614 | 6f2d5907184372cda40d63fa2fbb92782eea27cf | gate-file part fine; GK app gave the verdict | second pass, then the owner |
| #3623 | 60c4a92dbd1395b3687aa9ad39a9b26ed25f65b1 | GK OK | replaces #3616 and #3621 |
| #3630 | 8be44e44a9289ac2cd86ac6190182416f407b031 | GK OK | holds #3623, so not before it |

Given by message only: #3600 @4444e3bf2bfbdaa91c1548fc94b650222700150b, owner-decisions.md only: fine. The PR has a newer head (c1dc3027), not read.

## Known gaps, none blocks
- template-journeys.mjs:497 (gap 05) can still hide a lost mode click.
- build-macos.sh: no test notices if `git diff --quiet HEAD` loses `HEAD`; untracked test files are not refused.
- test.yaml: the comment above the data cache is no longer exact for the Swiss file (a dead link does not show).
- .scratch/integrated-tool-2026-12-31: when #3597 was read, task 01 was not marked done and plan.md still named 4 January as the start.
- `tests/test_coord_brief.py` (folder `tests/`) fails twice on master and no CI job runs it: repair or remove.

## Next
- Later parts of TEST-TIME-1 (split of test_built_rings, shard_times.json): each needs a plan before code.
- New heads of the PRs above need a new OK.

## How it tests
- In a detached worktree, on the head and on its merge with current master, before every OK: `python -m pytest --noconftest -q test/test_coord_*.py test/test_ci_*.py`, split over 4 processes, then `pypsa-gui/backend/tests/test_coord_scripts.py`. Last result on 60c4a92d: 1130 passed, plus that file.
- For a clean merge: compare `git merge-tree --write-tree <parent1> <parent2>` with the head's tree.
