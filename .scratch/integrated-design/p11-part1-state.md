# Issue 16, part 1: where it stands (29 December 2026)

| Slice | PR | State |
|---|---|---|
| Reading, hourly plan | #3294, #3310 | in master |
| Range | #3312 @c4ea464dd3 | both reviews done, with the merge lead |
| Result | #3320 @821ed97c6b | both reviews done, lands after #3312 |
| Units with a minimum load (ammonia) | #3422 @72f1370ebf | all reviews done, with the merge lead; lands together with #3312 and #3320 |
| Bought-in product | #3500 | reviews done on b439c853e9; gets #3422's new head by merge, then lands after it |
| Concentrator | none | plan for a fresh builder: `p11-part1-concentrator.md` |
| Hybrid plant | none | needs #3120 |

Not counted yet: a supplier with a limit for the year. It is left out and named.

## Conditions for the first PR that starts the study from a route, a tool or a runner

From the security reviews of #3320 and #3422:

- limits on the years and the make-up period a user can ask for;
- a limit on how many such studies run at once, and on the plans kept in memory per process;
- a stop that also ends a long search with one worker;
- the study runs in a thread of its own or in the worker processes, never in a thread that later solves a project. HiGHS keeps the number of threads of the first solve in a thread of the app and refuses another one without an answer, so a project with `threads` in its solver options would fail after a study.

UX wants to review the PR that first shows the delivered share on a page.

Don't compare the ammonia template's figures across versions of HiGHS before the concentrator's rule is in: they move by 0.4 % of what is missed.

## Part 2, the verdict

"Not decided", with the reason, when:

- a goal is missed and part of the loss is an amount that ran out while another product was made up;
- a goal rests on a range with `NOTE_SHARED`, or a common cause is not counted (`NOTE_NOT_SHARED`);
- a goal is missed by less than the held-back hours could bring; name those hours;
- a period has `not_decided`.

Part 2 also

- names the draws it needs and a missing capacity of the delivery connection;
- says wherever "reached" is said that the minimum load and ramps of generators are left out;
- tells the user that a unit is kept running wherever it can be, even where a stop would lose less: 2.126 % against 2.014 % lost in the ammonia template (GK A2);
- passes `diagram_names`.
