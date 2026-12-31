# First packages for Codex

Written by `tools/register.py` on 31 December 2026, 08:28 UTC. Codex is an additional team; Claude stays the coordinator, gives out the work and merges (`CODEX-TEAM.md`).

**The first two packages are CX-001-r1 (task 105 part 1) and CX-002-r1 (task 106 part 1).** Both are reserved and start with Codex's ACK. The candidates below come later and only by an OFFER; being on this list is no permission. W1, W7 and W8 stay with Claude.

| Package | Who | What | Start | Depends on | Size | Reviewers |
|---|---|---|---|---|---|---|
| W3 | CX-001-r1 | The scenario table, part 1 (task 105) | reserved for Codex; starts with its acknowledgement | - | about 600 lines | GK app, second pass |
| W4 | CX-002-r1 | How many runs at once, part 1 (task 106) | reserved for Codex; starts with its acknowledgement | -; its figures come from W2 later | about 400 lines | GK app, GK A2, second pass |
| W2 | candidate | Measure a run's memory; side by side gives the same figures (task 104) | later, by OFFER only | - | about 400 lines | GK A2, GK app, second pass |
| W5 | candidate | The three ways to plan years in one place, with a test of every engine (task 93) | later, by OFFER only: a Claude session has it and has not started | - | about 500 lines | GK A2, second pass |
| W6 | candidate | One check before a run, part 1 (task 101) | later, by OFFER only, after W5 | W5 (reads its table) | about 500 lines | GK app, GK A2, second pass |
| W9 | candidate | Cooling that stops in a transfer: the plan (task 86) | later, by OFFER only, plan only | code after fault 5 of task 02 and #3594 | one page | GK GridSpine, GK A2 read the plan |
| W10 | candidate | Old drafts: check, then close (17 pull requests) | later, by OFFER only | - | small | GK app or GK A2 |
| W1 | Claude | Bring in what is finished | stays with Claude: one process merges | the tests of batch 87 | batches 87 and 88 | none new: every member is approved |
| W7 | Claude | The site lasts the outage asked: finish #3594 | stays with Claude | #3352, live | open PR | GK GridSpine, second pass, Security, UX |
| W8 | Claude | Open changes whose builder rests: #3279, #3335, #3238, #3392 | stays with Claude, one at a time | #3335 on #3295; #3238 and #3392 after #3224 | four open PRs | as the merge check names them |

**What may run beside what:** W3 and W4 share no file with each other or with any open pull request. W2, W5, W9 and W10 share none with them either. W6 follows W5.

### W3: The scenario table, part 1 (task 105)

No route and nothing stored, so it touches nothing that exists.

- **Files owned:** `pypsa-gui/backend/services/scenario_table/**`, `pypsa-gui/backend/tests/test_scenario_table.py`, `doc/release-notes.d/codex-cx-001-scenario-table.md` (new files only, checked: no open pull request touches them)
- **Depends on:** -
- **Tests:** new unit tests; a stored set of three futures becomes a table and comes back unchanged
- **Reviewers:** GK app, second pass

### W4: How many runs at once, part 1 (task 106)

A pure function; the queue uses it in part 2, after the open changes in `solve_queue.py`.

- **Files owned:** `pypsa-gui/backend/services/run_slots.py`, `pypsa-gui/backend/tests/test_run_slots.py`, `doc/release-notes.d/codex-cx-002-run-slots.md` (new files only, checked: no open pull request touches them)
- **Depends on:** -; its figures come from W2 later
- **Tests:** given readings, also none at all; mutant: ignore the reserve
- **Reviewers:** GK app, GK A2, second pass

### W2: Measure a run's memory; side by side gives the same figures (task 104)

The other scenario tasks rest on its figures. Agree on one table with task 85, which measures full years.

- **Files owned:** `pypsa-gui/backend/tests/test_side_by_side_same_figures.py`, `pypsa-gui/backend/smoke/memory_per_run.py`, `.scratch/integrated-tool-2026-12-31/research/memory-per-run.md` (new files only, checked: no open pull request touches them)
- **Depends on:** -
- **Tests:** the new test with the queue at 1 and at 4, real solver
- **Reviewers:** GK A2, GK app, second pass

### W5: The three ways to plan years in one place, with a test of every engine (task 93)

