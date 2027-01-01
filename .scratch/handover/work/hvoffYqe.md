# hvoffYqe: builder, off-grid frequency and reserves, and the engine changes of the closed sessions

Session session_01G7qCuivkC63sLKhvoffYqe. State of 1 January 2027, 04:05 UTC. The one Claude builder that stays (SESSIONS-6); order of the coordinator: #3416, #3385, cap of 256,000 years, #3668, #3560. Then the engine pull requests of `eR6JHCau.md`, first #3392.

## Now

| PR | Where | State |
|---|---|---|
| #3385 failed starts (engine revision 19) | `claude/gensets-fail-to-start` @fbf41969, CI green. Join with batch 97 on `-wip2` @85637d0f0c | GK A2 and UX OK on fbf41969. **Push the join only when the coordinator says that batch 97 is live**, with that master merged in. Then prepush, renewals, premerge |
| #3497 branches inside the site (20), then #3508 capacity credits (no number of its own) | `claude/branch-outages-join-wip` (newest head of the branch), `claude/capacity-credits-join-wip` @7de2ec3736 (holds all three) | Joined by hand, both sides kept; GK A2's three points on #3508 done with tests. Related tests running. Push right after #3385; call each reviewer once for all three, with the lines the joins changed. One batch |
| #3416 real starts | `claude/real-starts` @0f0ad4611eeba8525b2ed0ceca67e421249a8c6d | Pushed, CI green, related tests pass. UX OK; GK A2 (engine and finance), second pass, Security asked. The owner must approve this exact head (`template-journeys.mjs`). Then premerge |
| #3392, #3408 | 0aa5e421, 9c13d1f8 | All OKs, in batches 99 and 100. Push nothing |
| #3692 | 32078cb489 | Test input only, GK A2 renews; batch 97 |
| #3680 | e607636e49 | Test line and master bab0341b, GK A2 renews; then a batch after 99 |
| #3296 | `claude/frequency-without-flow-join-wip` @66d454837f | Joined with #3680 and master, EVENT_RULE -7. Push to the PR only once #3680 is on master; then GK, UX, Security and second pass read the join |
| #3336 | `claude/standing-boards-wip` @23dc4173e2 | Campus study of three staged templates being measured; then push, text `eR6JHCau/pr-3336.md`, reviews |
| Up to 256,000 years per case | `claude/more-simulated-years` @9f361e90df (holds #3385 and #3416) | GK A2 approved the plan. Done: code, texts, tests. Measured: longest known study 16 minutes, staged microgrid 51 minutes. Left: PR text, prepush, open it after the two above |
| #3238 motors | `claude/fault-motors-wip` @82a7d44d | campus tests running on the join, then prepush, push, reviews |

## Tasks

| Task | Branch | Head | PR |
|---|---|---|---|
| E5-21: ageing on both sides | `claude/ageing-both-sides` | 84f10adf46c2413d711c1b831f30165c2733b45f | #3560; next head on `claude/ageing-both-sides-wip` @2345e5870d (asks of Finance and second pass). It waits for #3692 (batch 95), then: join master by hand in `finance_case.py`, join the new #3690, one push, Finance sees the join, all renewals |
| Imported project files are checked before they are used | `claude/imported-files-check` | e7182faba44ba40813276850f034a6a52666552a | #3690 @a4f135e4, complete, see the chain |
| Switchgear bays by one rule (broke batch 91) | `claude/campus-bays` | 2158d0e3bcc7b7af15647fcb9b94e7b27d2cdc34 | #3224, repaired, all five OK, ready for a batch with or after #3383 |
| Motors in the fault level | `claude/fault-motors` | 47a9c2ccbd2ba957b313322912072558b3d0e5af | #3238; its join with #3272, #3383, #3617 is on `claude/fault-motors-wip` |
| Wording and missing tests after issue 49 | `claude/island-check-words` | fb0fd71f25c018ca28a6108f0b9659ee047f6aed | none yet; #3635 is on master, so it can open |
| Issues 54 and 55, plan approved, no code | `claude/island-after-takeover` | 6366fe97b4 | free, #3635 is on master |
| E8-36 + E4-44: ELCC of small assets | `claude/elcc-small-assets` | 9a4504ce3d0fa89e6f15dddf21187325fe7fdda6 | #3304; tests on `-wip` @1e9d0fe51e |
| E9-01 PR 3: static island checks at every hour | `claude/island-static-every-hour` | 24a0fbe78988199d04197d19c3ec056437de3dca | none; #3216 is on master, so it can open |

## Done

Merged: #3095 #3124 #3172 #3219 #3241 #3261 #3267 #3290 #3318 #3329 #3436 #3480 #3493 #3301 #3383 #3635 #3695. Handed to the merge lead: #3600 with #3656, #3272.

## Next steps

1. **#3238:** the joined tree passed the gridspine suite; after the backend campus tests one push; GK GridSpine, Security and second pass read the join.
2. **54 and 55:** plan with both gatekeepers' conditions in `.scratch/integrated-design/plans/54-55.md` on the branch. The coordinator wants the figures before and after for the owner before it lands. Then the first 500 ms after a loss, as an issue of its own.
3. **#3385, #3416 and the cap:** see the table above.
4. The other pull requests of `eR6JHCau.md` in its order (#3408, #3296, #3661, #3336, #3269), then #3448, #3273 (after #3269), #3231, #3276, #3430, #3547, #3401, #3473, #3404, #3170, E8-10, and last #3157.
5. **#3304:** no master merge until the merge lead names the batch and the revision number. Seven conflicts: `copt.py`, `copt_endpoint.py`, `engine_revision.py`, `views_adequacy.py`, `FmeaTab.tsx`, `adequacy.tsx`, `fmea.ts`.
6. **E9-01 PR 3:** use #3216's `planning_hours.hour_ranges`; list every reader of the six result tables in the PR text.

## The chain behind #3224

Complete: all OKs, reported to the merge lead, in this order after #3383: #3224 @2158d0e3, #3256 @ae9cd374, #3606 @d6f92acc, #3604 @3864ede7, #3617 @2006a220, #3272 @b6cb6a35, #3690 @a4f135e4. #3668 only needs #3224 on master. #3560 comes last, after #3692.

## GK GridSpine on issue 49 (by message, 31 December, 03:39 UTC)

1. Loss of the grid while exporting: a genset counts at most with its output, and with droop at most with its droop gain. Test against the check itself, failing on master's rows. Done.
2. Import with an isochronous genset: two tests, just above and just below the room the battery leaves open. Done.
3. Loss of a charging battery: the batteries' power row as on master, plus a settled row with the running gensets. Only the settled row where there is no genset. If the solve time grows measurably, send the numbers first. Done; it does not grow.
4. A campus run without the record of the plan's rule refuses its cuts and its recommended grid-forming settings. Done.
5. Gensets of several units in hours already off the grid: an issue of its own. Done, issue 54 on the branch.
