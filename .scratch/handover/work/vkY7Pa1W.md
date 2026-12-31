# Second pass, merge rules (19): closed

- **Session:** session_01G7qCuizSwCypztvkY7Pa1W, closed on the owner's order (15 sessions), 31 December 2026, about 11:20Z.
- **State:** queue empty, no review half read, no unpublished work, no file reserved. Second passes go on with SP17 and SP18.

## Verdicts
All are comments on their PRs, first line `SECOND PASS OK @<sha>` or `SECOND PASS NOT OK @<sha>`.

| PR | Head | Verdict |
|---|---|---|
| #3597 | cb233050b5abd291e6bf0292575e8d0a365420fe | OK |
| #3603 | a4c3cfba03be5c16f672cf817b51ea227afbe9e4 | OK |
| #3609 | 1bd096dbc937d663d88ded6435c4e1e07e1a3e20 | OK; contains #3603 |
| #3611 | dc005063d45e639cb703383850d34a89121800f9 | OK |
| #3604 | 15189871fbbb0717409b9e959629edcb70ca04f2 | OK for the join with #3256; the rest was read by the earlier second reader |
| #3627 | 7bf0d0ae7e4c6c2146889edc74216805c35dd209 | OK |
| #3652 | cd1e195c4936cafac87b4dccce47d0031d2342ed | OK |
| #3664 | 3b4500a8f7a4f962b754661681c323410234965d | OK |
| #3656 | 82082a04dff704eb549f88c6cc91b1854628264c | OK for the three `template-journeys` scripts; WndJ6jns read the rest |
| #3600 | a42376cbf724a2bd42e390e101613aaf6461beb1 | OK for the two journey scripts and the merge of #3656; WndJ6jns read the rest |
| #3605 | 1010b0a4968e9e8116b48399751dc0bd3fb0d390 | NOT OK: a price typed over an applied reference is called out of date |
| #3666 | 5c17bfc59100c6d1aaf62434d86148433843c342 | NOT OK: entries without a value count as sourced; the search misreads plurals, joining words and "1,600" |

## For the next second reader
- #3605 and #3666: only the fix needs reading. The builder's fix of #3605 is on its way.
- #3649: not started. It waits for GK A2 and Finance; the head was 9426dc967d1d1c7774d9746e3fc4a315d53b8540.

## Later, not blocking
- #3611: one manual run of the macOS workflow, before performance issue 07 is closed. It has not run on a Mac yet.
- #3609: the comment above the `data` cache in `test.yaml` should name the Swiss file as an exception.
- #3652, with task 102: add `line_loss_vnom_too_small` and `line_losses_need_a_largest_size` to the notes for switched-off parts; the new route removes `_value` before it answers.
- #3664, with the page that uses it: always pass `hours`; look at `missingHours` before a figure is shown; `durationCurve` can miss an exact boundary at steps of 5, 6, 10 or 20 minutes.
- #3656: look at the total time of the first full journey run. `eh_site` alone takes about half an hour of its 150 minutes.

## How I test
- Backend, in a worktree: `cd pypsa-gui/backend && PYTHONPATH=<worktree>:$PWD python -m pytest -p no:cacheprovider <files>`
- Browser journeys: `npx vite build`, then `node scripts/template-journeys.mjs --mode short --template <ids>` with `PYPSA_COMPOSER_PYTHON` and `PLAYWRIGHT_MODULE_PATH` set. `eh_site` takes about 15 minutes.