New files only; tasks 95 to 100 build on it.

- **Files owned:** `pypsa-gui/backend/services/solver/planning_way.py`, `pypsa-gui/backend/tests/test_planning_way_matrix.py` (new files only, checked: no open pull request touches them)
- **Depends on:** -
- **Tests:** every row of `solve-years.md` has a test; known gaps are strict expected failures
- **Reviewers:** GK A2, second pass

### W6: One check before a run, part 1 (task 101)

New file only. Part 2 changes `flow_service.py` and waits for the open changes there.

- **Files owned:** `pypsa-gui/backend/services/flow_engine_checks.py`, `pypsa-gui/backend/tests/test_flow_engine_checks.py` (new files only, checked: no open pull request touches them)
- **Depends on:** W5 (reads its table)
- **Tests:** each engine's own refusal appears once, with its text
- **Reviewers:** GK app, GK A2, second pass

### W9: Cooling that stops in a transfer: the plan (task 86)

The plan is needed before the code and touches nothing.

- **Files owned:** `.scratch/integrated-tool-2026-12-31/plans/86-cooling-in-a-transfer.md` (new files only, checked: no open pull request touches them)
- **Depends on:** code after fault 5 of task 02 and #3594
- **Tests:** -
- **Reviewers:** GK GridSpine, GK A2 read the plan

### W10: Old drafts: check, then close (17 pull requests)

The owner decided "check, then close". List at the end of PRS.md.

- **Files owned:** new small test files only, where a test is still missing on master
- **Depends on:** -
- **Tests:** each test that is taken over fails without what it guards
- **Reviewers:** GK app or GK A2

### W1: Bring in what is finished

Everything else waits for it. Land #3624 when all parts are green, then batch 88 (#3315 #3327 #3301 #3600 #3608), then #3383 and #3602 with their fixes. Only one process merges.

- **Files owned:** no file of its own
- **Depends on:** the tests of batch 87
- **Tests:** `scripts/coord/premerge.sh <pr>` from a new checkout of master; the full test of the batch
- **Reviewers:** none new: every member is approved

### W7: The site lasts the outage asked: finish #3594

Take master in once, close the test gaps, ask for reviews. Tasks 82 and 86 wait for it. It shares files with #3606 and #3224: they land first.

- **Files owned:** branch claude/issue50-outage-check only
- **Depends on:** #3352, live
- **Tests:** its own tests, then the test gaps in `island.py` and four modules
- **Reviewers:** GK GridSpine, second pass, Security, UX

### W8: Open changes whose builder rests: #3279, #3335, #3238, #3392

Written long ago, not looked after now. Bring each to a version that can be reviewed.

- **Files owned:** their own branches only
- **Depends on:** #3335 on #3295; #3238 and #3392 after #3224
- **Tests:** `scripts/coord/prepush.sh`; the tests that are red today
- **Reviewers:** as the merge check names them

## The seven lists

### Reserved for Codex

- **105** The scenario table: what differs, filled once: CX-001-r1; part 1: new files; part 2 after 11 and 37
- **106** As many at once as the machine holds, the rest waits: CX-002-r1; part 1: new file; part 2 after 104 and the open PRs in solve_queue.py; part 3 after 29, 30

### Free, start only by an OFFER

- **104** Measure a run's memory, and prove that side by side gives the same figures: everything, new files only

### Continue from an existing branch, never write again

- **02** The five faults that can show a false pass: `claude/checks-cable-loading`, `claude/unit-trip-every-source`
- **04** Shape: unit: `claude/shape-unit`
- **05** Shape: years, growth and judged years: `claude/shape-years`
- **06** Shape: space of one unit per kind: `claude/unit-space`
- **11** Shape: branch: `claude/shape-branch`
- **17** Realistic models and example sites filled: `claude/site3d-examples`
- **25** One calculation path for all templates: `claude/task-25-one-path-plan`, `claude/loops-judge-every-stage`
- **26** Load flow for every stage: `claude/ac-pf-per-stage`, `claude/ac-pf-per-stage-readers`, `claude/ac-pf-per-stage-outside`
- **76** Library: wrong and outdated values corrected: `claude/library-money-labels`, `claude/library-grid-code-citations`, `claude/library-region-field`
- **80** Concentrator: several users on one site, each with a goal: `claude/nearest-store-first`
- **82** Fuel on site and the next delivery count: `claude/fuel-tank-runs-empty`, `claude/fuel-tank-runs-empty-join`, `claude/fuel-tank-in-simulation`
- **83** Planned stops and restarts of process units count: `claude/process-planned-stops`
- **87** Needs made from arrivals, calls and counts: `claude/needs-from-counts`, `claude/needs-from-calls`
- **89** One default per parameter: `claude/one-default-per-parameter`
- **92** Sites in the United States: `claude/us-sites-money`

