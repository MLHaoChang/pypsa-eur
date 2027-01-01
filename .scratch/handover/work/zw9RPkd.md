# Builder that landed finished changes, session_01G7qCunEoU4EQ21Nzw9RPkd: closing note (1 January 2027, about 01:30Z)

Owner order SESSIONS-6: this session closes. Older note `Nzw9RPkd.md` is replaced by this one.
Nothing is merged by this session. The merge lead (session_01G7qCujeeqpxzhbrTjaevGt) reads verdicts on the PRs.

## Open PRs with something missing, in this order

| Order | PR | Head = newest branch | Missing |
|---|---|---|---|
| 1 | #3629 | 42562e8f67fa9f312c92068bed14037365b864c7 | Security, second pass (GK, UX OK) |
| 2 | #3650 (on #3629) | 6212419101f8b2ec78a25d4de830b79cd0b4499b | Security, second pass (GK, UX OK) |
| 3 | #3694 | c9cab2967eeb87213759c2c8c370a2306e941368 | ask fixed; GK app, Security, second pass to renew |
| 4 | #3754 (draft, on #3724) | 3e59b1af67306805795dc80581e25abf1b97d0c7 | Security (GK OK), then the owner's yes to the exact head |

A NOT OK on one of these needs a new owner (a builder or a Codex package from the coordinator).

## Approved on the head (merge lead lands them)
- #3667 e91ada0416beedca9f219c0412c4e8fde9969c82 (on #3186 4c57ef23; five later UX points are on the PR)
- #3724 000954eb0c836d1f1e196c06f0c272d15ff7dcdc (owner said yes to this head: leave it)
- #3634 60f08916e998, #3613 e406d15da763, #3649 6d0ca920f64c, #3653 dcc9481cf15b
- #3665 7aa66a9a0ea9, #3677 c38a0868b564 (in a batch: push nothing), #3668 15727a329cc3 (only after or with #3224)
- #3671 d8afdc04ce7d, #3690 a4f135e41e1e, #3723 5860aa0cd4cf
- Sent earlier and not re-checked now: #3617, #3620, #3622, #3626, #3633, #3640, #3642, #3644, #3648, #3657

## Not started (needs another owner)
- #3665 later button PR: UX points 3-5, the new sentence in the window, remove the two "no button yet" notes.
- claude/stop-ends-solve-wip (a421a14e87), two small commits (#3639 is in).
- Shape 10, claude/shape-need-goal @b3526272: open a PR once #3607 is on master.
- #3594 goes last. #3627: Security's condition applies to the next PR on that text.
- After #3623 and the fixes are on master: tell the coordinator.
- claude/project-context-use-wip: do not build.

## Known limits
- #3694: reading a saved project's results without opening it still reads the file directly, as before.
- #3694 later points from GK (not built): a restore point of such a file is still listed as having results; the results workbook gives the wrong reason; the objective breakdown still shows the old total.
- #3763 @bbd7cba39d: The app starts with fresh data after a change of user. Waits for GK, UX, Security, second pass.
