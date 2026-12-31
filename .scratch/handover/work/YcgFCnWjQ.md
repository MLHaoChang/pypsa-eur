# Reliability engine: E4-13, E4-22, E4-23

Session `session_01G7qCukpB6eZD4YcgFCnWjQ`, builder. Written 31 December 2026, 10:50Z. This session ends here.

## Open PRs

| Task | PR | Branch | Head |
|---|---|---|---|
| E4-13 part 2: outages of lines, transformers and links inside a site | #3497 | `claude/branch-outages-in-the-range` | c7f4ec824083c6786244bd0e6335f978137145fe |
| E4-13 part 3: capacity credits on the simulated site | #3508 | `claude/capacity-credits-count-the-site` | e936884f7bb8b6b57a3a362c050b8f219b7f8dcd |

#3430 (E4-16, E4-17) has another builder now, head 6cfbb3c5f68ba994bd600a235f204686dc888c26 when I looked.

## Next step for #3497

It had all four OKs on c7f4ec8240 (29 December). The merge with master changes code by hand, so they must be renewed.

1. **Wait for the Merge lead's word on the commit to merge.** On 31 December, 02:58Z they said "after #3404, revision 20". Since then #3385 and #3404 are on hold, and `NEXT.md` puts #3497 after #3295, #3314, #3328, #3331 and #3473. So ask for place and number again.
2. Merge that commit. Against master 20b89ef806 these clash: `engine_revision.py`, `enough_draws.py`, `lole_verdict.py`, `tests/test_integrated_design_inputs.py`, `tests/test_reliability_engine_revision.py`. Sentences that open with "Not decided" need #3567's "Reliability goal not decided".
3. Replace the placeholder 28 by the given number, in: `engine_revision.py` (constant, history text, `_made_with(loop) >= 28`, `made < 28`), `tests/test_reliability_engine_revision.py` (28 three times, with `range(13, 28)`) and `tests/test_adequacy_single_feeds.py` (27 as the old number). #3437 used 28 as a placeholder too. Name these places in "ready for batch".
4. Tests: every backend file that names a changed module, `test_integrated_design_inputs.py` (a new module must be registered there), `test_investment_case_tripwires.py`, `smoke/template_parity_fixture.py`, `tests/run_qa_drivers.py` as a script, the page tests, the type check, prepush.
5. Push once, ask GK A2, second pass, Security and UX to renew, then "ready for batch <sha>" to the Merge lead.

## Then

- **#3508:** it stands on 906237e9f7 of #3497, not on its last head. Merge #3497's new head, test, push. UX OK given on e936884f7b; the engine review waits until after 4 January 17:00Z.
- **E4-23, step 1:** plan and GK A2's GO with ten points in `YcgFCnWjQ-e4-23-plan.md`. Starts on the coordinator's word, after #3497. Before the run on the templates, send GK A2 the number of flow problems and the time for one.
- **PR 2 (E4-01), PR 3 (E4-04), E8-28/29, small tests and ideas:** `YcgFCnWjQ-later-work.md`.

## Done, on master

#3111, #3326, #3305, #3377, #3450, #3545, #3230 (engine revision 12), and since 31 December 02:43Z #3470 (E4-13 part 1) and #3484 (E4-22).

## Unpublished

Nothing. Four branches went to `-wip` names on 31 December, without the prepush check; the later-work file says what each is. Left out on purpose: trial merges of groups that have landed, two edits that are on master in final form, and lists of test files.

## Measurements

One core, HiGHS 1.16.1, goal 3 h/yr, #3567 alone against #3470 + #3484 (30 December), loop with an energy limit and loop with a reserve margin:

| Site | Before | Now | Draws for a plan |
|---|---|---|---|
| Microgrid | 11 s, 13 s | 12 s, 13 s | 64,000 |
| Microgrid, staged | 57 s, 116 s | 57 s, 117 s | 64,000 and 128,000 |
| Data centre | 99 s, 103 s | 87 s, 88 s (goal missed) | 256,000 before, 2,000 now |
| Harness pilot's site | 10 s | 314 s | 16,000 before, 256,000 now |

## Files only this work should change now

`services/adequacy/single_feeds.py` and `site_shortfall.py`, until #3497 and #3508 are in.