All of it is Claude's. Also: the branches without a pull request in `TASK-REGISTER.md`.

### Already have a pull request

- **02** The five faults that can show a false pass: #3606 (IN_REVIEW)
- **04** Shape: unit: #3607 (AWAITING_CI)
- **05** Shape: years, growth and judged years: #3608 (AWAITING_MERGE)
- **11** Shape: branch: #3613 (APPROVED)
- **17** Realistic models and example sites filled: #3600 (AWAITING_MERGE)
- **26** Load flow for every stage: #3601 (APPROVED), #3615 (PR_SUBMITTED), #3632 (PR_SUBMITTED)
- **76** Library: wrong and outdated values corrected: #3604 (CHANGES_REQUESTED), #3605 (IN_REVIEW), #3627 (PR_SUBMITTED)
- **80** Concentrator: several users on one site, each with a goal: #3631 (PR_SUBMITTED)
- **83** Planned stops and restarts of process units count: #3625 (CHANGES_REQUESTED)
- **87** Needs made from arrivals, calls and counts: #3622 (IN_REVIEW), #3626 (IN_REVIEW)
- **89** One default per parameter: #3629 (PR_SUBMITTED)
- **92** Sites in the United States: #3620 (PR_SUBMITTED)

### Reserved for Claude sessions

- **02** The five faults that can show a false pass (`gJeq1hCR`)
- **04** Shape: unit (`dZnKQeaV`)
- **05** Shape: years, growth and judged years (`FysThY9J`)
- **06** Shape: space of one unit per kind (`RbYATLge`)
- **07** Shape: connection (`dZnKQeaV`)
- **08** Shape: time step (`FysThY9J`)
- **09** Shape: taken design and stored undo (`dZnKQeaV`)
- **10** Shape: need, product and goal (`FysThY9J`)
- **11** Shape: branch (`dZnKQeaV`)
- **12** Shape: one result record (`FysThY9J`)
- **17** Realistic models and example sites filled (`RbYATLge`)
- **25** One calculation path for all templates (`KKejDsvN`)
- **26** Load flow for every stage (`oXUbTB8R`)
- **76** Library: wrong and outdated values corrected (`xZdT9vfc`)
- **77** Library: gaps closed, quality visible (`xZdT9vfc`)
- **80** Concentrator: several users on one site, each with a goal (`63A2hNvd`)
- **82** Fuel on site and the next delivery count (`zD1vRTvW`)
- **83** Planned stops and restarts of process units count (`JjYn3nW2`)
- **84** A missed product costs its own price (`QD9oz9dA`)
- **85** The full year by default, for every template (`g7cgycg6`)
- **87** Needs made from arrivals, calls and counts (`DEjDwVqP`)
- **89** One default per parameter (`QD9oz9dA`)
- **92** Sites in the United States (`UiSoSBt6`)
- **93** The three ways in one place, and a test of every engine with each (`jyA22Skv`, not started)
- **94** Measure the three ways on every site in stages (`g7cgycg6`)
- **101** One check before a run: every engine in the one list (`jyA22Skv`, not started)

### Wait for work that is not live yet

