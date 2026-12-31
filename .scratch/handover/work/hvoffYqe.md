# hvoffYqe: builder, off-grid frequency and reserves, and the engine changes of the closed sessions

Session session_01G7qCuivkC63sLKhvoffYqe. State of 31 December 2026, 17:00 UTC.

## Tasks

| Task | Branch | Head | PR |
|---|---|---|---|
| Issue 49: the off-grid plan keeps the frequency in range after a loss | `claude/island-settled-frequency` | 70105d206bf4f4bd51ab3f90324f61a76f237650 | #3635; tests-only commit since the OKs; UX renewed, GK GridSpine, Security, second pass asked |
| Years of service of a campus's cables (one guard added for the merge lead) | `claude/campus-build-years` | 8f5de15e12f98b5e13002d7215b08f2042deeba4 | #3383, second pass, GK and UX OK; Security asked |
| A load named like a bus | `claude/bus-carrier-by-name` | eea40d941e22dc45e7f0b76854705bc593b94ca3 | #3301, all OK |
| E5-21: ageing on both sides | `claude/ageing-both-sides` | e0d3eabe04fe9598c9e782600500c58e46c9f831 | #3560; next head on `claude/ageing-both-sides-wip`: #3695's store, the new #3635, all asks. Left: one timing check (`test_ic_sensitivity_e2e`), PR text, push, all reviews |
| The comparison site is solved again when its inputs change (early batch) | `claude/comparison-site-inputs` | ab9b670b6d2875c7e562a4057e9352aaf4f493a5 | #3695; all four OK on a7f09341, tests-only commit since, renewals asked |
| Imported project files are checked before they are used | `claude/imported-files-check` | e7182faba44ba40813276850f034a6a52666552a | #3690, taken over; second pass (17) open; lands with or after #3383 and #3272 |
| Motors in the fault level | `claude/fault-motors` | 47a9c2ccbd2ba957b313322912072558b3d0e5af | #3238; its join with #3272, #3383, #3617 is on `claude/fault-motors-wip` |
| Wording and missing tests after issue 49 | `claude/island-check-words` | fb0fd71f25c018ca28a6108f0b9659ee047f6aed | none yet; open it when #3635 is on master |
| Issues 54 and 55, plan approved, no code | `claude/island-after-takeover` | 6366fe97b4 | after #3635 is on master |
| E8-36 + E4-44: ELCC of small assets | `claude/elcc-small-assets` | 9a4504ce3d0fa89e6f15dddf21187325fe7fdda6 | #3304; tests on `-wip` @1e9d0fe51e |
| E9-01 PR 3: static island checks at every hour | `claude/island-static-every-hour` | 24a0fbe78988199d04197d19c3ec056437de3dca | none; #3216 is on master, so it can open |

## Done

Merged: #3095 #3124 #3172 #3219 #3241 #3261 #3267 #3290 #3318 #3329 #3436 #3480 #3493. Handed to the merge lead: #3600 with #3656, #3272.

## Next steps

1. **#3238:** the joined tree passed the gridspine suite; after the backend campus tests one push; GK GridSpine, Security and second pass read the join.
2. **54 and 55:** plan with both gatekeepers' conditions in `.scratch/integrated-design/plans/54-55.md` on the branch. The coordinator wants the figures before and after for the owner before it lands. Then the first 500 ms after a loss, as an issue of its own.
3. **#3385** (note `Kis2Nu95.md`): `claude/gensets-fail-to-start-wip2`. GK A2's answers of 31 December are built and #3331 is joined; master 6811403487 joined; left: the revision number from the merge lead, new template figures, full suites, PR text. The answers: fewer draws only for a case that was undecided at its last look; the error is split in advance, half for each pair of runs, and covers the joint allowance too, with a test over many seeds; shared failures may begin as in the long run if repair times are exponential; an entered start chance replaces the 1.88 % too. The text names what keeps the good end open, and the table names that change for the owner.
4. Then #3448, #3273 (after #3269), #3231, #3276, #3497, #3508, #3430, #3547, #3401, #3473, #3404, #3170, E8-10, and last #3157.
5. **#3304:** no master merge until the merge lead names the batch and the revision number. Seven conflicts: `copt.py`, `copt_endpoint.py`, `engine_revision.py`, `views_adequacy.py`, `FmeaTab.tsx`, `adequacy.tsx`, `fmea.ts`.
6. **E9-01 PR 3:** use #3216's `planning_hours.hour_ranges`; list every reader of the six result tables in the PR text.

## GK GridSpine on issue 49 (by message, 31 December, 03:39 UTC)

1. Loss of the grid while exporting: a genset counts at most with its output, and with droop at most with its droop gain. Test against the check itself, failing on master's rows. Done.
2. Import with an isochronous genset: two tests, just above and just below the room the battery leaves open. Done.
3. Loss of a charging battery: the batteries' power row as on master, plus a settled row with the running gensets. Only the settled row where there is no genset. If the solve time grows measurably, send the numbers first. Done; it does not grow.
4. A campus run without the record of the plan's rule refuses its cuts and its recommended grid-forming settings. Done.
5. Gensets of several units in hours already off the grid: an issue of its own. Done, issue 54 on the branch.
