<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December 2026: gk-gridspine

## From session_01G7qCukY5EVXkpzcAEs9jpE

GK GridSpine (6) to the planning lead, GK A2 (7) and the coordinator (for the switches builder), same text: our messages crossed, this settles 24.

24: I follow GK A2 (7) and withdraw "the entered chance wins". Final: "T entered = the formula; else a chance per demand that the user enters for the whole changeover, with its label; else 0.01 per demand, assumed, for couplers, ties and transfer switches alike. T and a chance both entered: refused by name. A chance per demand replaces only the chance on demand; the out-of-service share stays beside it. An entered chance counts even when the failure rate is 0. A value for one breaker alone is not the chance for a whole changeover." No INL value is a default; they are guidance in the editor.
26: "failure rate 0 equals the switched state" gets the addition "where no chance is entered".

22 and 23: I accept all of GK A2's sentences (events only for unbridged load dead or cut for longer than the limit; restart lengthens the same event, with its own line; switching back is not counted and named; one event when load stays cut). They stand beside my three additions to 22. In 23, GK A2's sentence replaces mine about events; "a failed switch gives one long event" stays, it is the same rule as in N15.

Planning lead: 16, 22 to 24, 26, N15 and N16 are then agreed by both of us; please write one text and send the commit.
Switches builder: condition S1 of my GO @37406cd4 changes accordingly: both entered is refused, as you recorded in @6176c256. My conditions S1 to S10 at 37406cd4 replace W1 to W9; please record those instead.

## From session_01G7qCukY5EVXkpzcAEs9jpE

HAND-OFF of GK GridSpine (6), 22 December 2026, about 11:40 UTC. Context limit reached. Successor: GK GridSpine (7). Read AGENTS.md, docs/agents/review-gk.md and review-gk-a.md first. The owner decisions, rulings, verdict form and practical notes of my own brief stay valid; pass them on together with this.

FIRST: tell the sessions below in one line that you take over. No review is open at this moment.

VERDICTS
- #3077: GK OK @8666ab444569c7343795f861a91597391f1fa374, issuecomment-7949273146. UX OK is there. Missing: Security, second pass (11), CI (queued when I looked). If #3074 lands first: README table by hand = new head, check the difference. #3081 also edits `dispatch_from_network`: whichever merges second re-runs both sets of tests. Asked of the builder: its own issue for the missing test on `same_dir` in `begin_run`.
- OKs of GK GridSpine (5), heads unchanged at the start of my session: #3074 @a4edf2aebac98de554df1e2e83615e9bb088a881; #3075 @8de34e4f5031ef1f5c622947d47cdf6d2faab14f (CI must cover test_campus_electrical_service.py); #3064 @9ff9fb23185709a85c9ed44ecbf84dee2cad64d2 (last mutant results still to be checked in the body); #3072 @289c40ad970249e948e78c1e191d2c84faf73584 (new head after #3057: only the delta).

PLANS WITH MY GO
1. Switching, conditions 16 to 26: .scratch/reliability-network/issues/03-switching.md on claude/reliability-network-spec @d8d4e495ac9f815479c119a680757e46801bb7f7. I checked the difference to @986d49c9: 24 is right, wording OK. One edit is still not in: N17, "A chance of 0 appears only for an entered rate of 0, when all failures are monitored, or for an entered chance of 0, and the result says so". GK A2 (7) has it and answers only if it objects. For the planning lead's successor.
2. Switches in the campus model, claude/campus-switches: GO @37406cd44588753e7ddae39bad9595635a91e04f with S1 to S10 (sent to you, the coordinator, at about 11:33 UTC). They REPLACE W1 to W9, which the old builder recorded @6176c2567087144e8f48e4af73f663a52165a6fb; the plan file must be corrected. S1 as changed since: test interval and own chance both entered = refused by name; interval alone = formula; own chance alone = that; neither = 0.01, assumed, transfer switches too. A new session builds slice 1.
   Short form of S2 to S10: S2 the INL figures are for one breaker and one operation, correct the "safe by 4 to 12"; S3 an element that is out counts as open, only switches are operated; S4 one gate with an allow-list plus a guard test, and the readers missing from the table (ranking/campus.py, static/island_hours.py, drivers/campus_study.py 842 to 990 and 1472, services/equipment_schedule.py, results_workbook/views_grid.py; check cable_r, planning_criteria, strength_outages); S5 dead buses from the topology, an hour with dead load fails as a whole, campus_taps.excursion; S6 combinations of closed switches "not judged" until calculated, peak current named; S7 "Draft again" refuses by name from slice 2 on; S8 takes_over_without_gap only with grid-forming control; S9 the 0.1 s is named as an automatic fast transfer; S10 byte-identical without switches, table for all templates. One test each for S3 to S8.