- **12** Shape: one result record: 05, 10
- **14** Page frame: step list, header, mode switch, undo, lock: 13, 09
- **15** States as shared parts, small window and phone: 13
- **16** Every engine input has a screen; texts in one place: 13
- **18** Diagram and Map as two views of one site: 04, 07, 14, 17
- **19** Site plan and 3D, move units, change the site area: 18
- **20** The unit's card with its values and time series: 18, 09
- **21** Own 3D models, clear view, cables in the plan: 19, 29
- **22** Space of each unit shown and editable: 19, 06
- **23** Assistant: what page you are on, step and page list: 04, 14
- **24** Assistant: new panel with all 23 functions of today: 23
- **27** Remove the limits that stop large sites: 25
- **28** Study chain for every template: 25, 29
- **29** Reliability base: 03, 07, 08
- **30** Search: goal, prices and least cost for every site: 29, 25
- **31** The assistant sets the goal, starts and stops the run: 81, 23
- **32** What a stricter goal costs, on request: 81
- **33** Growth and the hardest year of each stage: 25, 30
- **34** Existing equipment: retire, replace, convert, overhaul: 25
- **35** Existing equipment on offer in the search: 34, 33
- **36** Any energy type, needed or produced, with its own goal: 25, 30
- **37** Scenarios that store only differences; compare more than two: 11, 12
- **38** Every year is solved for the investment case: 03, 33, 34
- **39** One money result, lifetime and investor view: 38
- **40** Site area as a soft limit in the optimisation: 06, 25, 34
- **41** Site area in the search and in the verdict: 40, 81
- **42** Start page: 14
- **43** Project pages: scenarios, versions, calculations, files, people: 14, 37
- **44** Settings, help, sign-in and desktop app: 14
- **45** Guided steps 1 to 3: place, years, site today: 20, 25, 34
- **46** Guided steps 4 and 5: needs, products, growth: 45, 33, 36
- **47** Guided step 6: one time series editor for both modes: 14, 08
- **48** Guided steps 7 and 8: what may be built, prices: 46, 40, 22
- **49** Import from a grid code, a workbook or a diagram: 45, 47
- **50** Guided steps 9 and 10: goal, outages, maintenance: 14, 29
- **51** Guided steps 11 to 13: technical limits, CO2, money: 50, 39
- **52** Guided step 14: check and calculate: 50, 81
- **53** Result page: answer, site and need: 20, 81, 12
- **54** All results: equipment and energy: 53
- **55** All results: reliability and failures: 53
- **56** All results: grid checks: 53
- **57** All results: money: 53, 39
- **58** Reports and the result workbook: 53, 37
- **59** Files for the grid operator: 56
- **60** Expert: diagram, tree and properties: 14, 20
- **61** Expert: inputs: 60, 47
- **62** Expert: goals, limits, CO2, money: 60, 51
- **63** Expert: studies and Calculate: 60, 52
- **64** Expert: results: 60, 53
- **65** Expert: planning to dynamics: 63
- **66** Explain this result, and how do I reach the goal?: 24, 31, 53
- **67** Start from a brief: 24, 49
- **68** A second look at the finished study: 58, 66
- **69** New template: Port with shore power and e-methanol: 27, 33, 34, 36
- **70** New template: Industrial plant: 27, 33, 34, 36
- **71** New template: Truck charging: 27, 33, 34, 36
- **72** Proof: every template from start to report in both modes: 48, 52, 58, 64, 39, 41
- **73** Proof: blank project, imported model, workbook, diagram, desktop: 72, 49
- **74** Proof: the whole job by chat only: 72, 66
- **75** Comparison with outside tools and published cases: 72
- **78** Library pages in the new design: 14, 76
- **79** The assistant in the library: 24, 78
- **81** Search: grid checks, strategy and one result for every site: 30, 80
- **82** Fuel on site and the next delivery count: #3324, #3352, #3594
- **86** Cooling that stops in a transfer: 02
- **88** Groups of loads, each with its own rule, switched off in order: 10, 25, 29
- **90** Electrolyser and synthesis as real machines: 25, 76
- **91** Wind and solar with battery, as a lender reads it: 25
- **95** Stage by stage: every yearly limit and goal works: 93, 03, 25
- **96** With a look ahead: limits, N-1 and running without the grid: 95
- **97** The reliability loop and the sizing loop follow the way: 95, 29
- **98** Load flow after a stage-by-stage plan: 26
- **99** The integrated design plans in each of the three ways: 30, 97
- **100** The result says how the years were planned, and no figure is missing: 93
- **102** An unusual value is confirmed before the run: 101
- **107** Calculate all: one check, one confirmation, every scenario: 105, 106, 101, 102
- **108** A scenario doesn't calculate again what its change can't reach: 28, 37, 107
- **109** Compare every scenario: table, charts, differences to the base, export: 12
- **111** The assistant makes, calculates and compares scenarios: 23, 24, 105, 107, 109
- **112** One design for several futures, as one model: check and prototype: 104, 25

