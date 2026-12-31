# One plan for the new design and the calculation (ONE-PLAN-1)

Status: **approved on 31 December 2026 by five independent readers** (flow from inputs to results; completeness; user's path; design; assistant) after three rounds, see `review.md`. A sixth had checked the order before. The planning lead and the merge lead confirmed it on 31 December; some packages start before the reset (START-EARLY-1).

Owner, 31 December 2026: build the integrated tool with all approved design and engine changes, merged into one coherent plan, so that nothing is done twice or changed and then reverted.

**This file sets the order.** The tasks are in `issues/`, who does them in `who.md`, where each open change goes in `open-changes.md`. What each part must do stays in its own spec; where an order there differs, this file holds:

| Spec | Holds |
|---|---|
| `../one-template-2026-12-30/spec.md`, `design-rules.md`, `functions.tsv` | templates, years, growth, energy types, existing equipment, pages, every function of today's app and 15 new ones, each with its package (last two columns) |
| `../map-3d-2026-12-30/spec.md` | four views, models, space of each unit |
| `integrated-design/spec.md`, `order.md`, issues 01 to 51 (branch claude/reliability-network-spec) | goal, reliability, outages with load flow, search, grid checks, one result |

## Rules that prevent double work

1. **One package owns an area at a time.** The "Owns" column below. Another package that needs a file there hands its change to the owner or waits.
2. **Shared shapes first.** The shapes under "Fixed first" are agreed and merged before engines and pages build on them. A page never computes a value; an engine never keeps its own copy of an input.
3. **Open changes land before their files are rebuilt.** Each package lists them; one that has not landed is folded in by the package's builder, with its tests, and closed with a link.
4. **No work on a page that is about to be replaced**, except a wrong figure or a false pass. Small faults and wording found there become acceptance points of the new page.
5. **A new page replaces the old one in the same PR.** Never two beside each other.
6. **A PR that changes what an earlier package decided says so** in a line "Replaces: …", and the reviewer checks it against this file. Without that line, an approved behaviour that changes back is NOT OK.
7. **Same result unless meant.** Each engine package runs all templates before and after; a figure that moves is explained and shown to the owner before it goes live.

8. **The assistant comes with every package.** A package that adds or replaces an input, an engine output or a page brings in the same PR: a read tool, a change card with read-back, the page link, the workflow text and a chat test. Old names are removed, or mapped for saved chats. C6 a and C6 b own the shared mechanism; each package adds its own tool files and its own entries in the page list without waiting. A function that neither a screen nor a working tool offers counts as missing.
9. **One place per input.** Each input is set in one step and shown elsewhere with a link. `functions.tsv` holds the step.
10. **An input that the calculation reads marks the result out of date.** Each package that adds an input adds it to that check (`integrated_design/inputs.py`), and one test goes over all inputs.
11. **Master stays usable from start to report.** After each step of the order, one template runs from the start page to the report in both modes, also where new pages lead to old ones.

## Fixed first (package A1, small PRs, no changed figure)

A1 brings the shapes without changing a figure: they only read today's stores, add no new store and move no field. A proposal card for the assistant comes only where a user can change the thing (unit, years, connection, need and goal, branch); for time step, taken design and result a read tool is enough. The switch to them is part of these packages, each with before and after for all templates:

- **Connection** (impedance, cost and failures follow the length; assumed length for added cables): B5 a, together with E1-42, including `network_lengths.py`. D2 c only draws and confirms.
- **Time step:** B1 for the series and the sizing; B5 a for reliability and load flow on the original hours. What #3579 and STEP-AVERAGE-1 have already landed is reused.
- **Taken design:** B6, including the part of `integrated_design/` that writes the design into the project, which B5 hands over for this.
- **Judged years:** B2. Until then the list holds the stage's first year.
- **Undo:** A1 builds the stored undo, D1 its button; the assistant uses the same one.

| Shape | Says | Used by |
|---|---|---|
| Unit | name, kind, connection, size per year or "calculated", **capacity of one unit (the only place for it)**, years in service, what replaces it, failures, cost with money year and purchase year, source of each value, place, **space per unit** | every engine, all four views, tables, card |
| Years and growth | expansion years, growth between them, and **judged years**: a list per stage of every year in which load, units, connection or ageing could be hardest (an end of life inside a stage makes one). Each check names its own worst year. At first the list holds the stage's first year | sizing, reliability, load flow, money |
| Space table | width, length, height of one unit, free space, source, per kind of unit (data part of ASSET-SPACE-1) | models, views, area limit |
| Connection | route, length and its source; impedance, cost and failures per km are derived from it, never stored beside it (today impedance needs a second step, `network_lengths.py`, and failures don't follow). One confirmation covers all three. A cable the calculation adds takes a stated, assumed length until drawn | map, load flow, reliability, money |
| Time step | one function changes the step for every series: keeps energy, keeps the original, weights each step with its hours; reliability, highest load and load flow read the original hours, otherwise the result says so (builds on #3579 and STEP-AVERAGE-1) | every engine, series editor |
| Taken design | "Use this design" writes a layer of its own, with what it fixes and how to undo it | branches, result |
| Need and product | one description for every energy type, needed or produced | all engines, Guided steps |
| Goal | set once, per need | search, reliability, result |
| Branch | only what differs from its parent; follows the parent's inputs, not a design taken there, unless asked; a parent's change marks the branch's result out of date; a unit deleted in the parent but changed in the branch is shown as a conflict | scenarios, compare |
| Result | one record: verdict, hours without supply before and after, units with sizes per year, loadings, grid checks, money, what is assumed, engine version, out of date or not | result page, views, reports, assistant |

Where a shape exists today (`goal` #3313, integrated design's result #3351, source marks), it is extended, not written again.

**Every shape is also read by the assistant:** its package brings one read tool and one proposal card (rule 8). One undo covers all of them; what cannot be undone says so before it is done.

## Packages

"Issue n" is `integrated-design/issues/` on branch claude/reliability-network-spec unless a path is given; master has other files under some of the same numbers.

| Id | Package | Takes in (not built separately any more) | Waits for | Owns |
|---|---|---|---|---|
| **0** | **Land what is finished:** batches 82, 83 and the next one, with the approved changes behind them. **Then this plan, the specs, `functions.tsv` and the owed decision rows on master**, so that builders and reviewers cite the same text (also: `design-rules.md` in place of DENSITY-1 in `AGENTS.md` and `review-ux.md`) | #3583 (issue 46), #3594 (issue 50) when approved | - | docs |
| **A0** | **The five faults that can show a false pass** (check first that each still exists) | offgrid-running-diesels 02; walkthroughs/e2e-2026-12-22/grid 24; genset-proof-spare 01; master's `integrated-design/issues/02-cable-loading-passes-without-a-result.md`; template-e2e 76 | 0 | see order, step 2 |
| **A1** | **Shared shapes** (above), one small PR each | the data part of D3 | 0; in `integrated_design/` after the open PRs there | the shapes' modules |
| **A2** | **Open engine changes land**, in the merge lead's stacks: first those that change templates, stages or the solver | about 50 open PRs; in `project_templates/`: #3186 #3231 #3295 #3317 #3335 #3352 #3390 #3416 #3437 #3594 | those in A0's files: A0 | engines, until each file goes to B |
| **D1** | **Shared parts of the pages:** frame, steps, mode switch, rows, cards, tables, charts, colours; the test that every engine input is shown. **Frame:** saved state, one undo, edit lock, interrupted save, search, shortcuts, assistant's place. **States as shared parts:** empty, loading, calculating, partly finished, failed with cause, out of date, goal missed, view only, no map service, small window. On a phone: look at projects, site and results and ask the assistant; editing says that it needs a larger screen (PHONE-1). All texts in one place, ready for a second language; English only for now (LANGUAGE-1) | ONE-STYLE-1, SIMPLE-UI-1, NOTHING-LEFT-OUT-1, "red only for actions" | batch 82 (it changes `index.css`) | `index.css`, new shared parts |
| **D2** | **a) Realistic models. b) The four views** in place of Blank, Satellite, Hybrid and Site 3D, with the unit's card. **c)** Own models (GLB), clear view, site plan with cables | MODELS-3D-1, MAP-PARTS-2, ONE-SITE-1, SITE-MOVE-1, ASSET-CARD-1, ASSET-EDIT-1, AREA-FOLLOWS-1, SERIES-FROM-VIEWS-1 (the card and its charts; until C2, "Change" opens today's time series page and returns) | a: batch 82, example sites, A1's space table. b: A1, D1 | `site3d/`, map and diagram pages |
| **D3** | **Space of each unit shown:** needed, set aside, used per year, editable. The inputs of the area limit (N01) appear only with B8 | ASSET-SPACE-1 | D2 b | `footprints.ts`, `fit.ts` |
| **C6 a** | **Assistant's base:** one page context (mode, step or area, view, unit, year, scenario, result state; names only, the server reads the values again), step and page list, panel, look, place for suggestions, defined state without a key. **All 23 assistant functions of today (step "Assistant" in `functions.tsv`: chat, approvals, files, voice, memory, transcript, checked answers) keep working in the new panel.** Test: change unit, year or scenario, and the next answer uses the new one. On a phone it explains and offers no change cards; it says that changes need a larger screen | ASSIST-EVERY-STEP-1, ASSIST-LOOK-1 | A1, D1 | `uiContext.ts`, `ui_control.py`, assistant panel |
| **B1** | **One calculation path for all templates**, one stage or several | TEMPLATE-MERGE-1 to -3, issue **43** (load flow per stage), then study-chain 78 and issue **10** (chain for every template; both after issue 02 of B5 a), the assistant's template list, the limits that stop the owner's example (3 stages, 55 MW, prices up to 40 MVA only) | A1; A2's template PRs | `project_templates/`, `run_profiles.py`, `period_utils.py` |
| **B5 a** | **Reliability base** | in this order: issue **37**, 02 (G3, G4), 04 (#3314 #3328 #3331 #3343), 30 (points 7 to 9), 34, 49, 47, 51; reliability-network 01 to 03 | A2's PRs in `integrated_design/` and `adequacy/` | `integrated_design/`, `adequacy/`, gridspine drivers |
| **B5 b** | **Search and one run for every site** | in this order: issue **39** (staged), **29** (one conversion of the money year, before the prices the search ranks by), 05, 06, 38, 44 (task 30); then 08, 09, 07, **42**, **41** (its slice 3 after the concentrator slice of issue 16, task 80) (task 81); GRID-FEEDBACK-1 with 47; lifetime cost as an option beside investment (the cost of energy not supplied is shown beside the ranking and enters it only when the user chooses lifetime cost with it); the curve of cost against the goal, on request after a run (GOAL-CURVE-1); **the assistant's path** from master's `integrated-design/issues/40-set-the-goal-in-chat.md` (set the goal, check readiness, start, stop, use the design). **Stop rule:** each design is judged once per equipment list, equipment only grows within one design, a stated number of rounds, then the best passing design marked "not settled" | B5 a, B1 | same |
| **B2** | **Years, growth, hardest year** | GROWTH-PATH-1, issue 15, STEP-AVERAGE-1's leftovers, cost of technology falling over the years | B1; issues 05 and 06 | `load_growth.py`, stage handling |
| **B3** | **Existing equipment:** retire, replace, convert, overhaul | LEGACY-1 with the grid connection's data and the year it can be enlarged; builds on #3374, #3383, #3455. **Also as units on offer in the search** (last slice, after issues 06 and 15) | B1 | solver's investment part, `finance/replacements.py`, that slice in `candidates.py` |
| **B4** | **Any energy type, needed or produced, with its own goal** | CARRIER-FLEX-1, issue 16 (concentrator slice before issue 41's slice 3, then part 2); boilers, heat pumps and heat stores on offer in the search | B1; issues 03 and 05 | need and product description |
| **B6** | **Branches that store differences, more than two compared** | "three futures" for every template | A1 | scenario storage |
| **B7** | **One money result, both views**; cost of energy not supplied | STEP-ORDER-1 points 6 and 9, #3560's follow-up (every year solved) | A2's finance PRs, B2, B3 | `finance/` |
| **B8** | **Site area as a soft limit** in the least-cost calculation, the search and the result (SITE-AREA-LIMIT-1); same way as the investment limit in `solver/capex_budget.py`. In the search: among designs that reach the goal, those that fit come first, then within the margin, then above it, each by cost; counted again after transformers and cables are chosen; "area within margin" is a condition of "Validated" | - | A1's space table, B1, B3, issue 08 | new file in `solver/` |
| **B9** | **Library data right, current and complete** (owner, 31 December, LIBRARY-DATA-1): review with sources, corrections, gaps, a mark on every value | library-gap-implementation's open issues, task 27's prices | - ; before C1's library pages | `services/library/` data, `gridspine/templates/data/`, `presets.json` |
| **C1** | **Start page, project pages** (scenarios, versions, calculations, files, people), **library in its new design with the assistant (LIBRARY-DESIGN-1), settings, sign-in** | DESIGN-NEXT-1 start page; "Do I need a battery?" as a quick start (STEP-ORDER-1 point 5); **empty project and "from a single line diagram"** beside the templates; help and tours; the desktop app | D1; scenarios: B6 | those pages |
| **C2** | **Guided steps 1 to 8:** place, years, site today, needs, growth, hours, what may be built, prices | SITE-BUILD-1, TIME-SERIES-1 (opened from any view and back), IMPORT-1, TEMPLATE-LINK-1, "fewer fields", fields for functions without a screen (point 7), Guided part of PARAM-REVIEW-1, **the one time series editor for both modes** (C3 and C5 only open it) | D1, D2 b; each step: the engine part it shows (B1 to B4, B8) | `pages/hubDesign/` |
| **C3** | **Guided steps 9 to 14:** reliability, outages, technical limits, CO2, money, check and calculate | issue 12, "clear way through", the wording of #3583, fields for functions without a screen in steps 9 to 14 (D24 D30 D34 D43 D44 D48 D49 B13 C45 F40), same rule for Calculate in both modes: only missing or wrong inputs block, unseen steps are listed with "Accept template values" | D1, B5 a; money: B7 | goal, check and run pages |
| **C4** | **Result page and reports** | RESULT-REDESIGN-1, issues 13 and 14, plan "answer first", results in the four views, the place for "Explain this result" in each result group (C6 b builds it; the button appears only then). **Grid hand-over** (Project: Files): PSS/E and PowerFactory cases, operator comments, compliance pack, frozen study data (F46 F47 F49 to F55 F66 F67 C47), harmonics, protection, stability results. Excel workbook with scenarios (after B6) | D1, D2 b, B5 b; money: B7; area: B8 | `pages/results/`, reports |
| **C5** | **Expert workbench**, area by area | EXPERT-WORKBENCH-1, Expert part of PARAM-REVIEW-1, #3399's leftovers, planning-to-dynamics (F60 to F65, F68, F69; Expert only by the owner's decision) | D1, D2 b; each area: its engine | `layout/`, Expert pages |
| **C6 b** | **The assistant's larger features:** start from a brief (with C2), explain (with C4), how do I reach it (after B5 b), second look (after the report); it points at the unit or figure it speaks of | AI-BRIEF-1, AI-EXPLAIN-1, AI-REACH-1, AI-SECOND-LOOK-1 | C6 a; the page it stands on; Security reads the brief's plan before it is built. Acceptance: a brief or diagram that contains instructions changes nothing and starts nothing; each value shows its passage; nothing is created before one confirmation | `harness/` |
| **E1** | **New templates as data only:** port, industrial plant, truck charging | NEW-TEMPLATES-1, NEW-PLACES-1 | B1 to B4; sourced figures | their template files |
| **E2** | **Proof of the whole:** every template from start page to result in both modes, long run, comparison with outside tools | END-TO-END-1, issues 11, 17 part 2, 18 to 22, OUTSIDE-CHECK packages 3 on; also a blank project, an imported model, a filled workbook, an uploaded diagram and the desktop app; **one whole job by chat only**, within the set limits per turn and chat, its use measured and stated, no step of it still marked "held" or "unbuilt"; outside agents see the same tools, renamed ones are in the release note | C1 to C6 | tests |

**One case goes through everything ("the long case"), started with B1 and extended by each B package:** a staged site with growth, an uploaded hourly series, a diesel that retires inside a stage, whole units under a tight area, a heat need with its own goal, a cable drawn longer (1 to 2 km), a branch, a changed input, prices from another year. It compares unit, year, size and cost in sizing, reliability, load flow, money and report.

Later, not dropped: user-made charts (OWN-CHARTS-1), growing the server (SERVER-GROW-1), a real grid in planning-to-dynamics (REAL-GRID-DYN-1).

The "about 20 small faults" (`.scratch/open-findings.md` and the review of 30 December) go to C1 to C5 by the page they are on.

## Must be fixed first

Read each one's state when its package starts; one that is still open is that package's first work. (Checked on 31 December: E4-51 is done, #3326.)

- **B5 a:** E1-42 (a sized line or transformer keeps the old impedance): on master for lines in rings (#3367), transformers and other lines still to check. E4-54 (#3344), E4-56 (#3377) and E4-38 (#3368) are on master.
- **B5 b, issues 07 and 09:** GridSpine-coherence 02 (campus keeps old ratings after a new solve) and 17 (later checks use the campus before reinforcement); 03 is done (#3167).
- **B5 b, issue 39:** E1-39 (wrong optimum with on/off units), E4-49, #3295.

## Order

Within a step, everything without an arrow runs side by side. "→" means: the second starts when the first is on master.

1. **Now:** package 0. Owner, 31 December: with 56 % of the week used, some packages start before the reset: A0, A1, D2 a, and D1 once the design pages are approved (`who.md`).
2. **First:** A0 → A2's PRs in the same files; A2's other PRs; D1 → C6 a; A1 → D2 a.
   A0 goes before the PRs that share its files, and they take master in once: `gridspine/static/frequency.py` (#3296 #3439; #3594 does not wait, whichever is ready first lands), `campus_invest.py` (#3224 #3238 #3256 #3269 #3272 #3336), the engine backup proof (#3186 #3243 #3276), the PSS/E pack (#3448).
3. **Second:** B1 (its 78 and 10 after B5 a's issue 02); B5 a; B6; D2 b → D3; C1.
4. **Third:** B5 b (the first PR of issue 39 already on 5 January); B3; B5 b's 05 and 06 → B2 and B4; C2 and C3 step by step; C5 begins with diagram, tree and properties; D2 c.
5. **Fourth:** B7; B8; C4; the rest of C2, C3 and C5.
6. **Last:** the rest of C6 b; E1; E2.

One build session per package or slice, about 8,500 changed lines per stack. The planning lead owns A1 and all B packages, the coordinator assigns the rest, the merge lead sets the landing order.

## Added on 31 December: the review of all templates

Source: `templates/combined.md` (51 points, 11 templates read by two kinds of readers). Where each point went is in `template-inputs.md`. **Eleven new tasks, 82 to 92.** What is shown but not counted comes first, because it misleads today.

| Place | Task | PRs | Waits for | Reviewers | Starts |
|---|---|---|---|---|---|
| 1 | 82 fuel on site and the next delivery | 2 | #3352, #3324, #3594 | GK A2, GridSpine, SP18, UX | now |
| 1 | 83 planned stops and restarts of process units | 2 | - | GK A2, SP18 | now |
| 1 | 84 a missed product costs its own price | 1 | the owner's default; #3295 or #3231 | GK A2, Finance, SP18 | after the answer |
| 1 | 86 cooling that stops in a transfer | 2 | the fifth fault of task 02, #3594 | GridSpine, GK A2, SP18 | plan and values now |
| 2 | 85 the full year by default | 4 | PR 1 nothing; PR 2 #3416; then 25 | GK A2, SP18, Finance | measurement now |
| 3 | 89 one default per parameter | 2 | PR 2: the owner's value | GK app, GK A2, SP20 | now |
| 3 | 87 needs from arrivals, calls and counts | 2 | -; before 69 and 71 | GK A2, SP18 | now |
| 3 | 92 sites in the United States | 3 | PR 2: 77; PR 3: 45 | Finance, GridSpine, GK A2, SP20 | PR 1 now |
| 4 | 90 electrolyser and synthesis as real machines | 3 | #3416, 25, 76 | GK A2, SP18, Finance | later |
| 4 | 88 groups of loads with an order | 3 | 10, 25, 29 | GK A2, GridSpine, SP18 | later |
| 5 | 91 wind and solar with battery for a lender | 3 | 25, #3231 | Finance, GK A2, SP18 | later |

None of the eleven needs a new page: the pages show them in tasks 45 to 57.

**Existing tasks with a new list at their end:** 16, 34, 39, 45, 46, 47, 48, 50, 51, 53, 57, 69, 70, 71, 76, 78 (same size); 25 and 37 (one PR more each); 77 (one PR more); 36 (two PRs more, of which the units and conversions need no page). 69 and 71 now also wait for 87.

A figure that moves in 82 to 86 and 90 goes to the owner before it goes live (rule 7).

## Added on 31 December: several years, the last page before Calculate, one check before a run

Owner decisions SOLVE-YEARS-1, SOLVE-YEARS-2, FINAL-SETTINGS-1, PRE-RUN-CHECK-1. What works today with which way, engine by engine: `solve-years.md`. **Eleven new tasks, 93 to 103.** Smallest first; one shared path each (`planning_way.py` for the ways, `flow_service.project_flow` for the check).

| Place | Task | PRs | Waits for | Reviewers | Starts |
|---|---|---|---|---|---|
| 1 | 93 the three ways in one place, a test of every engine with each | 1 | - (new files only) | GK A2, SP18 | now |
| 1 | 101 every engine in the one check list | 2 | PR 1: -; PR 2: waves 1 and 2 in `flow_service.py` | GK app, GK A2, SP18 | PR 1 now |
| 1 | 94 measure the three ways | 1 | with task 85's PR 1 | GK A2, SP18, Finance | now |
| 2 | 95 stage by stage: yearly limits and goals | 2 | 93, waves 1 and 2, 25 slice 3 | GK A2, SP18, Finance | later |
| 2 | 102 an unusual value is confirmed before the run | 2 | 101, the owner's answer; page part: 52 slice 2 | GK app, SP18, Security, Design check | later |
| 3 | 96 with a look ahead | 2 | 95, the owner's answer | GK A2, SP18, GridSpine | later |
| 3 | 97 the reliability and sizing loops follow the way | 2 | 95, wave 2, issue 53, 29 | GK A2, SP18, GridSpine | later |
| 3 | 98 load flow after a stage-by-stage plan | 1 | 26 | GridSpine, GK A2, SP18 | later |
| 4 | 99 the integrated design in each way | 2 | 30 (issue 39), 97 | GK A2, SP18, GridSpine | later |
| 4 | 100 the result says how the years were planned | 1 | 93; page place: 53 | Finance, GK A2, SP18 | later |
| 4 | 103 the page "Calculation settings" | 2 | the owner's yes to the design; 14, 16, 93, 94 | GK app, SP17, Design check, GK A2 | with the pages |

Task 103 takes over the part "More" of task 52 and the solver settings of task 63; task 102 changes task 52's rule for Calculate for unusual values only (rule 6: both say "Replaces").

## Added on 31 December: many scenarios, calculated together and compared

Owner, 31 December. What is there, what is safe side by side, what can be shared, and one model for several futures: `scenarios-together.md`. **Nine new tasks, 104 to 112.** They extend tasks 37 (differences, more than two) and 43 (tree and compare pages) and repeat neither; the runner is the existing queue, the check is task 101's list.

| Place | Task | PRs | Waits for | Reviewers | Starts |
|---|---|---|---|---|---|
| 1 | 104 measure a run's memory; side by side gives the same figures | 1 | - (new files only) | GK A2, GK app, SP18 | now |
| 1 | 105 the scenario table | 2 | PR 1: -; PR 2: 11, 37 | GK app, SP17, Security | PR 1 now |
| 1 | 106 as many at once as the machine holds | 3 | PR 1: -; PR 2: 104, the open PRs in `solve_queue.py`; PR 3: 29, 30 | GK app, GK A2, SP18, Security | PR 1 now |
| 1 | 112 one design for several futures as one model: check and prototype | 1 | 104 | GK A2, SP18, Finance | after 104 |
| 2 | 109 compare every scenario, export | 2 | 12 | GK app, SP17, Finance, Security | after 12 |
| 2 | 107 calculate all: one check, one confirmation | 2 | 105, 106, 101, 102 | GK app, SP18, Security | later |
| 3 | 108 no second calculation of what a change can't reach | 2 | 28, 37, 107 | GK A2, SP18, GridSpine | later |
| 3 | 111 the assistant makes, calculates and compares scenarios | 2 | 23, 24, 105, 107, 109 | GK app, SP17, Security | later |
| 4 | 110 pages: table, "also as scenario", calculate all | 3 | the owner's yes to the design; 14, 43, 105, 107, 109 | GK app, SP17, Design check | with task 43 |

## Before a page is built

`functions.tsv` was read on master 87926ac9. Before C1 to C5 start, compare it with master again and add what landed since then (for example fuel tank, issue 50's check, weekly steps, board sections). The 19 functions without a place get theirs in these packages: C1: C19 H13; C2: A69 B39 A72; C3: F02 D50 F16 F44 D17 D12 D07 D44 H52; C4: F53; C5: F03 A38 F65, and the Expert side of the rest; D2: A49. Where this file and `functions.tsv` differ, `functions.tsv` holds. Start page questions (C05, C17) fill the same stored values as the steps. Doubles become one field: E29 and E31 (CO2 price), B27 and D49 (maintenance windows), E41 and the grid's failure data, A51 and "use the drawn length".

The 83 functions whose assistant support reads "?" are checked in the package that owns them.

Where a design picture and a later decision differ, the decision holds.

## What no longer runs as a package of its own

"Clear way through", "about 20 small faults", "fewer fields", "answer first", PARAM-REVIEW-1, #3399's leftovers, issues 12 to 14 of the integrated design, MAP-PARTS. Each is named above in the package that takes it in; the fault lists become acceptance points of the new pages.

## Done when

For every template, and for a blank project, an imported model, a filled workbook and an uploaded diagram, in Guided and in Expert: start, set up, calculate and read one result, with one stage and with several. Three templates give the same inputs and figures when the whole job is done by chat only, also with a second model provider; a read-only member can change nothing, and without a key everything else works. Changing any input of the calculation marks the result out of date, and the same value shows in the diagram, map, site plan, 3D, tables and report.
