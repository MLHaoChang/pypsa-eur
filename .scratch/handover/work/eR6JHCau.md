# State note eR6JHCau: builder of task 25 (one plan) and the data centre losses

Successor of KKejDsvN. Order: slice 2, slice 1, the losses (DC-LOSSES-1), #3447, issue 53, then the plan's next slices.

| Work | Where | State |
|---|---|---|
| Slice 2, one predicate for stages | #3637 @e13131d036 | GK OK, Security OK; second pass asked of SP18 |
| Slice 1, lock of the templates' figures | #3661 @1ea5ea4a3e, stacked on #3618 | open; GK A2 asked (tests only) |
| Losses, finance slice | `claude/dc-losses-finance`, on #3327 @ac702d0429 | reviewed, findings fixed locally; mutation run and prepush, then its pull request (GK, second pass, GK finance) |
| Losses, template values | not started | after the finance slice and the lock; the before/after table goes to the coordinator before it lands |
| #3447 | @0782fc2b4e | waits for the merge lead's word on #3560's new head; then join once and renew GK app, second pass app, Security |
| Issue 53 | `claude/loops-judge-every-stage` @f20f38bccb (tests only) | waits until #3317 has taken in master; GK A2's conditions are in `KKejDsvN.md` |

## CLOSING NOTE, 1 January 2027 (SESSIONS-6; newer than everything below)

Engine work goes to session_01G7qCuivkC63sLKhvoffYqe. The pull request texts that are ready are in `eR6JHCau/`.
Master was 951c152ff7 when this was written. All branches are pushed; "clean" means a trial merge with that master.

| Order | PR | Head of the PR | Newest branch | What is missing |
|---|---|---|---|---|
| 1 | #3692 losses, finance | dcc9005e0b | same | Nothing: all five OKs, reported, clean. Push nothing. |
| 2 | #3680 unit trip | 295c0375f0 | same | Nothing: four OKs, premerge done, reported, clean. |
| 3 | #3392 assumed fault level | 0aa5e421ffc244a8a59f1c6cf3ed5d70d6c4a024 | same | The short renewals asked on this head. It holds #3690 @a4f135e41e and #3604 @3864ede78b, so it lands after both. Then premerge and "ready for batch" (batch 99 at the earliest). |
| 4 | #3408 ride-through | cf946d4978 (GK NOT OK) | `claude/island-ride-through-follows-the-site-wip` @9c13d1f847 | The repair is on the -wip branch, joined with #3635 @70105d206b, which is on master now; prepush passes, clean. Ask the merge lead, push it once to the PR's branch, set the text `pr-3408.md`, then GK, second pass, Security, UX. Size table of nine templates: no cost, size or verdict moves. |
| 5 | #3296 frequency without flow | 0098d7d6fd | same | Four OKs, clean. Held an older head of #3635: take in master once (clean merges carry OKs), then premerge. |
| 6 | #3661 lock of the figures | b005ffdd1f | same | GK OK. Push nothing until the merge lead names the master commit (waits for #3301, #3695, #3186, #3690). Then merge it, write the three files anew once (`TEMPLATE_LOCK_WRITE=1`, about 30 min), short renewal of GK. |
| 7 | #3336 standing boards | 2e26931e29 | `claude/standing-boards-wip` @23dc4173e2 | Lands after #3272 @b6cb6a35ff, which is merged in. Whole tests/gridspine passed on d0fc842620, prepush too but for the format fixed in 23dc4173e2. Three templates are not measured: eh_h2_hub_staged, eh_concentrator_staged, eh_microgrid_staged. Push to the PR's branch, text `pr-3336.md`, then GK, second pass, Security, UX, Finance. Ask GK: does a cable or transformer retired before the study free its bay (`campus_standing.py`, `added_bays`)? |
| 8 | #3269 generating plant | fae7f4f722 | same | Five OKs, but it clashes with master in six files (`campus_study.py`, `baseline.py`, `finance_case.py`, `test_eh_staged_hubs.py`, `CampusFileForm.tsx` and its test). Join by hand, then renew. GK wants the join with #3606 in view: cable gap rows carry no `demand_limit_only`. |

**#3740** is on master (batch 94).

Rules between them:
- `EVENT_RULE`: #3680 and #3296 both raise it to -6 and git shows no conflict. Whoever lands second takes -7; GK and UX see the joined head.
- #3560 after #3692: `metered` stays in bill, commodity, CO2 and capacity also with an aged network; one test with a lossy import link and an ageing plant; Finance renews.

