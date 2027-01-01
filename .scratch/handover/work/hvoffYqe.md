# hvoffYqe: builder, off-grid frequency and reserves, and the engine changes of the closed sessions

**1 January 06:45Z, coordinator: the joins of #3385, #3497 and #3508 (rows 1 to 3) now belong to CODEX-D as CX-143. Don't do them after the reset; start with the row after them.**

Session session_01G7qCuivkC63sLKhvoffYqe. State of 1 January 2027, 04:30 UTC, after STOP 97. Nothing runs and everything is pushed. Next work: when the coordinator wakes this session after the reset on 4 January, 17:00 UTC.

## First: after batch 97 (#3765) is live

Push only when the coordinator says so. All three in one batch, one call to each reviewer for all three, with the lines the joins changed. Numbers agreed with the merge lead: #3385 = 19, #3497 = 20, #3508 none, #3304 = 21.

| Step | PR, branch | Head now | What is missing |
|---|---|---|---|
| 1 | #3385 failed starts, `claude/gensets-fail-to-start` | fbf41969ebdf4d9c2bb68fae6f86e22731748de4, all OKs (GK A2, UX, Security, second pass), CI green | The join `claude/gensets-fail-to-start-wip2` @85637d0f0c (with the old 97, #3762 @a1c24d96). Merge the live master, prepush, push, renewals. New beside the join: one line in `inputs.RULE_HELPERS` |
| 2 | #3497 branches inside the site, c7f4ec824083c6786244bd0e6335f978137145fe | `claude/branch-outages-join-wip` (newest head) | Merge step 1, **clear the failure below**, prepush, push to the PR's branch, body, reviews |
| 3 | #3508 capacity credits, e936884f7bb8b6b57a3a362c050b8f219b7f8dcd | `claude/capacity-credits-join-wip` @7de2ec3736 (holds all three) | The same. GK A2's three points are done: a removed unit charges no store behind a shut connection, the key reads the order of the maintenance windows, failed starts of a removed set don't count; tests in `test_adequacy_elcc_site.py` |

- **Open failure on 7de2ec3736:** `test_run_profile_microgrid.py::test_the_hand_off_run_on_each_template` ends at `result_gate`, needs_user, where `handoff`, completed is expected. Not looked at yet: run it on 85637d0f and on c7f4ec82 to see which side it comes from.
- Tests so far: 21 of the 112 closest files pass on the joined code. On #3385 alone 232 of 387 files passed and none failed.
- Lines the joins decided: `eh_study._stage_mc_certify_ranges` (the note on branches always comes last), `critical_load_gate.withheld` (takes the "goal is met" note away with the pass), `enough_draws.draw_plan` (the margin also in the run at the worst chance of a failed start), `mc_loop_runner`, `margin_loop_runner`, `site_shortfall.out_of_reach`.

## All pull requests

