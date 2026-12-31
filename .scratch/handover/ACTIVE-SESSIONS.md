# Active sessions

State: 2026-12-31 08:27Z. Written from the sessions' own notes in [`work/`](work/) and their records. **All sessions keep working; nobody has been stopped or handed over.** Session ids start with `session_01G7qC`; "waiting for a machine" means the platform refused to start it (about 32 run at once). Heads in the notes are newer than those in this table.

| | Count |
|---|---|
| Sessions with unfinished work or a role | 61 |
| running | 33 |
| waiting for a machine | 26 |
| resting on purpose | 2 |
| with a state note in Git | 28 |
| **assignments with something not in Git, or not confirmed** | **22** |
| of these, content unknown or at risk | 18 |
| helpers inside the coordinator's own session | 4 |

"Marked as holding unpushed work" comes from the session record and can also mean a leftover worktree: every branch head those sessions are known to have made is on GitHub. Their own notes will settle it.

Before you take over an assignment: read its note, check the PR's newest head, and make sure `STATE.md` says that you drive. Until then every row is reserved for its session.


## Leads

| Session | Role | Task | Completed | Not in Git | State | Codex at the cutover | Conflicts | Note |
|---|---|---|---|---|---|---|---|---|
| ujeeqpxzhbrTjaevGt | Merge lead | Builds batches, engine revision numbers, landing order | Batches up to 85 landed; #3624 open | Trial output only | running | Take over the role (REVIEW-AND-MERGE.md) | Only one merger at a time | [note](work/rTjaevGt.md) |
| ukW1hawXxkvn3ud7Yq | Planning lead | Order of the plan, issue files, word on task 25 slice 3 | Plan of 92 tasks, plans on claude/merge-batches-list | Not known; it has had no machine since 07:00Z | waiting for a machine | Take over the role | Tasks 93 to 104+ are planned by a helper of the coordinator | none yet |
| ukjWa3i1XamkhvujRi | Page lead | 42 work orders for the new pages | claude/page-lead-orders @b3194ef05 | Nothing | resting, waits for the design | Take over once the design is approved | Pages start only after the owner's yes | none yet |

## Builders and testers

