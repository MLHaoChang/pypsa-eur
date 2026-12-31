# One plan for the new design and the calculation (ONE-PLAN-1)

Status: checked by an independent reader on 31 December, its 14 findings worked in. The planning lead and the merge lead confirm it on 4 January before the first package starts.

Owner, 31 December 2026: build the integrated tool with all approved design and engine changes, merged into one coherent plan, so that nothing is done twice or changed and then reverted.

**This file sets the order.** What each part must do stays in its own spec; where an order there differs, this file holds:

| Spec | Holds |
|---|---|
| `../one-template-2026-12-30/spec.md`, `design-rules.md`, `functions.tsv` | templates, years, growth, energy types, existing equipment, pages, all 481 functions |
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

## Fixed first (package A1, small PRs, no new behaviour)

| Shape | Says | Used by |
|---|---|---|
| Unit | name, kind, connection, size per year or "calculated", years in service, what replaces it, failures, cost, source of each value, place, **space per unit** | every engine, all four views, tables, card |
| Years and growth | expansion years, growth between them, and the **judged year** as an input of every check (first the stage's first year, later its hardest one) | sizing, reliability, load flow, money |
| Space table | unit size, free space, capacity per unit, source, per kind of unit (data part of ASSET-SPACE-1) | models, views, area limit |
| Need and product | one description for every energy type, needed or produced | all engines, Guided steps |
| Goal | set once, per need | search, reliability, result |
| Branch | only what differs from its parent | scenarios, compare |
| Result | one record: verdict, hours without supply before and after, units with sizes per year, loadings, grid checks, money, what is assumed, engine version, out of date or not | result page, views, reports, assistant |

Where a shape exists today (`goal` #3313, integrated design's result #3351, source marks), it is extended, not written again.

## Packages

"Issue n" is `integrated-design/issues/` on branch claude/reliability-network-spec unless a path is given; master has other files under some of the same numbers.

| Id | Package | Takes in (not built separately any more) | Waits for | Owns |
|---|---|---|---|---|
| **0** | **Land what is finished:** batches 82, 83 and the next one, with the approved changes behind them | #3583 (issue 46), #3594 (issue 50) when approved | - | - |
| **A0** | **The five faults that can show a false pass** (check first that each still exists) | offgrid-running-diesels 02; walkthroughs/e2e-2026-12-22/grid 24; genset-proof-spare 01; master's `integrated-design/issues/02-cable-loading-passes-without-a-result.md`; template-e2e 76 | 0 | see order, step 2 |
| **A1** | **Shared shapes** (above), one small PR each | the data part of D3 | 0; in `integrated_design/` after the open PRs there | the shapes' modules |
| **A2** | **Open engine changes land**, in the merge lead's stacks: first those that change templates, stages or the solver | about 50 open PRs; in `project_templates/`: #3186 #3231 #3295 #3317 #3335 #3352 #3390 #3416 #3437 #3594 | those in A0's files: A0 | engines, until each file goes to B |
| **D1** | **Shared parts of the pages:** frame, steps, mode switch, rows, cards, tables, charts, colours; the test that every engine input is shown | ONE-STYLE-1, SIMPLE-UI-1, NOTHING-LEFT-OUT-1, "red only for actions" | batch 82 (it changes `index.css`) | `index.css`, new shared parts |
| **D2** | **a) Realistic models. b) The four views** in place of Blank, Satellite, Hybrid and Site 3D, with the unit's card. **c)** Own models (GLB), clear view, site plan with cables | MODELS-3D-1, MAP-PARTS-2, ONE-SITE-1, SITE-MOVE-1, ASSET-CARD-1, ASSET-EDIT-1, AREA-FOLLOWS-1, SERIES-FROM-VIEWS-1 (the card and its charts; the link to the full editor with C2) | a: batch 82, example sites, A1's space table. b: A1, D1 | `site3d/`, map and diagram pages |
| **D3** | **Space of each unit shown:** needed, set aside, used per year, editable | ASSET-SPACE-1 | D2 b | `footprints.ts`, `fit.ts` |
| **B1** | **One calculation path for all templates**, one stage or several | TEMPLATE-MERGE-1 to -3, issue **43** (load flow per stage), issue **10** (chain for every template), study-chain 78, the limits that stop the owner's example (3 stages, 55 MW, prices up to 40 MVA only) | A1; A2's template PRs | `project_templates/`, `run_profiles.py`, `period_utils.py` |
| **B5 a** | **Reliability base** | in this order: issue **37**, 02 (G3, G4), 04 (#3314 #3328 #3331 #3343), 30 (points 7 to 9), 34, 49, 47, 51; reliability-network 01 to 03 | A2's PRs in `integrated_design/` and `adequacy/` | `integrated_design/`, `adequacy/`, gridspine drivers |
| **B5 b** | **Search and one run for every site** | in this order: issue **39** (staged), 05, 06, 38, 44, 08, 09, 07, **42**, **41** | B5 a, B1 | same |
| **B2** | **Years, growth, hardest year** | GROWTH-PATH-1, issue 15 | B1; issues 05 and 06 | `load_growth.py`, stage handling |
| **B3** | **Existing equipment:** retire, replace, convert, overhaul | LEGACY-1; builds on #3374, #3383, #3455 | B1 | solver's investment part, `finance/replacements.py` |
| **B4** | **Any energy type, needed or produced, with its own goal** | CARRIER-FLEX-1, issue 16 (concentrator slice, then part 2) | B1; issues 03 and 05 | need and product description |
| **B6** | **Branches that store differences, more than two compared** | "three futures" for every template | A1 | scenario storage |
| **B7** | **One money result, both views**; cost of energy not supplied | STEP-ORDER-1 points 6 and 9, #3560's follow-up (every year solved) | A2's finance PRs, B2, B3 | `finance/` |
| **B8** | **Site area as a soft limit** in the least-cost calculation, the search and the result (SITE-AREA-LIMIT-1); same way as the investment limit in `solver/capex_budget.py` | - | A1's space table, B1, B3, issue 08 | new file in `solver/` |
| **C1** | **Start page, project pages** (scenarios, versions, calculations, files, people), **library, settings, sign-in** | DESIGN-NEXT-1 start page; "Do I need a battery?" as a quick start (STEP-ORDER-1 point 5) | D1; scenarios: B6 | those pages |
| **C2** | **Guided steps 1 to 8:** place, years, site today, needs, growth, hours, what may be built, prices | SITE-BUILD-1, TIME-SERIES-1 (opened from any view and back), IMPORT-1, TEMPLATE-LINK-1, "fewer fields", fields for functions without a screen (point 7), Guided part of PARAM-REVIEW-1 | D1, D2 b; each step: the engine part it shows (B1 to B4, B8) | `pages/hubDesign/` |
| **C3** | **Guided steps 9 to 14:** reliability, outages, technical limits, CO2, money, check and calculate | issue 12, "clear way through", the wording of #3583 | D1, B5 a; money: B7 | goal, check and run pages |
| **C4** | **Result page and reports** | RESULT-REDESIGN-1, issues 13 and 14, plan "answer first", results in the four views | D1, D2 b, B5 b; money: B7; area: B8 | `pages/results/`, reports |
| **C5** | **Expert workbench**, area by area | EXPERT-WORKBENCH-1, Expert part of PARAM-REVIEW-1, #3399's leftovers | D1, D2 b; each area: its engine | `layout/`, Expert pages |
| **C6** | **Assistant in every step** and the four AI features | ASSIST-EVERY-STEP-1, ASSIST-LOOK-1, AI-EXPLAIN-1, AI-REACH-1, AI-BRIEF-1, AI-SECOND-LOOK-1 | the page it stands on; reach: B5 b; uploads: Security | `harness/`, assistant panel |
| **E1** | **New templates as data only:** port, industrial plant, truck charging | NEW-TEMPLATES-1, NEW-PLACES-1 | B1 to B4; sourced figures | their template files |
| **E2** | **Proof of the whole:** every template from start page to result in both modes, long run, comparison with outside tools | END-TO-END-1, issues 11, 17 part 2, 18 to 22, OUTSIDE-CHECK packages 3 on | C1 to C5 | tests |

The "about 20 small faults" (`.scratch/open-findings.md` and the review of 30 December) go to C1 to C5 by the page they are on.

## Must be fixed first

Read each one's state when its package starts; one that is still open is that package's first work. (Checked on 31 December: E4-51 is done, #3326.)

- **B5 a:** E4-54 (critical load without its cooling), E4-56 (a 36.67 MW unit counts as one), E1-42 (a sized line or transformer keeps the old impedance).
- **B5 b, issue 39:** E1-39 (wrong optimum with on/off units), E4-38, E4-49, #3295.

## Order

Within a step, everything without an arrow runs side by side. "→" means: the second starts when the first is on master.

1. **Now, until the usage reset (4 January, 17:00Z):** package 0 only.
2. **First:** A0 → A2's PRs in the same files; A2's other PRs; D1; A1 → D2 a.
   A0 goes before the PRs that share its files, and they take master in once: `gridspine/static/frequency.py` (#3296 #3439 #3594), `campus_invest.py` (#3224 #3238 #3256 #3269 #3272 #3336), the engine backup proof (#3186 #3243 #3276), the PSS/E pack (#3448).
3. **Second:** B1; B5 a; B6; D2 b → D3; C1.
4. **Third:** B5 b; B3; B5 b's 05 and 06 → B2 and B4; C2 and C3 step by step; C5 begins with diagram, tree and properties; D2 c.
5. **Fourth:** B7; B8; C4; the rest of C2, C3 and C5.
6. **Last:** C6; E1; E2.

One build session per package or slice, about 8,500 changed lines per stack. The planning lead owns A1 and all B packages, the coordinator assigns the rest, the merge lead sets the landing order.

## Before a page is built

`functions.tsv` was read on master 87926ac9. Before C1 to C5 start, compare it with master again and add what landed since then (for example fuel tank, issue 50's check, weekly steps, board sections). The 19 functions without a place (end of the template spec) get theirs in the same step.

## What no longer runs as a package of its own

"Clear way through", "about 20 small faults", "fewer fields", "answer first", PARAM-REVIEW-1, #3399's leftovers, issues 12 to 14 of the integrated design, MAP-PARTS. Each is named above in the package that takes it in; the fault lists become acceptance points of the new pages.

## Done when

For every template, in Guided and in Expert: start, set up, calculate and read one result, with one stage and with several. Changing any one input marks the result out of date, and the same value shows in the diagram, map, site plan, 3D, tables and report.
