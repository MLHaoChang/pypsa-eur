<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Campus switches and campus cost: five open parts

Status: needs-triage
Written 31 December 2026 by session_01G7qCuin8GtGXhoRscd86Hg. File names and code were checked against master 01dbd662b0.

None of the five is started. Parts 1 to 3 come from the engine check (findings E6-09 to E6-13), parts 4 and 5 from the switch plan, `.scratch/integrated-design/switches.md` (conditions S1 to S10) and `switches-handoff.md` beside it.

| # | Part | Waits for | Gatekeeper | Size (estimate) |
|---|---|---|---|---|
| 1 | Cables stated as new (step B2) | #3256, #3272 | GridSpine, UX | 1 PR, about 1,000 lines |
| 2 | Schedule and investment case read one table (step C) | #3256, #3272, #3336; best after part 1 | finance, GridSpine, UX | 1 PR, about 1,000 lines |
| 3 | The user chooses which of two costs counts (step D, second part) | nothing | finance, app, UX | 1 PR, about 800 lines |
| 4 | Switches on the page (slice 7), and equipment added in Guided | UX: words and a sketch. The Guided part needs its own plan | UX, app, GridSpine, Security | 2 to 4 PRs |
| 5 | Studies that refuse a campus with switches (rest of slices 3 to 5) | nothing | GridSpine, Security for the exports | 5 or 6 PRs |

The second pass reads every one of them.

Terms: the *investment* is the campus study's own purchase table (`campus_investment.csv`), least cost or joint optimisation. The *investment case* is the project's finance result. The *schedule* is the equipment schedule tab.

## 1. Cables stated as new (step B2)

**Decided**