| PR | Exact head | What is missing | Next step |
|---|---|---|---|
| #3416 real starts | 0f0ad4611eeba8525b2ed0ceca67e421249a8c6d | The owner's yes to this head (`template-journeys.mjs`). All OKs: GK A2, Finance, UX, second pass, Security | "Ready for batch" to the merge lead once the yes is there |
| #3392 | 0aa5e421ffc244a8a59f1c6cf3ed5d70d6c4a024 | Nothing, batch 99 | Push nothing |
| #3408 | 9c13d1f847bf2cd22f8b75dea277195c8ccfcba9 | Nothing, batch 100 | Push nothing |
| #3692 | 32078cb4890ffb15449db89bc937484bee9a7aba | Nothing: test input only, GK and Finance renewed; with master the other tests of the same key pass | Push nothing |
| #3680 | e607636e49299a7e00fc404649fc6ba11fd71d51 | GK renewed; test line and a clean merge of master bab0341b | The merge lead places it |
| #3296 | 0098d7d6fd0457c177c811b03d6c3638434a4132 | Join with #3680 and master on `claude/frequency-without-flow-join-wip` @66d454837f, EVENT_RULE -7; 13 frequency test files pass, the rest not run | After #3680 is on master: rest of the tests, prepush, push, GK, UX, Security, second pass |
| #3336 standing boards | 2e26931e290ac2fadf8ad286e5d577c9d8b68fe4; next `claude/standing-boards-wip` @23dc4173e2 | `eh_microgrid_staged` measured: no cost, size or verdict differs. Left: eh_h2_hub_staged, eh_concentrator_staged (`hvoffYqe/measure_campus.py`, copied into backend/tests as `test_zz_…`, never committed there) | Then push, text `eR6JHCau/pr-3336.md`, GK, second pass, Security, UX, Finance |
| Up to 256,000 years | `claude/more-simulated-years` @9f361e90df, no PR yet | Text `hvoffYqe/pr-more-simulated-years.md`, measured; GK A2 agreed | After #3385 and #3416: merge their final heads, prepush, open, show the owner the table |
| #3238 motors | 47a9c2ccbd2ba957b313322912072558b3d0e5af; join `claude/fault-motors-wip` @82a7d44d56 | gridspine suite passed; campus and gridspine files one by one: 36 pass, none failed, not finished | Rest of the campus files, prepush, push, GK GridSpine, Security, second pass |
| #3560 ageing | 84f10adf46c2413d711c1b831f30165c2733b45f; next `claude/ageing-both-sides-wip` @2345e5870d | Waits for #3692 and #3690 (97) | Join by hand in `finance_case.py`; Finance's conditions in `kBFeoGDB.md`; all renewals |
| #3668 imported project files | its own head | #3224 on master | Merge master, then reviews |
| #3661 lock of the figures | b005ffdd1fa89a9a88999243632ed64e8c44d33f | The merge lead names the master commit | Merge it, write the three files anew (`TEMPLATE_LOCK_WRITE=1`), GK renews |
| #3269 generating plant | fae7f4f722087e0aecdddff4ac6174064fee041b | Clashes with master in seven files | Join by hand, renewals; then #3273 |
| #3304 ELCC of small assets (21) | 9a4504ce3d0fa89e6f15dddf21187325fe7fdda6, tests on `-wip` @1e9d0fe51e | After #3508, which changes `elcc.py` too | Join by hand |
| Issues 54 and 55 | `claude/island-after-takeover` @bf87428a3c | Plan with conditions is on the branch, no code | Tests first; before and after figures to the coordinator before it lands |
| Words and tests after issue 49 | `claude/island-check-words` @fb0fd71f25 | No PR yet | Merge master, prepush, open |
| E9-01 PR 3 | `claude/island-static-every-hour` @24a0fbe789 | No PR yet | Use `planning_hours.hour_ranges`; delete `test_zz_tpl.py`; list the readers of the six result tables |

Then, in this order: the template values, #3447, #3455 and issue 53 of `eR6JHCau.md`; #3448, #3231, #3276, #3430, #3547, #3401, #3473, #3404, #3170, E8-10 (`claude/time-limited-solves` @c1fc65fec2), #3324; last #3157.

## Done

Merged: #3095 #3124 #3172 #3219 #3241 #3261 #3267 #3290 #3318 #3329 #3436 #3480 #3493 #3301 #3383 #3635 #3695. Handed to the merge lead: #3600 with #3656, #3272.

## GK GridSpine on issue 49 (by message, 31 December, 03:39 UTC)

1. Loss of the grid while exporting: a genset counts at most with its output, and with droop at most with its droop gain. Test against the check itself, failing on master's rows. Done.
2. Import with an isochronous genset: two tests, just above and just below the room the battery leaves open. Done.
3. Loss of a charging battery: the batteries' power row as on master, plus a settled row with the running gensets. Only the settled row where there is no genset. If the solve time grows measurably, send the numbers first. Done; it does not grow.
4. A campus run without the record of the plan's rule refuses its cuts and its recommended grid-forming settings. Done.
5. Gensets of several units in hours already off the grid: an issue of its own. Done, issue 54 on the branch.
