# GK GridSpine (12): grid gatekeeper

Session session_01G7qCujzn3gxLA6b6KvCYQb. Reviews plans and PRs of gridspine and the grid side of pypsa-gui. Pushes no code; has no PR and no task of its own. State of 31 December 2026, 00:20Z, 1 Jan 2027.

**Where the verdicts are:** as a comment on each PR, first line `GK OK @<sha>` or `GK NOT OK @<sha>`, last line `b6KvCYQb`. An OK holds for that head, and over clean merges of master and commits in `.scratch/` only.

## Queue
| PR | Head | State |
|---|---|---|
| #3635 issue 49, frequency off the grid | 70105d206bf4f4bd51ab3f90324f61a76f237650 | OK posted |
| #3617 harmonic scan, switches | 2006a220b74020c928905af1807ed65b11916a49 | OK posted; holds #3606, #3224, #3256 |
| #3383 build years of branches | 8f5de15e12f98b5e13002d7215b08f2042deeba4 | OK posted; OKs on PRs that hold 74738c12 carry over its clean merge |
| #3224 bays, joined with #3383 | 2158d0e3bcc7b7af15647fcb9b94e7b27d2cdc34 | OK posted |
| #3256 bay prices | ae9cd374cb6da2b2487572d0f40653b04c0eda4a | OK posted; only with #3224 or after it |
| #3606 cables without a loading | d6f92acc677d2478ef3212f132520fcf2e0bfbb1 | OK posted; holds #3256 |
| #3604 EU grid code sources | 3864ede78b75f57205b957855986a68ab50a8bc7 | OK posted; holds #3256 |
| #3615 results per investment period | 34b60ecac0c2b054541ac11fcb529ecf1070d2be | OK posted; one batch with #3601 and #3632 |
| #3632 its readers outside the results routes | 1d506119091fcd8c021681e09b9bf8c957cd07f1 | OK posted; one batch with #3601 and #3615 |
| #3272 what the study does not cost | b6cb6a35ff269e86572f1b582a9d2d0bec46f640 | OK posted; holds #3617, #3606, #3224, #3256 |
| #3238 fault currents with motors, on master | 47a9c2ccbd2ba957b313322912072558b3d0e5af | OK posted; joins with #3224/#3256, #3383, #3239 to me |
| #3655 gaps in a measured record | 2a5184d58e09d832b5e8fd1bc3fa7ecf1a963fdf | OK posted |
| #3296 hours without a load flow | 0098d7d6fd0457c177c811b03d6c3638434a4132 | OK posted; with #3635 and #3383 or after them |
| #3680 trip of every source | 295c0375f054231cf5d892f2101ca60e4d62e565 | OK posted; join with #3296 to me: both raise EVENT_RULE to 6, the second to land takes 7 |
| #3681 shipped files read once | dd798aa1e722f549a6cb245b257ca71e8c2c4347 | OK posted |
| #3269 generating plants | fae7f4f722087e0aecdddff4ac6174064fee041b | OK posted; conflict with its base, joined head to me |
| #3740 board not built yet | 1d7ff970c1638b57933ce048138155d8d0debeb0 | OK posted |
| #3670 planning methods table, campus rows | 4bf99ac4596414c0fc98255e022208983a35eabe | OK posted |
| #3392 assumed fault level | 5e44267e31c02e9c5a6e99d35c7c6e8f3a708fff | OK posted; on master c0985aa5 |

## Plan answers not on GitHub (sent by message)
**Switches 5a, purchases** (plan d815930e923769a835d99f7e0f63904c0a952d6f): GO. No supply in the intact case ends the purchases as need "supply"; other needs stay, result not sound. Bays: tie one per bus, coupler one in all, transfer switch one per source bus, marked as assumption. Start after #3224, #3383, #3606, #3239, #3336. Main conditions:
- A transformer that stands alone and can be switched over (`switched_over`) has no N-1 case: "not judged", unresolved.
- A case without supply stays a fail of the campus voltage. A known fail stays a fail above the budget; the budget counts positions.
- Key of the stored fault levels: impedances, cables, STATCOMs, installed units per period, grid levels, f_hz; `adequate` anew from the present rating.
- Switch loading solved again after each purchase; an overload or an unknown is unresolved.
- Joint search: switchgear and cables priced at the worst position; refused by the full check = `finished` False.
- "No supply" per period; a dead section without load gets no purchase and no fail.
- Nine templates unchanged, and one run with two periods.

