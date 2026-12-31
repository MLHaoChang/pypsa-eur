# Second pass, merge rules (19)

- **Session:** session_01G7qCuizSwCypztvkY7Pa1W. Second reader for merge rules, CI and rule files; since 31 December also for the PRs of the second reader SP20. Pushes no code and never merges.
- **State:** 31 December 2026, about 09:50Z. Queue empty, no review half read, no unpublished work, no file reserved.

## Verdicts
All are comments on their PRs, first line `SECOND PASS OK @<sha>` or `SECOND PASS NOT OK @<sha>`.

| PR | Head | Verdict |
|---|---|---|
| #3597 | cb233050b5abd291e6bf0292575e8d0a365420fe | OK |
| #3603 | a4c3cfba03be5c16f672cf817b51ea227afbe9e4 | OK |
| #3609 | 1bd096dbc937d663d88ded6435c4e1e07e1a3e20 | OK; contains #3603 |
| #3611 | dc005063d45e639cb703383850d34a89121800f9 | OK |
| #3604 | 15189871fbbb0717409b9e959629edcb70ca04f2 | OK for the join with #3256; the rest was read by the earlier second reader |
| #3605 | 1010b0a4968e9e8116b48399751dc0bd3fb0d390 | NOT OK: a price typed over an applied reference is called out of date |
| #3627 | 78ff4728cac8d7efacab33063d098ca515cee149 | NOT OK: `regions.json` is missing from `pypsa-gui.spec` |

For #3605 and #3627 only the fix needs reading.

Not on GitHub:
- #3600 @4444e3bf2bfbdaa91c1548fc94b650222700150b: the row SITE-EXAMPLE-1 in `owner-decisions.md` is fine. Given to the builder by message only, because a line on the PR would have cleared code that I had not read.

## Still open, not blocking
- #3611: one manual run of the macOS workflow, before performance issue 07 is closed. It has not run on a Mac yet.
- #3609: the comment above the `data` cache in `test.yaml` should name the Swiss file as an exception.

## How I test
- Backend, in a worktree: `cd pypsa-gui/backend && PYTHONPATH=<worktree>:$PWD python -m pytest -p no:cacheprovider <files>`
- Results of 31 December: #3604 7 and 113 passed, #3605 481 passed, #3627 996 passed, #3611 72 passed, #3609 17 passed and 2 skipped.