| Session | Role | Task | Completed | Not in Git | State | Codex at the cutover | Conflicts | Note |
|---|---|---|---|---|---|---|---|---|
| uk8xvhhwBkrQwSDUeG | Builder | Studies that read a campus with switches: #3617; then 5b-1b, 5b-2, part 3, 5c to 5f, 5a | See note | Nothing | running | Continue #3617, then the parts in order | 5a waits for #3336 #3224 #3383 #3606 #3239 | [note](work/rQwSDUeG.md) |
| uo9ocqTVCTQhez9caU | Tester | Paid tests of the assistant, round one | Round one done: claude/assistant-live-tests @af455421e, eight issues to triage | Transcripts of round one and the spend file, only on its machine; findings are in Git | running | Leave with Claude until the round ends | Needs a credential; spending is the owner's decision | [note](work/Qhez9caU.md) |
| unAkt2LNqFUiSoSBt6 | Builder | Task 92, sites in the United States: #3620, then 1b, 2a, 2b, 3 | See note | Mutant results, running | running | Continue | 2a, 2b wait for task 77; 3 waits for 45 | [note](work/UiSoSBt6.md) |
| uibU4YyiN1DEjDwVqP | Builder | Task 87: #3622 and #3626 | Both PRs open | Nothing | running | Continue: reviews to landing | #3622 lands first | [note](work/DEjDwVqP.md) |
| un31ocX4yUg7cgycg6 | Builder | Task 85 full year as default, with task 94 (three ways to plan years) | Measuring runs | Not known until its note is in | running | Continue the measurements | Needs about 11 of 15 GB memory; tasks 93, 95 depend on it | none yet |
| ujnAmiR3f763A2hNvd | Builder | Task 80 mining: stores before the delivery; then full year | Year runs | Not known until its note is in | running | Continue | Task 30 waits for it | none yet |
| ujLkZpVCUUQD9oz9dA | Builder | Tasks 89 and 84 | Task 89 PR 1 on claude/one-default-per-parameter @0b0368a2, PR not opened | Nothing | running | Continue | 84 waits for #3295 or #3231 | [note](work/QD9oz9dA.md) |
| ujKpGGBbNnJjYn3nW2 | Builder | Task 83 planned stops of process units | PR 1 on claude/process-planned-stops @21875ba9, PR not opened | Nothing | running | Continue: PR 1, 1b, 2 | Owns product_system.py, product_reliability.py, ram_inputs.py | [note](work/JjYn3nW2.md) |
| ukVCqVt5TwjyA22Skv | Builder | Tasks 93 and 101 (PR 1) | Nothing, never started | Nothing | waiting for a machine | Take over from the start | Reserved: don't start it twice | none yet |
| ummeaVkKLjxZdT9vfc | Builder | Tasks 76, 77 library: #3604 #3605 #3627, then region, new values, price paths | See note | Nothing | running | Continue | Before/after table goes to the owner before anything is live; private figures only in the private repository | [note](work/xZdT9vfc.md) |
| unZf3A2sevoXUbTB8R | Builder | Task 26 load flow for every stage: #3601 #3615 #3632 | See note | Nothing | running | Continue | #3601 waits for #3615; task 98 waits for it | [note](work/evoXUbTB.md) |
| unoWixL2c8KKejDsvN | Builder | #3447 #3315 #3327; task 25 first half; issue 53 | See note | Nothing (two small items are held by the coordinator) | running | Continue | #3447 waits for #3560, issue 53 for #3317 | [note](work/KKejDsvN.md) |
| uj9invhnxEKrcsCAq3 | Builder | #3269 #3408 #3296 #3455 #3439 #3243 #3448; fault 5 of task 02 | See note | Template numbers in its container (15 to 95 minutes each to repeat) | running | Continue | EVENT_RULE number shared with #3296 and #3439 | [note](work/KrcsCAq3.md) |
| uo5UfndinHuPvJ9Jvz | Builder | Stack #3224 #3256 #3272 #3336, then #3238 #3392 | See note | A local merge of #3224 into #3256 (c40c06d6), being pushed | running | Continue, in this order | One stack: never in parallel | [note](work/uPvJ9Jvz.md) |
| ukYsqu9y1jzD1vRTvW | Builder | Reliability counts: #3304 rebuild, #3301, #3324, #3170, #3273, #3279 | See note once in | Not known until its note is in | running | Continue | services/adequacy landing order | none yet |
| umW1EjKMH9VUN6b8zK | Builder | #3186 #3416 and wave 1; red nightly journeys | See note once in | Not known until its note is in | running | Continue | Journeys wait for #3186 and #3416 | none yet |
| umjQPuYBmqU5XYFJC2 | Builder | #3401 #3547 #3430 | #3430: UX renewed | Nothing | waiting for a machine | Continue: #3430 needs renewals; #3547, #3401 wait for #3560 | Built on #3560 | none yet |
| umALoLRn49Kis2Nu95 | Builder | #3385 #3404 (new model on -wip branches), #3170, E8-10, E4-59, E4-53 | See note | Nothing | running | Continue on the -wip branches | The heads on #3385 and #3404 must never land | [note](work/Kis2Nu95.md) |
| uivkC63sLKhvoffYqe | Builder | Issue 49 off-grid frequency; #3304 with claude/elcc-small-assets-wip | See note | Throwaway scripts only | running | Continue | Issue 47 PR 1 waits for issue 49 | [note](work/hvoffYqe.md) |
| unhfVJssgNSWeBDojd | Builder | #3383; then small fixes | #3383 @74738c12, second pass open | One finished change, PR coming | running | Continue #3383 only; the other change stays with Claude until its PR is open | #3224 and #3606 build on #3383 | [note](work/SWeBDojd.md) |
| umeDMXRJNgTZxjhsx4 | Builder | #3609 #3611 (batch), #3614 #3618 #3619 | See note | Nothing | running | Continue | #3614 needs the owner's yes; #3611 one manual Mac run after landing | [note](work/TZxjhsx4.md) |
| uj7yNRsgpdjcyBPvaQ | Builder | #3628 finance follow-ups | See note | Helper scripts only | running | Continue: reviews | - | [note](work/jcyBPvaQ.md) |
| undVyF5BHkRbYATLge | Builder | Map and 3D: #3600; task 06 on claude/unit-space @bebce17e | See note | Nothing | running | Continue | Task 17 waits for the design; fix for more than 120 units not started | [note](work/RbYATLge.md) |
| ukVNm96BpDdZnKQeaV | Builder | Tasks 04, 07, 09, 11: #3607 (batch), #3613 | Fixes on #3613 pushed | Nothing | waiting for a machine | Continue: #3613 verdicts, then 07, 09 | Tasks 05, 08, 10, 12 are with another session | none yet |
| ujQaFLPXuZFysThY9J | Builder | Tasks 05, 08, 10, 12: #3608 | #3608 waits for reviewers | Nothing | waiting for a machine | Continue | #3608 is built on #3607 | none yet |
| uk8EXhVb4GgJeq1hCR | Builder | Task 02: #3606 and four more fixes | #3606 @d72399c1 | Nothing | waiting for a machine | Continue; fault 5 belongs to uj9invhn | #3606 builds on #3383 | none yet |
| umVcRs33J6ryNkGXpM | Builder | #3602 hourly data on longer steps | @6034c8c8 | Nothing | waiting for a machine | Continue: one fix (the finance package loads the solver) | Task 08 waits for it | none yet |
| uk7XrAsF9dWrneW1KV | Builder | #3603 (batch), #3598 (batch); then repeated load flows | Settled | Nothing; the plan for repeated load flows went to GK GridSpine by message | waiting for a machine | Repeated load flows: may be taken over | #3603 is a gate file | none yet |
| ukTqykNPMGyVvCAn7S | Builder | #3560 ageing of solar and wind | @072d2cda, five OKs, out of the batch | Nothing | waiting for a machine | Good first take-over: reuse ageing solves in the sensitivity steps | #3401 #3547 #3447 #3327 wait for its new head | none yet |
| uj5Bw3gjpEgwZsVM9V | Builder | #3594 (issue 50) | @0bcbc9bc | Nothing | waiting for a machine | Good first take-over: merge master, tests, reviews | Task 82 waits for it | none yet |
| umu8HVeYLgwxhyGRNU | Builder | #3314 #3328 #3331 | Named branch heads are on GitHub | Marked as holding unpushed work; not known what | waiting for a machine | Continue after #3295 | Landing order of services/adequacy | none yet |
| ujCivZVhezLxTxntsGc | Builder | #3295 failure data; transformer follow-up | See note once in | Not known until its note is in | running | Continue | First in the services/adequacy order | none yet |
| umqqr8hJTzdcBeeKtV | Builder | #3612 (batch); then a settings PR | #3612 settled | Yes: work on the settings PR, not pushed | waiting for a machine | Leave with Claude until pushed | Settings PR after #3612 | none yet |
| um1zGFAQA3HZmjbogh | Builder | #3276 one connection drawn as two; issue 43 | @428cd7cf on GitHub | Marked as holding unpushed work; not known what | running | Continue #3276 after #3497 | Needs an engine revision number | none yet |
| unu65TwcJf3FSH2pXE | Builder | #3231 what finance reads; tests for window_state.py | @2cea86f8 on GitHub | Marked as holding unpushed work; not known what | waiting for a machine | Continue #3231 | Task 100 waits for it | none yet |
| ujKhJyNruVNoRFeUQT | Builder | Load models per kind; #3273 | #3445 #3449 #3489 #3591 live; #3269 handed over | Marked as holding unpushed work; not known what | waiting for a machine | #3273 after #3269 | - | none yet |
| ukpB6eZD4YcgFCnWjQ | Builder | Reliability engine; #3430 handed over; E4-23 step 1 plan | Named branch head on GitHub | Marked as holding unpushed work; not known what | waiting for a machine | E4-23 is part of task 29 | - | none yet |
| uk3U2uW1Dzu6ubSdNa | Builder | #3473 handed over; mill start | #3466 live | Marked as holding unpushed work; not known what | waiting for a machine | Nothing left | - | none yet |
| ujS1pzRwQcdFrePppF | Builder | Gas and pipelines | #3583 live | Marked as holding unpushed work; not known what | waiting for a machine | Nothing left | - | none yet |
| umJauB8SHUCiqkYBko | Builder | End value; #3416 handed over | Live | Marked as holding unpushed work; not known what | waiting for a machine | Nothing left | - | none yet |
| uj9ozngtj74JpwBhQU | Builder | #3468 live; rest of GridSpine 02 | #3468 live with batch 85 | Marked as holding unpushed work; not known what | waiting for a machine | GridSpine 02 may be taken over | - | none yet |
| uk7z95TmMCjNFNnQgm | Builder | #3157; issue 47 PR 1 | @e33da1f0 on GitHub | Marked as holding unpushed work; not known what | waiting for a machine | Continue | Issue 47 PR 1 after issue 49 | none yet |
| um9vVyksz32ue6J6NF | Builder | #3186 #3448 handed over | Live or handed over | Nothing | resting | Nothing left | - | [note](work/2ue6J6NF.md) |
| unx2hNyejGpc4bR1LY | Builder | Integrated design pages; switchgear figures page | #3564 live | Nothing in Git; the figures page is an online page, unfinished | waiting for a machine | The figures page may be taken over | - | none yet |

