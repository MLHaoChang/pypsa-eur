# One plan for the new design and the calculation (ONE-PLAN-1)

Status: draft, being checked for gaps by an independent reader.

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
| Years and growth | expansion years, growth between them, hardest year of each stage | sizing, reliability, load flow, money |
| Need and product | one description for every energy type, needed or produced | all engines, Guided steps |
| Goal | set once, per need | search, reliability, result |
| Branch | only what differs from its parent | scenarios, compare |
| Result | one record: verdict, hours without supply before and after, units with sizes per year, loadings, grid checks, money, what is assumed, engine version, out of date or not | result page, views, reports, assistant |

Where a shape exists today (`goal` #3313, integrated design's result #3351, source marks), it is extended, not written again.

## Packages

| Id | Package | Takes in (not built separately any more) | Waits for | Owns |
|---|---|---|---|---|
| **0** | **Land what is finished:** batches 82 to 84 and the approved changes behind them | - | - | - |
| **A0** | **The five faults that can show a false pass** | offgrid-running-diesels 02, e2e grid 24, genset-proof-spare 01, integrated-design 02, template-e2e 76 | 0 | the files of each fault |
| **A1** | **Shared shapes** (above) | - | 0 for the files it touches | the shapes' modules |
| **A2** | **Open engine changes land**, in the merge lead's stacks: first those that touch template, stage or solver files | about 50 open PRs; template files alone: #3157 #3186 #3295 #3296 #3317 #3352 #3390 #3437 #3470 #3484 #3485 #3560 #3594 | A0 | engines, until each file goes to B |
| **D1** | **Shared parts of the pages:** frame, steps, mode switch, rows, cards, tables, charts, colours | ONE-STYLE-1, SIMPLE-UI-1, "red only for actions", start of "calmer Expert" | #3571 only (the one open PR that touches `index.css`) | `index.css`, new shared parts |
| **D2** | **Realistic models and the four views** in place of Blank, Satellite, Hybrid and Site 3D; then own models (GLB), clear view, site plan with cables | MODELS-3D-1, MAP-PARTS-2, ONE-SITE-1, SITE-MOVE-1 | #3571 and the example-sites PR; A1 for the unit; D1 for the card | `site3d/`, map and diagram pages |
| **D3** | **Space of each unit** (ASSET-SPACE-1, map spec) | - | A1; D2 for showing it | size table, `footprints.ts`, `fit.ts` |
| **B8** | **Site area as a soft limit** in the least-cost calculation, the search and the result (SITE-AREA-LIMIT-1, map spec); same way as the investment limit in `solver/capex_budget.py` | - | D3's table, B1 (years), B3 for space given back; the search part with B5 | new file in `solver/`, one row in the result |
| **B1** | **One calculation path for all templates**; one stage or several | TEMPLATE-MERGE-1 to -3; issues **39** (staged plans in the run), **43** (load flow per stage), **42** (search for every site) are the pieces of this package, each with its own order | A1; A2's template PRs; 37 | `project_templates/`, `run_profiles.py`, `period_utils.py` |
| **B2** | **Years, growth, hardest year** | GROWTH-PATH-1, issue 15 | B1 | `load_growth.py`, stage handling |
| **B3** | **Existing equipment:** retire, replace, convert, overhaul | LEGACY-1; builds on #3374, #3383, #3455 | B1 | solver's investment part, `finance/replacements.py` |
| **B4** | **Any energy type, needed or produced, with its own goal** | CARRIER-FLEX-1, issues **41** and **16** | B1 | need and product description |
| **B5** | **Reliability, load flow in outages, switching, search, grid checks as one run** | issues 37, 38, 34, 05 to 09, 47, 49, 50, reliability-network 01 to 03 | A2; 37 first; 39 before staged sites | `integrated_design/`, `adequacy/`, gridspine drivers |
| **B6** | **Branches that store differences, more than two compared** | SCENARIO-TREE-1, "three futures" | A1 | scenario storage |
| **B7** | **One money result, both views**; cost of energy not supplied | STEP-ORDER-1 points 6 and 9, #3560's follow-up (every year solved) | A2's finance PRs, B2, B3 | `finance/` |
| **C1** | **Start page, projects, scenarios** | DESIGN-NEXT-1 start page | D1, B6 for scenarios | start and project pages |
| **C2** | **Guided steps 1 to 8:** place, years, site today, needs, growth, hours, what may be built, prices | SITE-BUILD-1, TIME-SERIES-1, IMPORT-1, Guided part of PARAM-REVIEW-1, "fewer fields" | D1, D2; each step waits for the engine part it shows (B1 to B4) | `pages/hubDesign/` |
| **C3** | **Guided steps 9 to 14:** reliability, outages, technical limits, CO2, money, check and calculate | issue 12 (goal page), 46 (start check), "clear way through" | D1, B5, B7 | goal, check and run pages |
| **C4** | **Result page and reports** | RESULT-REDESIGN-1, issues 13 and 14, plan "answer first", results in the four views | D1, D2, result shape, B5, B7 | `pages/results/`, reports |
| **C5** | **Expert workbench**, area by area | EXPERT-WORKBENCH-1, Expert part of PARAM-REVIEW-1 | D1, D2; then each area with its engine | `layout/`, Expert pages |
| **C6** | **Assistant in every step** and the four AI features | ASSIST-EVERY-STEP-1, ASSIST-LOOK-1, AI-EXPLAIN-1, AI-REACH-1, AI-BRIEF-1, AI-SECOND-LOOK-1 | the page it stands on; reach: B5; reading uploads: Security | `harness/`, assistant panel |
| **E1** | **New templates as data only:** port, industrial plant, truck charging | NEW-TEMPLATES-1, NEW-PLACES-1 | B1 to B4; sourced figures | their template files |
| **E2** | **Proof of the whole:** every template from start page to result in both modes, and the comparison with outside tools | END-TO-END-1, OUTSIDE-CHECK packages 3 on, issue 22 | C1 to C5 | tests |

## Order

1. **Now, until the usage reset (4 January, 17:00Z):** package 0 only.
2. **First wave, side by side:** A0, A1, A2, D1, D2's models. They touch different files: on 31 December only #3571 and #3186 touch `site3d/`, and only #3571 touches `index.css`. Issue 37 goes on.
3. **Second wave:** B1, B5, B6, D2's views, D3, C1.
4. **Third wave:** B2, B3, B4, B7, then B8; C2, C3 and C4 step by step as their engine part lands; C5 begins with the diagram, tree and properties.
5. **Last:** C6, E1, E2.

One build session per package or slice, about 8,500 changed lines per stack. The planning lead owns A1 and B1 to B7, this file's owner (coordinator) assigns the rest, the merge lead sets the landing order.

## Before a page is built

`functions.tsv` was read on master 87926ac9. Before C1 to C5 start, compare it with master again and add what landed since then (for example fuel tank, issue 50's check, weekly steps, board sections). The 19 functions without a place (end of the template spec) get theirs in the same step.

## What no longer runs as a package of its own

"Clear way through", "about 20 small faults", "fewer fields", "answer first", PARAM-REVIEW-1, #3399's leftovers, issues 12 to 14 of the integrated design, MAP-PARTS. Each is named above in the package that takes it in; the fault lists become acceptance points of the new pages.

## Done when

For every template, in Guided and in Expert: start, set up, calculate and read one result, with one stage and with several. Changing any one input marks the result out of date, and the same value shows in the diagram, map, site plan, 3D, tables and report.