Not in a PR:
- **Template values of the data centres** (`claude/dc-losses-template-wip` @ce76459272, text `pr-dc-template-values.md`): open after #3661 is on master, write the locks once more. Only eh_datacenter_staged moves, as the owner approved on 31 December. Finance asks: solve both data centre templates again, with a reason per figure.
- **#3447** @0782fc2b4e waits for #3560's new head; join once, renew GK app, second pass, Security. **#3455**: #3383 is on master, its one merge is not started.
- **Issue 53** (`claude/loops-judge-every-stage` @f20f38bccb, tests only): after #3317 has taken in master.
- **Task 25**: slice 3 once #3661 is on master (seven conditions at the end of its task file); the second half of slice 2 is listed in `claude-one-predicate-for-stages.md`, plus `campus_electrical_service.py:2986`, `adequacy/levers.py:175`, `study_chain/bundle_chain.py:309`.
- Not started: reactive limits step 2, CAP-RESERVE-2, E9-02, six follow-ups of `R74wRvwg.md`.
- UX, small: #3680 could name the trip and hour its reserve time comes from; a site refused for too many searches gets its own reason, "the site has too many connections to follow where its losses arise".

## State 31 December 23:10Z

On "STOP 97": push, note, end the turn. No new package.

- **#3392**: joined with #3690 @a4f135e41e and #3604 @3864ede78b, four files by hand, both sides kept, no pinned figure changed beyond the two sides' own; pictures at 800 px. Local c123808914, tests running, then prepush, ONE push, new text, one line each from GK GridSpine, second pass 18, Security, UX. Batch 99 at the earliest.
- **#3740** @1d7ff970c1: both OKs, premerge done, reported ready to the merge lead.
- **#3680** @295c0375f054231cf5d892f2101ca60e4d62e565: GK A2, GK GridSpine, Security and UX OK; second pass 18 open. Then premerge and "ready for batch". Join rule: #3296 also raises `EVENT_RULE` to -6 without a git conflict; whoever lands second takes -7.
- **#3336** `claude/standing-boards-wip` @d0fc842620: all of tests/gridspine passes, prepush and eight templates against #3272 running (eh_microgrid: no cost, size or verdict differs). Then text, push, five reviews; GK reads the bay of a cable retired before the study.
- Unchanged: #3692 (done), #3408, #3296 (wait for #3635's head), #3661 (push nothing), template values, #3455, #3447.

## State 31 December 21:45Z

On "STOP 97": push, note, end the turn. No new package.

- **#3392** @5e44267e, pushed 21:05Z: stop, one shared search, limit of 400 calculations, six tests the second pass asked for. GK GridSpine and UX OK; Security and second pass 18 open. Then premerge and "ready for batch".
- **#3740** @1d7ff970 (repair of the unsupplied board), opened 21:05Z, `lands-in-batch`; all of tests/gridspine and prepush passed. GK GridSpine OK; second pass 18 open. Then number and sha to the merge lead (first batch after 93).
- **#3680**: GK GridSpine OK and UX OK @c7e6045d; GK A2 NOT OK there (the reserve time read the worst trip only). Repaired in 14e80a9e2e (`claude/unit-trip-every-source-wip`), prepush running; then push, new text (`b3680.md`), GK A2 (reads the fix only), GK GridSpine, UX, second pass 18, Security. Join rule: #3296 also raises `EVENT_RULE` to -6 and git shows no conflict; whoever lands second takes -7.
- **#3336**: joined with #3272 @b6cb6a35ff, `claude/standing-boards-wip` @d0fc842620; whole tests/gridspine nearly through. Then page tests, eight templates against #3272, prepush, push, five reviews.
- **#3692** @dcc9005e: all five OKs, merge lead told. Batch after next; #3560 joins it after that. Push nothing more.
- Unchanged: #3408, #3296 (wait for #3635's head), #3661 (push nothing), template values, #3455.

## State 31 December 19:05Z

- **Repair, coordinator's order 18:56Z**: a board whose cable is built later made the island of the earlier periods fail ("voltage out of band"). `claude/island-unsupplied-board-wip` @1d7ff970, one file and tests, from master c0985aa5; all of tests/gridspine and prepush running. Then its own pull request, `lands-in-batch`, GK GridSpine and second pass.
- **#3392** @43721bc5 (`-wip`): tests pass, prepush in its last step. Then push, new text, reviews. Order: #3392, the repair, #3680.
- **#3680**: joined with master c0985aa5, one repair (each unit's trip is searched in the network of its period): `claude/unit-trip-every-source-wip` @20ff1fa1, tests running.
- **#3408**: prepush passes on `-wip` @9c13d1f8; waits for the merge lead's word on #3635's head. #3635's description has its NPV and IRR pairs.

## State 31 December 18:00Z

On "STOP 97": push, note, end the turn. No new package. Unchanged since 17:15Z: #3692, #3661, #3296, #3336.