### Need the owner

- **13** Shared parts: colours, type, rows, cards, tables, charts: the owner's yes to the new pages
- **17** Realistic models and example sites filled: the owner's yes to the new pages for the part on pages
- **76** Library: wrong and outdated values corrected: sees old and new values and the effect on the templates before anything goes live
- **77** Library: gaps closed, quality visible: same table as 76
- **85** The full year by default, for every template: decides with the figures if full year and real starts exclude each other; sees every moved result
- **89** One default per parameter: sees old and new values before part 2 goes live
- **94** Measure the three ways on every site in stages: picks the default way with the table
- **103** The page "Calculation settings", directly before Calculate: the owner's yes to the new pages
- **110** Pages: the scenario table, "also as scenario", calculate all: the owner's yes to the new pages
- **#3630**: yes to the pointer for a takeover in `AGENTS.md`
- **#3385**, **#3408**: tables with old and new figures before they land

### Overlapping or replaced pull requests

- [#3224](https://github.com/MLHaoChang/pypsa-eur/pull/3224): changes the same lines as #3606 (campus purchases)
- [#3231](https://github.com/MLHaoChang/pypsa-eur/pull/3231): before task 84 or folded into it
- [#3256](https://github.com/MLHaoChang/pypsa-eur/pull/3256): built on #3224
- [#3269](https://github.com/MLHaoChang/pypsa-eur/pull/3269): holds the withdrawn version 072d2cda of #3560
- [#3272](https://github.com/MLHaoChang/pypsa-eur/pull/3272): built on #3256
- [#3295](https://github.com/MLHaoChang/pypsa-eur/pull/3295): gets closed when its successor is open; its head contains a closed batch
- [#3317](https://github.com/MLHaoChang/pypsa-eur/pull/3317): base of "loops judge every stage" (claude/loops-judge-every-stage)
- [#3324](https://github.com/MLHaoChang/pypsa-eur/pull/3324): base of task 82
- [#3336](https://github.com/MLHaoChang/pypsa-eur/pull/3336): built on #3272
- [#3385](https://github.com/MLHaoChang/pypsa-eur/pull/3385): stays closed to landing; the new model is on claude/gensets-fail-to-start-wip
- [#3401](https://github.com/MLHaoChang/pypsa-eur/pull/3401): holds the withdrawn version 072d2cda of #3560
- [#3404](https://github.com/MLHaoChang/pypsa-eur/pull/3404): not this version; joined work is on claude/losses-in-outage-simulation-wip
- [#3416](https://github.com/MLHaoChang/pypsa-eur/pull/3416): base of 85 part 2 and 90
- [#3430](https://github.com/MLHaoChang/pypsa-eur/pull/3430): holds the withdrawn version 072d2cda of #3560
- [#3447](https://github.com/MLHaoChang/pypsa-eur/pull/3447): holds the withdrawn version 072d2cda of #3560
- [#3547](https://github.com/MLHaoChang/pypsa-eur/pull/3547): holds the withdrawn version 072d2cda of #3560
- [#3560](https://github.com/MLHaoChang/pypsa-eur/pull/3560): many PRs hold its withdrawn version: see the hand-written part of FILE-OWNERS.md
- [#3603](https://github.com/MLHaoChang/pypsa-eur/pull/3603): contained in #3609
- [#3606](https://github.com/MLHaoChang/pypsa-eur/pull/3606): changes the same lines as #3224 (campus purchases)
- [#3609](https://github.com/MLHaoChang/pypsa-eur/pull/3609): contains #3603
- [#3617](https://github.com/MLHaoChang/pypsa-eur/pull/3617): 5a (purchases) waits for #3224 #3383 #3606 #3336
- [#3618](https://github.com/MLHaoChang/pypsa-eur/pull/3618): the measuring script of all template tables; land it early
- [#3623](https://github.com/MLHaoChang/pypsa-eur/pull/3623): replaces #3616 and #3621, both closed: never merge their heads
- [#3632](https://github.com/MLHaoChang/pypsa-eur/pull/3632): built on #3615, which is built on #3601