**Switches 5b, harmonics** (plan 236622aec8a447b10264609ee58f7a9ae2184c6b): GO; the builder keeps the conditions in `plan-5b.md`. Open for the next slices: `S_plant` summed over joined buses; a filter must pass in every position; emission of units that some position supplies; every reader groups by `position`; NaN is "not evaluated" in both judges and in the overall verdict; island rows never read clear; stored verdicts changed by the NaN rule read out of date.

**Issue 43, PR 2** (#3615): GO for one shared summary or refusal in the results routes. Readers outside them (workbook, report, chat, LCOE, adequacy, comparison, study chain) are the next slice. #3601, #3615 and that slice land in one batch. A stored flow dropped on load leaves no figure in report, workbook, maps or readiness card.

**Reuse of identical load flows** (TEST-TIME-1): GO per hour only, not across search steps. Build it only if at least about 4 s of the 81 s run are saved after hashing. Whole net and all arguments in the key; a hit leaves every net entry as a fresh solve does; copies; errors in the key mean a fresh solve; check switch over all templates; after #3224, #3383, #3606.

**Track Checks, task 02:** PR A is #3606. B (recording gap) and C (every source trip) GO; C brings its before/after table first.
**Not in a PR yet, plan to me first:** CAP-RESERVE-2, E6-27.

**#3617 joined with #3606:** GO for states x positions with a shared limit. A position not scanned in one state keeps every state from reading clear. A branch that is not in service counts as already out for the interlocks, listed once. The same state has the same positions in every study, or the gap gets its own issue.
**Track Checks, recording gap:** a time from a known event to the first sample inside passes without the gap added; a start read from samples adds its gap; a time over the limit by less than a coarse gap (a tenth of the limit or more) is unknown.
**Issues 54 + 55** (off-grid plan after a loss, `claude/island-after-takeover`): GO, 12 conditions. Main ones: losses once; a unit at its limit counts negative room; with an export no more credit than the check gives; energy rows take the new steps; the loop stops on the shares; running units also in the inertia and MVA rows; narrow out-of-date mark. The rate of change in the first 500 ms gets its own issue next.

## Joins that come back to me
- #3224 or #3256 with #3606 (`campus_invest.py`, `campus_milp.py`, `campus_joint.py`), and with #3238, #3239, #3188.
- #3606 with #3269: a row for an unjudged cable must not carry `demand_limit_only`.
- #3383 with #3448 (`_dispatch_point` needs the period), #3439 (`section_loss.on_site` per period), #3238.
- #3276 with #3204; #3336 after #3272; #3306 with #3243, #3239, #3224, #3174.
- Issue 49 with #3468 and #3561 (`solver/island.py`; `_chosen` in `normal_operation.py` uses `with_campus`).

## Rules I judge by
- Unknown, not judged or not converged never reads as a pass; a known fail stays a fail; no needless "out of date".
- "Does not apply" only from a fact of the site, with its reason. A missing table never means "not run".
- A rule correction makes only the stored studies it changes read out of date.
- A joint search calls its cost confirmed only where nothing cheaper was set aside or undercounted.
- Verdict and marks come from the stored table, never from the words of a sentence.

## Next step and waits
No review is open. Waiting for: the joins and slices named above.

Unpublished: nothing else. Files only I should change: none. Tests: `python -m pytest -q <files>` with HiGHS 1.16.1, gridspine from the root, backend from `pypsa-gui/backend`.