- **#3392**: joined with master c0985aa59a (batch 90) by hand in `campus_study.py`, `claude/rating-names-assumed-fault-level-wip` @43721bc5. #3383's years in service made one fix necessary: the assumed level is calculated in each period with the branches that stand in it; three tests. Tests and prepush running. Then push to the pull request's branch (it has 45db82e0), new text, out of draft, `lands-in-batch`, reviews: GK, second pass, UX, Security.
- **#3680**: all six templates with an island measured, no verdict, cost or size moves; table with the coordinator and in the pull request. Joined with master 68114034 without a conflict: `claude/unit-trip-every-source-wip` @6fd2bb37; all of tests/gridspine running there. Then prepush, push, out of draft, `lands-in-batch`, reviews: GK GridSpine, GK A2, second pass, UX.
- **#3408**: island tests pass on `-wip` @9c13d1f8, prepush running. The NPV shift of the staged microgrid (27,584,505 to 27,525,581) is #3635's own, measured with #3635 alone (@9011d06b); the coordinator knows.
- **Template values**: locks written anew and held at `claude/dc-losses-template-wip` @ce764592; only the staged data centre moves, exactly as in the approved table. Waits for #3661.
- **#3455**: #3383 is live, so its one merge can be made; not started.

## State 31 December 17:15Z

On "STOP 97": push, note, end the turn. No new package.

- **#3692** @2f13be35: all five OKs; batch 94, right after #3327 and before #3560 (merge lead, 17:11Z). Push nothing on it. #3560 takes over the join in `finance_case.py`: `metered` stays in bill, commodity, CO2 and capacity also with an aged network; one test with a lossy import link and an ageing plant; Finance renews. Follow-up of UX, not in #3692: a site refused only for more than 200 searches gets its own reason, "the site has too many connections to follow where its losses arise".
- **#3661** @b005ffdd: GK OK, reported. Push nothing: it waits for #3635, #3301, #3695, #3186, #3690, perhaps #3560. The merge lead then names the master commit; write the three lock files anew on it once, short renewal by GK A2.
- **Template values**: `claude/dc-losses-template-wip` @603dea0d holds #3692 and #3661; its lock run is going. The pull request opens after #3661 is live.
- **#3408**: `claude/island-ride-through-follows-the-site-wip` @9c13d1f8 = repair joined with #3635 @70105d20 (clean); island tests running. Push to the pull request's branch when the merge lead names #3635's head, then GK A2, second pass, Security, UX. Size table of all nine templates is with the coordinator: no cost, size or verdict moves.
- **#3296**: joins the same head of #3635 at the same moment.
- **#3392**: `claude/rating-names-assumed-fault-level-wip` @45db82e0: all of tests/gridspine pass; backend files and prepush running; then push to `claude/rating-names-assumed-fault-level`, label `lands-in-batch`, GK, second pass, UX, Security.
- **#3680** @0e4d1983 (draft): no verdict moves on eh_microgrid, eh_microgrid_staged, eh_datacenter, eh_h2_hub; the staged data centre and hydrogen hub are being measured.
- **#3336**: `claude/standing-boards-wip` @ce9a7dca, #3272 joined, not tested.

## State 31 December 16:45Z

- **#3661** @b005ffdd1fa89a9a88999243632ed64e8c44d33f: pushed, joined with master 68114034, all three locks written anew and held; `study.json` table sent to the coordinator. Waits for GK A2's short renewal, then premerge and the merge lead. A later pull request that moves a template's figure writes the locks anew itself.
- **#3692** @2f13be3583dca37629304702ce0f1faba2f87c33: UX, GK A2, Finance OK; Security and second pass asked. Lands after #3560: join in `finance_case.py`, `metered` stays in bill, commodity, CO2 and capacity also with an aged network, one test with a lossy import link and an ageing plant, own reason for a site with too many connections to follow (UX), then Finance again.
- **Template values** `claude/dc-losses-template`: being joined with both heads above, then the locks anew and the before/after per figure.
- **#3392**: guard of the switches named and fixed, joined with master, tests and prepush running, all local.
- **#3408**: repair local (3c881301), prepush passes; pushed when the merge lead names #3635's new head. Two templates of the size table left. **#3296**: same wait.
- **#3680**: data centre and hydrogen hub templates being measured; no flip on the microgrids.
- **#3336**: #3272 joined locally, not tested. **#3447**: waits for #3560.

## State 31 December 14:20Z