- CABLE-NEW-1 (owner, 23 December): only cables stated as new are charged.
- Critic's rule behind it: an unmarked cable reads "not costed: new or existing?". A cable whose cost the network's own line carries is never bought. The cables of the templates state which they are. A length of 0.01 km (the draft's placeholder) is flagged beside the price.
- GK GridSpine (12): the joint optimisation buys new cables in the same PR. If it can't buy one, its result says so and the comparison with the least-cost choice is not shown. The draft never fills in new or existing.

**Missing**

- A control on the page. The campus file already takes `existing: true` and `existing: false`, but `CampusFileForm.tsx` has no wording for it.
- The third state. The engine reads `bool(cs.get("existing"))`, so "not stated" and "stated as new" are the same today. Only an absent key may mean "not stated".
- A purchase for a new cable that is not overloaded. Today a cable becomes a need only above 100 % loading.
- The templates' statement, and new figures for all nine.

**Files:** `gridspine/static/campus_invest.py` (`_cable_need`, `_cable_candidates`, the needs loop), `campus_milp.py`, `campus_not_costed.py` (new in #3272), `gridspine/ingest/campus.py` (`_ASSET_FLAGS`), `gridspine/producers/campus.py` (draft), the templates, `CampusFileForm.tsx`, `campusFileForm.ts`.

**Traps**

- #3272 writes "nothing to buy" for a cable whose loading is enough. For a cable stated as new that is wrong: it is a purchase.
- An overloaded cable without a mark is bought today. The rule read strictly would stop charging it. Decide this before coding, as an owner question: keep charging it with a note, or "not costed" until stated.
- `stands_for` names the network elements a cable was drawn from. "Never one whose cost the line carries" must match component and name, because a Link and a Line may share a name (`_drawn_from` in `finance_case.py`).
- CASE-EXISTING-1 asks per asset whether it is there or bought. The user should not answer the same question twice for one cable.
- Stored studies must read out of date once, with the reason.

## 2. The schedule and the investment case read one table (step C)

**Decided** (finance gatekeeper, 22 December, relayed by the coordinator; no owner decision has this as its subject)

- The schedule takes the price from the investment table for bought items only. All others keep the library price.
- Both use the same money year and scope. Contingency is shown apart. The schedule says so when the investment is out of date.
- "Without n items not costed" stands beside NPV, IRR, LCOE and payback too, never as 0. It counts only items the project needs.
- BAY-1, BAY-GRID-1 and BAY-RATING-1 and -2 already hold for both (#3224).

**Missing**

- `services/equipment_schedule.py` builds its own list from the ratings files and prices it from the library. When the run invested, it should take type, count, bays and price from the investment table and the governing text from the sizing. Without an investment it stays the study's recommendation and says so.
- Compensation gets a price and a bay in both. The harmonic filter is passed on to the investment case or named there as left out.
- The investment case lists the items without a cost by name. #3272 brings the count (`not_costed_count`).

**Files:** `pypsa-gui/backend/services/equipment_schedule.py`, `campus_electrical_service.py`, `services/results/finance_case.py`, `EquipmentScheduleTab.tsx`, `equipmentSchedule.tsx`, the results workbook, and the assistant's reader of the schedule.

**Traps**

- The schedule rates, the investment buys. Their counts can differ for a good reason: the schedule rates with the 20 % margin, the investment keeps an existing unit. One table must not hide that.
- Since #3224 the ratings and the schedule judge every hour. GK GridSpine (12) wants the investment to do so too, now that #3291 has it judge every hour, with a test in which a feeder's highest current falls in an hour the ranking does not choose. Check that this has landed before comparing the two counts.
- With switches the study makes no purchases (part 5). The schedule refuses such a campus as well.
- Both have a joint-optimisation variant. Read the one the project chose, not always the least-cost file.
- UX, open since #3224: a typed bay current reads "Declared" in the schedule and "Your value" beside the input. One word for both.

## 3. The user chooses which of two costs counts (step D, second part)

**Decided** (finance gatekeeper, 22 December, relayed by the coordinator)

- The warning is on master (#3208, finding E6-13). It names the study's asset and the network element. Both are still counted.
- The default keeps the cost the user typed, with the library price beside it.
- The user must choose when the ratings differ or when the cost is a template's assumption. Until then both count, both are named, and the amount possibly counted twice stands beside NPV and IRR.
- The choice is stored in the key of the case, so older cases read out of date.

**Missing:** the choice itself (field in the case's settings, route, dialog or button "same equipment"), the amount beside NPV and IRR, and the way back.

**Files:** `pypsa-gui/backend/services/results/finance_case.py` (`_drawn_twice`, `_drawn_from`, `_without_owner_flags`), `services/finance/case.py` (`ExtraOwnerAsset.stands_for`), `routers/results.py`, `campus_electrical_service.py` (where `stands_for` is written), `financeModel.ts` (`SAME_EQUIPMENT`).

**Traps**

- One study asset can stand for several network elements, and several units can come from one element. The choice is per element, not per row.
- The digest of the campus part of a case is put together by hand (`_ic_campus_digest` and `_ic_lineage_meta` in `routers/results.py`). The choice must go into a digest, else it changes the case without making the stored one out of date.
- `_without_owner_flags` leaves out an element that a study asset stands for. When the user keeps the network's cost, that warning must come back if nobody owns the element.
- An amount typed as 0 is no cost: no question then. All templates have 0 on these Links, so no template shows the case.
- Both costs may differ in money year. Show both in the case's year.

## 4. Switches on the page (slice 7), and equipment added in Guided

**Decided**

- SWITCHING-1 to -3 (owner): switching to spare parts counts; switches can fail; remote by default, manual with entered minutes; load without a UPS sees the switching time as an outage.
- The direction agreed with UX is in `switches.md`, "Slice 7, agreed with UX as direction". In short: a group in the campus file form with the same save, boards as lists with voltage, ratings and failure data in a fold with the number of assumed values, interlocks editable, Guided with one line and "Edit in Expert".
- New, relayed by the coordinator on 31 December (no decision name yet): busbars, transformers, switches and couplers can be added in Guided too, and a missing voltage level is proposed automatically. **This replaces "Guided shows one line with Edit in Expert".** It should get a name in `docs/agents/owner-decisions.md` first.
- BOARD-SPLIT-1 (owner): a board in two sections with a coupler and second feeders goes into the sizing, for any site. It is issue 37 of the integrated design, on its own branches (`claude/board-split-hours`, plan in `issue-37-plan.md`). It works in the reliability engine and does not write campus switches today.

**Missing**

- Every field on the page. Since #3188 a campus file with switches saves and runs, but switches can only be typed into the file.
- Words and a sketch from UX.
- For Guided: whether an added busbar or transformer goes into the campus file only, or also into the project's network. That is a question for the owner or the planning lead before any code: the network decides dispatch and cost, the campus file the grid study.
- The read-only diagram (slice 8) is not in this part. There should be one diagram, shared with the integrated design pages (`pages/design.md`).

**Files:** new `CampusSwitchesGroup.tsx`; `CampusFileForm.tsx`, `campusFileForm.ts`, `CampusElectricalPanel.tsx`; the rules in `gridspine/schema/switches.py` (`check_switching`, `allowed_positions`, limits) and `gridspine/ingest/campus.py`; `_refuse_dropping_switches` in `campus_electrical_service.py`; `gridspine/producers/campus.py` (draft) and `campus_merge.py`.

**Traps**

- "Draft again" replaces the whole campus file and is refused while it has switches. Equipment added by hand in Guided needs the same protection, or a redraft drops it.
- After a solve `campus_merge.py` updates the file. An added transformer that stands for no network element must survive that, and one named by a switch or an interlock must not be removed.
- Limits: 64 switches, 32 interlocks, 32 members, 1,024 positions. The form must refuse at the field, in the engine's words, and must not count positions on every keystroke.
- A coupler joins boards of the same voltage only. A proposed voltage level has to match the transformer's winding and the library: at 220 kV the library had no switchgear when last checked.
- Changing remote to manual must not leave a hidden value behind.
- A proposed voltage is an assumption: mark it as assumed until the user confirms it.
- Switches together with island data are refused at the save (`refuse_beside_island`). The form has to say this before the user has typed everything.
- As soon as switches are easy to enter, more users meet the closed studies of part 5. Until it is done, say which studies stop before the first switch is added.

## 5. Studies that refuse a campus with switches

**Decided**

- GK GridSpine gave the GO for all slices with S1 to S10. Slices 1, 2 and the main part of 3 are on master (#3094, #3100, #3112, #3114, #3118, #3123, #3125, #3188).
- How each study reads an open and a closed switch is in the reader table of `switches.md`.
- Security: in every export both contacts of a transfer switch stay apart, and `allowed_positions` is never called per hour.
- S10: without switches every template gives the same results as before, with the table in the PR.

**Missing**, in the order I would build them:

| PR | Opens | Main files |
|---|---|---|
| 5a | purchases, least cost and joint; equipment schedule | `campus_invest.py`, `campus_milp.py`, `equipment_schedule.py` |
| 5b | harmonics, filter, sub-synchronous screens | `harmonic_scan.py`, `ssti_uif.py` |
| 5c | voltage stability, voltage control, dips and restart, grid strength, other load power factors | `voltage_control.py` and the drivers in `campus_study.py` |
| 5d | island: load flow, fault level, sequence networks, hours; then lift `refuse_beside_island` | `island_flow.py`, `island_sc.py`, `island_sc_seq.py`, `island_hours.py`, `separation.py`, `frequency.py` |
| 5e | PSS/E, PowerFactory and EMT files | `gridspine/handoff/*` |
| 5f | planning criteria | `planning_criteria.py` and its driver |

**How a study is opened:** its name goes into `SWITCH_READERS` (`gridspine/schema/switches.py`), its `refuse_built` goes, its entry leaves `CLOSED_PARTS` or `CLOSED_BESIDE` in `campus_electrical_service.py`, and the tables in `tests/gridspine/test_switches_campus.py`, `test_switches_refusals.py` and `test_switches_study.py` say how it reads switches.

**Traps**

- "No supply" is not "did not converge". Every reader that names an hour without a solution reads `no_supply` first. `campus_invest.py` (`_failures`) and `campus_milp.py` (message of an hour without a solution) do not yet.
- An hour with a dead board counts in every total and never drops out as skipped.
- pandapower gives no current for a closed coupler and voltage NaN for a dead bus. A NaN must never read as a pass or as 0.
- `cable_loading` in the purchases table copies its status. A cable without supply in any hour must not get a purchase or a pass. Related and open: issue 35 of the integrated design, the row reads "pass" on a site without a cable.
- Transformer groups follow the joined buses. A purchase that changes a transformer changes the fault level in every position, so 5a has to check positions again within the measured time limit.
- A new results part that refuses switches must be listed in `CLOSED_PARTS`, else an old result stays on the page. This happened with the load power factors in #3188.
- Planning contingencies run on lightsim2grid, which refuses couplers. 5f may have to stay closed with its own sentence.

**Small texts to correct on the way**

- Campus voltage row with a missing supply and two links: it must not start with "The split of the flow over two links may be the only cause" (GK GridSpine, on #3188).
- "could not run: Not calculated:" says it twice in `LoadPfChecks.tsx` (UX).
- `withhold_leading` should name the leading demand also on rows that are already unknown.
- A picture of the equipment schedule's two flags is due when that study supports switches (UX).

## What else is on this branch

Three merge commits of 24 December that were never pushed: #3224's branch into #3256's, and that into #3272's. They hold hand-made joins on batch 92 and lack #3224's last commits. The session that has the three PRs (session_01G7qCuo5UfndinHuPvJ9Jvz) made its own joins, so they serve as a reference only. **Do not merge this branch:** take this file from it.