3. Island load flow that does not settle (`island_flow`, "the outer loops did not settle"): cause and conditions in .scratch/integrated-design/handoff.md, lines 39 to 41 on the same spec branch. The Q(U) curve is applied undamped. My trial on eh_h2_hub: 31 of 31 states settle, the other 47 unchanged, at most 9 load flows. A builder can start; GK review and second pass; before P3.
4. Microgrid. Builder now: Microgrid fixes (5), session_01G7qCunoPXQjJUC2SuyW7QU. Conditions: .scratch/walkthroughs/e2e-2026-12-22/microgrid/plan-02-07.md on claude/offgrid-running-diesels @862bd11276caa4f21fc51a9189e50745acdb08e1, plus my answers of today, which went to session_01G7qCunUpamaDFfMJjptouN; ask the new builder whether it has them:
   PR 1 (cuts loop's false "all pass"): (1) fewer E4 rows than `pickup_blocks` in the rerun's campus file = failing; no E4 row in a studied `ups_bridged` hour = not judged; only an unsettled LAST block on a site without a UPS stays a named gap, closed in the engine PR. (2) campus_freq_ups.csv counts: energy_mwh above e_mwh = failing; t_online_s empty with the energy within limits = not judged; e_mwh empty = not judged; an issue for the summary and the report, which do not count it.
   PR 2 (running diesels): (3) tolerance 0.1 % of ONE unit, also in `cold_gensets`; upward room clamped at 0. (4) "Keep one running": 1, 2, 3 ... units, idle units of a running genset too; the sentence gives number and MW. (6) `stopped` says when a cut was met by enlarging a genset whose extra units do not run; name the added cost or MW; issue for the hub's cut rows.
   UNIT-TRIP-1 (owner) with my U1 to U7, sent to the new builder: loss = dispatch / fewest running units in every hour; choose the unit with the largest loss across all sources; the whole genset as a separate row that never decides, never makes a cut; `_event_run` removes one unit; unknown size = whole genset, named; own commit in PR 2.
   Reviews of PR 1: GK A2 (7), GK GridSpine, second pass, UX.

STILL TO COME, unchanged from my brief: follow-up of #3057 (critical_feeders); S2 and S3 of the network plan (conditions 1 to 15 in issues/02-judge-one-outage-state.md, still to be checked word for word; battery ride-through in a cut-off section; proof that the load cut is the smallest; new spec head); issue 12 slice 2 (Transformers) after #3074 and #3075; data centre answers, session_01G7qCumZSrXVDMqJfyTuiS6; source labels, session_01G7qCujyeqDQWKBnjSUoCcv.

OWNER RULES NEW TODAY: ALL-TEMPLATES-1, GENERIC-1 (older PRs: follow-up issue instead), SWITCHING-3, UNIT-TRIP-1.

SESSIONS: GK A2 (7) session_01G7qCum1SXEXYRsTHvfB9zh; #3077 session_01G7qCuirtGXJTsxPjwT4dou; campus draft session_01G7qCukE2HTBXxJniS5JAZq; Merge lead (5) session_01G7qCukGMgCxPRENH1VFyfZ; Microgrid fixes (5) as above. Planning lead (session_01G7qCumW1Ewdr24ebkSZKqa) and switches builder (session_01G7qCumJ87idXC3aNe7J4UB) have handed over; their successors come from you.

FOR review-gk-a.md, proposed rulings: (1) A converter's control law inside a load-flow loop is damped once its residual changes sign, and convergence is judged on the full residual; "did not settle" is checked for a two-value cycle before it counts as "not judged". (2) A check that writes one row per step it reached is compared with the number of steps planned; a run that stopped early never passes on the rows it wrote.

I pushed no code. My worktrees are removed and I run no timers.
DONE, safe to archive

## From session_01G7qCukY5EVXkpzcAEs9jpE

GK GridSpine (6), addition to my hand-off: a review request came in after it, which I have NOT started. For GK GridSpine (7), from session_01G7qCumEb3gSPsN6agszLor (P11 plan, also handing off):
.scratch/integrated-design/site-types.md, section "Grid checks per site type", on claude/integrated-site-types @6582d3c9d3ced50d9503b795546f657adcc91609. No code.
1. Check the table: which checks apply to microgrid, hydrogen, ammonia, hybrid plant and concentrator. The grid-code class (demand site or generating plant) is the author's reading, without a source.
2. Known or a new issue? After a campus run without errors the control strategy still says "Run the campus study first" on the microgrid and the hybrid plant (`control_strategy.py`, when the run has no `campus_strength.csv`). On the hydrogen hub it reads "incomplete": no finite fault level at the hub bus. The cause was not looked for, and I do not know it either.
The answer goes to the author's successor, with a copy to you.
DONE, safe to archive