- **#3692** (finance slice of DC-LOSSES-1, opened against master, stacked on #3327): GK A2, Finance and UX OK @ecb8339e; Security NOT OK (search time on a large site, infinite efficiency). Both fixed with UX's six wording points in a local commit; finance tests and prepush running, then push and five renewals.
- **#3392**: one red test named and fixed locally (the new column "unsettled" in the value marks test); all of tests/gridspine running, then prepush, push, label, reviews.
- **#3336**: #3272 @19abce53 joined locally without a conflict, not tested yet.
- **#3408**: tests of the repair 90 % through, no failure; template sizes being solved.
- **Template values** `claude/dc-losses-template`: on hold until #3661 has its new head (after #3656 is live).
- Everything else as at 13:00Z.

## State 31 December 13:00Z

- **#3327** @06a4343e: reported ready for batch.
- **#3296** @0098d7d6: all four OKs; reported ready for batch, after batch 171. Run premerge again when 171 is on master.
- **#3680** (draft @0e4d1983): measured, no flip on eh_microgrid (168 of 168 hours pass on both sides) or eh_microgrid_staged (504 of 504). Still to measure: the data centre and hydrogen hub templates. Then PR text, prepush, all of tests/gridspine, out of draft, label, reviews (GK GridSpine, GK A2, second pass, UX).
- **#3408**: GK A2 NOT OK @cf946d49. The repair (the longer outage holds in each case and at each bus) and its tests are a local commit in the builder's container; pushed when its tests are through. The table of template sizes, master against the repaired head, is being solved and goes to the coordinator before it lands.
- **Finance slice** `claude/dc-losses-finance`: findings fixed locally, last test run going, then push and PR. **Template values** `claude/dc-losses-template`: after it.
- **#3661** @1ea5ea4a: GK A2 OK, but it waits for #3656 to be live. Then: write its three files anew on that master, leave out empty cells of the app's own columns, keep a setting that was emptied and differs from its default, send the diff of `study.json` to the coordinator, short renewal by GK A2.
- **#3637** @e13131d0: reported ready for batch.
- **#3392** (`-wip` @a7bdeb8f): tests, then push and reviews. **#3336** after it.

## State 31 December 12:05Z (newer than everything below)

- **#3327** head 06a4343ecc01b8ea584098fba62b437899982ff3: fix of the month rule in two more places. FINANCE OK on it. Asked: GK A2 (GK A's session is inactive), second pass 18, Security. Running: wider finance and billing tests, both qa drivers; the merge lead gets the result. #3560 needs this head joined; its builder's session is inactive, the merge lead knows.
- **Finance slice of DC-LOSSES-1** (`claude/dc-losses-finance`): pre-push running, then push and PR; the template values follow on `claude/dc-losses-template`.
- **#3392** (from uPvJ9Jvz): `-wip` @a7bdeb8f, backend files and all of tests/gridspine running; then pre-push, push, label, four reviews.
- **Then:** #3336; #3296 and #3408 (verdicts for their joins are asked; #3408 owes the owner's table of sizes); #3680 (measure eh_microgrid and eh_microgrid_staged first); #3455 after #3383.
- **#3661, #3637:** waiting for reviews / batch as below.

## For the next one

- Slice 3 needs the lock of slice 1.
- `_import_capacity` (`finance_case.py`) counts an import link the owner builds as if the site had it anyway. That is older than the losses and is left alone; GK finance decides.
- DC-LOSSES-1 is not in `docs/agents/owner-decisions.md` yet; the code cites it.
- Second half of slice 2: the remaining guards are listed in `claude-one-predicate-for-stages.md` on its branch.

## Update 31 Dec, 11:30Z

- **#3637** @e13131d036b303b5eb94c19cf52aaa25d862c765: GK, second pass and Security OK; reported to the merge lead ("own tests skipped, needs the batch's full test").
- **#3661** @1ea5ea4a3e9928ebb3105e67acb2897f99e162dc (lock of solved figures): open, waits for GK A2.
- **DC-LOSSES-1**: the owner said yes to the before/after table (31 Dec, relayed by the coordinator). Finance slice `claude/dc-losses-finance`: code done, last tests running, no PR yet. Template values `claude/dc-losses-template`: built on it, PR after it.
- **Slice 3** (generator): may start once #3637 and #3661 are on master; conditions at the end of task file 25.

Taken over, in this order after the two data centre PRs; no branch of the wave 3b builder is touched before its DONE:

1. #3269 (GK OK @fae7f4f722087e0aecdddff4ac6174064fee041b): conflicts with its base; the join with #3606 goes back to GK b6KvCYQb (cable gap rows carry no `demand_limit_only`). #3296: new head to the same GK, with the files changed by hand named.
2. #3408; #3455 after #3383; fault 5 (which microgrid templates flip goes to the coordinator as a table before it goes live).
3. From `dFrePppF.md`: hourly reactive limits (step 2), then CAP-RESERVE-2, then E9-02; conditions in `dFrePppF/conditions.md`.
4. From `R74wRvwg.md`: six follow-ups, first the fault levels the campus draft does not read. None started.
