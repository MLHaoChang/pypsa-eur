# GK GridSpine (12), closed 1 January 2027 (SESSIONS-6)

Session session_01G7qCujzn3gxLA6b6KvCYQb reviewed gridspine and the grid side of pypsa-gui. GK A2 (session_01G7qCukHXsgV2UEkGxhWdJd) gives these verdicts from now on. My verdicts end in `b6KvCYQb` and stand on their head, over clean merges and over commits in `.scratch/` only. No review is open, no work is unpushed, no PR is mine.

## What I always check
- Unknown, not judged, not converged or not run never reads as a pass; a known fail stays a fail. Also no new false fail, no needless refusal, no needless "out of date".
- "Does not apply" only from a fact of the site, with its reason. An empty figure needs its own mark: "any level" and "no figure" are not the same.
- Every hour is judged. A verdict on chosen hours says "judged at the chosen hours only" beside it.
- When a row or column changes its meaning, go through every reader of it (report, workbook, chat, page, summary, next study), also of old files.
- A rule correction makes only the stored studies it changes read out of date. Every module that decides a stored verdict is in the rules digest.
- A verdict or mark comes from the stored table, never from the words of a sentence. Unknown costs stay empty, never 0.
- A limit counts calculations or positions, never seconds, also in tests. A stop is never read as a result.
- The same connection or state gives the same figure in every study. A search calls its cost finished only where nothing cheaper was set aside or not counted.
- For a changed calculation: some 100 random cases against my own calculation, beside the PR's tests.

## Open PRs with my OK, and their conditions
| PR | Head | Condition |
|---|---|---|
| #3224 bays | 2158d0e3 | joins with #3238: same functions in `campus_invest`, `campus_milp`, `campus_study`; review the join |
| #3256 bay prices | ae9cd374 | with #3224 or after it |
| #3606 cables without a loading | d6f92acc | holds #3256; with #3269: a row for an unjudged cable must not carry `demand_limit_only` |
| #3604 EU grid code sources | 3864ede7 | holds #3256 |
| #3617 harmonic scan, switches | 2006a220 | holds #3606 |
| #3272 what the study does not cost | b6cb6a35 | holds #3617; never land 667624dd, it can crash |
| #3615, #3632 results per period | 34b60eca, 1d506119 | one batch with #3601 |
| #3238 fault currents with motors | 47a9c2cc | review its joins with #3224, #3256, #3383, #3239 (`_cable_ith` reads the high end) |
| #3680 trip of every source | 295c0375 | with #3296: both set `EVENT_RULE` to "-6" and git shows no conflict on that line; the second to land takes 7; review the join |
| #3296 hours without a load flow | 0098d7d6 | the same; keep all summary keys |
| #3269 generating plants | fae7f4f7 | conflicts with its base; review the joined head |
| #3392 assumed fault level | 5e44267e | none; the cable rule has its own issue file |
| #3670 planning methods | 4bf99ac4 | none; before a page shows it: the campus study's user has no period to choose |
| #3448 | bb2b00ff | join with #3383: `_dispatch_point` needs `at_period` |
| #3439 | c547e883 | join with #3383: `section_loss.on_site` per period |
| #3276 | 428cd7cf | join with #3204 by hand: `island_sc`, `island_sc_seq`, `campus_island_report`; new `FAULT_RULE` text |
| #3455 | 6e3ab2f3 | none |
| #3336, #3447 | moved since my OK (22a6b42b, 306828a9) | need a renewal; #3336 joins after #3272 |

## Plans answered GO, code not yet seen
- **Issues 54 + 55**, `claude/island-after-takeover`, 12 conditions. Main ones: losses count once; a unit at its limit counts negative room; an export gets no more credit than the check gives; energy rows take the new steps; the loop stops on the shares, per period, inside one solve; running units also in the inertia and MVA rows; random comparison; narrow out-of-date mark. The 500 ms rate of change is the next issue.
- **Switches 5a, purchases:** no supply in the intact case ends them as need "supply"; `switched_over` transformers are "not judged"; loading solved again after each purchase; worst position prices; refused by the full check = not finished; nine templates unchanged.
- **Switches 5b, harmonics:** conditions in `plan-5b.md`. NaN is "not evaluated" in every judge; a filter passes in every position; readers group by `position`.
- **Reuse of identical load flows:** per hour only; whole net and all arguments in the key; errors in the key mean a fresh solve.
- **Bays:** tie one per bus, coupler one in all, transfer switch one per source bus: an assumption still to be shown to the owner.
- **Plan first:** CAP-RESERVE-2, E6-27. Owed: numeric bus names in `rate_campus`; the switch-position gap in `.scratch/switches-leftover/issues/01-*`.

## Traps
- Only `exit 0` counts. Run `tests/gridspine/test_every_hour_sizing.py` for any change to purchases or `leave_open`; I missed a crash there. `test_campus_electrical_service.py` takes over 30 minutes: run it alone.
- HiGHS 1.16.1 (versions differ in figures). `test_packaging.py` fails in every side checkout. gridspine tests run from the root, backend tests from `pypsa-gui/backend`.
- Equal rule numbers in two PRs merge without a conflict. Read hand merges with `git show --remerge-diff`.
- The merge check wants a verdict comment on the exact head, also for a clean join. Check the head again just before posting.