## Reviewers

| Session | Role | Task | Completed | Not in Git | State | Codex at the cutover | Conflicts | Note |
|---|---|---|---|---|---|---|---|---|
| ukHXsgV2UEkGxhWdJd | Reviewer | GK A2, engine | See note | Nothing | running | Role is replaced | - | [note](work/kGxhWdJd.md) |
| unXEBnmJim1LoLxGZJ | Reviewer | GK A | - | Note pending | waiting for a machine | Role is replaced | - | none yet |
| unm29uoEp4RhZzznQm | Reviewer | GK A3, engine | - | Nothing | running | Role is replaced | - | [note](work/RhZzznQm.md) |
| unYJvhGRMABTaQyFGh | Reviewer | GK app | - | Nothing | running | Role is replaced | - | [note](work/BTaQyFGh.md) |
| unpPJbfzHXKStW8CGd | Reviewer | GK app 2 | - | Note pending | waiting for a machine | Role is replaced | - | none yet |
| ujzn3gxLA6b6KvCYQb | Reviewer | GK GridSpine | See note | Nothing | running | Role is replaced | - | [note](work/b6KvCYQb.md) |
| ukRYaBRnYDkBFeoGDB | Reviewer | GK finance | - | Note pending | waiting for a machine | Role is replaced | #3620 #3628 #3605 #3627 wait for it | none yet |
| uiPdRtbxXd9HdkofsM | Reviewer | GK merge rules (gate files) | See note | Nothing | running | Role is replaced | - | [note](work/9HdkofsM.md) |
| ujY1EzBBQPj3X8o9ft | Reviewer | Second pass 17, app | See note | Nothing | running | Role is replaced | - | [note](work/j3X8o9ft.md) |
| uo2Nt1LAKgWndJ6jns | Reviewer | Second pass 18, engine and grid | See note | Nothing | running | Role is replaced | - | [note](work/WndJ6jns.md) |
| uizSwCypztvkY7Pa1W | Reviewer | Second pass 19, merge rules | - | Note pending | waiting for a machine | Role is replaced | - | none yet |
| ukVYvwPT5cwPsYX8X8 | Reviewer | Second pass 20, engine and grid | See note | Nothing | running | Role is replaced | - | [note](work/wPsYX8X8.md) |
| ujqkKtcD8jjoJiBoJm | Reviewer | UX | - | Note pending | waiting for a machine | Role is replaced | Many PRs wait for it | none yet |
| ujAQDSLirD9kF13t6G | Reviewer | Security | See note | Nothing | running | Role is replaced | - | [note](work/9kF13t6G.md) |

## Helpers inside the coordinator's session

They have no branch of their own and end with that session.

| Helper | Task | Where its work is |
|---|---|---|
| Drawing | Redraws the new design (round 4) | Private repository, `design/`: copy of 07:55Z, NOT APPROVED. The newest state is only in the coordinator's scratchpad until the round ends |
| Planning | Scenarios (tasks 37, 43, 104 onwards) | Pushes to this branch when done |
| Handover writers | This folder | This branch |
| Three readers of the design | Read again after the round | Reports in the private repository, `design/reviews/` |

## When the owner confirms the cutover

1. The coordinator tells every session: finish the step, push, update the note, stop. No new pushes after that.
2. The merge lead finishes or closes the open batch and writes the last landing order.
3. `STATE.md` gets the new driver line; from then on only the new driver merges and gives out tasks.
4. The new driver takes one assignment at a time from the tables above and writes its name into the note.
5. Unpushed work that still isn't in Git then is listed in the private repository, `unpublished-work.md`.
