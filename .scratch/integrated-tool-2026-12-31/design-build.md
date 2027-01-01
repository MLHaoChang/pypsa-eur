# Building the approved design: waves, owners, files

This file sets who builds which page and in which order (coordinator, 31 December 2026).

31 December 2026. Base: DESIGN-APPROVED-1 (95 pages), `page-orders.md`, `orders/`. This file wins over the orders for steps, builders and folders; the approved page wins for look and words.

## Rules for all

1. **New pages stand in new folders behind one switch that is off.** The orders' rule "replace and delete in the same PR" no longer holds: builders delete nothing. They name the old file and where each guarantee is proven now.
2. **A page goes live only when** its function list (`functions.tsv` ids, each with its control) is complete, its tests are green, and UX has approved it against its pictures.
3. **One owner for the joints: the foundation session (Claude).** `ui/contracts`, all index files (`ui/`, `texts/`, `fields`), `index.css`, `frame/`, `routes.tsx`, `App.tsx`, generated types, the switch. A builder hands over a folder; the foundation connects it.
4. **Words:** each page has its own `texts/pages/<page>.ts`, each part its own `texts/parts/<part>.ts`; the index is the foundation's. `texts/fields.ts` becomes one file per step under `texts/fields/`, owned by that step's builder.
5. **Routes on the server:** builders write modules; one Claude builder connects them in `main.py` (Security reads).
6. **Reviews are Claude's, always:** GK app, second pass, UX (Design check). Plus: GK A2 for engine figures and their words, GK GridSpine for grid pages, Finance for money, Security for uploads, exports, routes and rights.
7. **A Codex PR** has at most about 1,100 lines with tests; an order's slice of 1,500 becomes two packages. "Waits for a shape" is unchanged: reading parts can be built on the typed props first.

## Which orders changed (12 Guided steps instead of 14)

| Approved step | From | Change |
|---|---|---|
| 1 Place | 45 slice 1 | unchanged |
| 2 Years and load | 45 slice 2, 46 | **merged:** years, needs, products and growth on one page; task 45 loses "Years" to 46 |
| 3 Site and grid connection | 45 slices 3, 4 | with busbars and three ways to set up the network |
| 4 Hour by hour | 47 | also "what must stay on", time blocks, file recognised |
| 5, 6 What may be built; Prices | 48 | unchanged; curves over the years in both |
| 7, 8 Reliability; Outages | 50 | unchanged |
| 9, 10, 11 Limits, CO2, Money | 51 | unchanged |
| 12 Check | 52 slices 1 to 3, 102 | one check for all engines; unusual values confirmed once |
| Calculation settings | 103 | replaces 52 slice 4 and the solver part of 63 |
| Scenarios | 43 slice 4, 110 | **merged** into one page; Compare (43 slice 5) shows 109's table on it |
| Expert "Years and load" | 61 | one page instead of Years and Needs |
| Expert Results > Explorer | 64 | new, picture 68 |

No longer drawn as own pages, but still functions that need a place: project overview (now "More" on the card and the tab Files), activity, "Do I need a battery?", sign-in.

## Waves

Folders under `pypsa-gui/frontend/src/`. "+" names extra reviewers.

### Wave 1: starts now, or when `design-contracts.md` is there

| Task | Builder | Owns | Waits for |
|---|---|---|---|
| 13 slices 1, 2; 14; 16 | Claude (foundation) | `ui/` basics, `frame/`, `texts/` index, `index.css` | nothing. Contracts file first |
| 13 slice 3 | CODEX-B, CX-048 | `ui/table/` | contracts |
| 13 slice 4 | CODEX-B, CX-049 to 051 | `ui/charts/frame/`, `years/`, `time/` | contracts; 051 also CX-040 |
| 78 server part | CODEX-C, CX-052 | `services/library/shelves.py` | nothing. +Security |
| 42 server part | CODEX-C, CX-053 | `services/project_cards.py` | nothing. +GK A2 |
| 78 slice 1 | CODEX-C, CX-054 | `pages/library/home/`, `shelf/`, `api.ts` | contracts, parts of 13 |
| 58 list, new report | CODEX-C, CX-055 | `pages/project/reports/list/`, `new/` | contracts, parts of 13 |
| 42 slice 1 | CODEX-B, CX-056 | `pages/start/projects/` | contracts, parts of 13 |
| 17 | Claude (Views) | models and pictures | under way |
| 109 | CODEX-C, CX-014 | `services/compare/many.py` | under way; chart data next |

### Wave 2: when the basic parts and the frame are pushed

| Task | Builder | Owns | Waits for |
|---|---|---|---|
| 15 | CODEX-B | `ui/states/` | contracts |
| 18, 20 | Claude (Views) | `views/`, `views/card/` | 14, 04 |
| 23 | Claude (Assistant) | `assistant/`, step list in the harness | 14 slice 1. +Security |
| 42 rest | CODEX-B | `pages/start/new/` | 49's `FoundValues` for imports. +Security |
| 43 with 110 | CODEX-B | `pages/project/` tabs and its folders, except `reports/` and `operator/` | 11, 12, 105, 107, 109. +Security |
| 44 | CODEX-C | `pages/settings/`, `pages/signin/` | Security reads each package before it is offered |
| 45 step 1; 46 (step 2) | CODEX-B | `pages/guided/place/`, `years-load/` | 05, 10; growth 33 |
| 47 (step 4) | CODEX-B | `series/`, `pages/guided/hours/` | CX-051, 08 |
| 49 | CODEX-C | `imports/` | 16. +Security |
| 78 slices 2 to 5 | CODEX-C | `pages/library/entry/`, `years/`, `compare/`, `quality/`, `add/` | CX-050, 76. +Security |
| 103 | CODEX-A | `pages/settings-calculation/` | 93, 94. +GK A2 |

### Wave 3: Guided complete, results

| Task | Builder | Owns | Waits for |
|---|---|---|---|
| 45 step 3 | Claude (Views) | `pages/guided/site/` | 18, 20, 34 |
| 19, 21, 22 | Claude (Views) | `views/` plan, 3D, space | 18, 06, 09. +Security for own models |
| 24 | Claude (Assistant) | `assistant/` panel | 23. +Security |
| 48 (steps 5, 6) | CODEX-C | `pages/guided/build/`, `prices/` | 46, 22, 34. +Finance, Security |
| 50 (steps 7, 8) | CODEX-B | `pages/guided/reliability/`, `outages/` | 10, 29. +GK A2 |
| 51 (steps 9 to 11) | Claude | `pages/guided/limits/`, `co2/`, `money/` | 39. +GridSpine, Finance, Security |
| 52 (step 12) | Claude | `pages/guided/check/`, Calculate | 101, 102, 81. +GK A2 |
| 53 | Claude | `pages/result/shell/`, `answer/` | 12, 19. +GK A2 |
| 54 | CODEX-B | `pages/result/energy/` | 53 shell. +GK A2 |
| 55 | CODEX-A | `pages/result/reliability/` | 53 shell, 29. +GK A2 |
| 56 | CODEX-A | `pages/result/grid/` | 53 shell, 26. +GridSpine, Security |
| 57 | CODEX-A | `pages/result/money/` | 53 shell, 39. +Finance |
| 58 rest | CODEX-C | `pages/project/reports/view/`, `versions/` | 53, 12. +Security |

### Wave 4: Expert, rest, switch-over

| Task | Builder | Owns | Waits for |
|---|---|---|---|
| 60 | Claude (Views) | `pages/expert/shell/`, `network/` | 18, 20, CX-048 |
| 61 | CODEX-B | `pages/expert/inputs/` | 60 and the Guided step of each node |
| 62 | Claude | `pages/expert/limits/` | 60, 50, 51 |
| 63 | CODEX-A | `pages/expert/studies/` | 60, 52, 103. +GK A2, GridSpine |
| 64 | Claude | `pages/expert/results/` and Explorer | 60, 53 to 57 |
| 65 | CODEX-A | `pages/expert/dynamics/` | 63. +GridSpine, Security |
| 59 | CODEX-C | `pages/project/operator/` | 56, 43. +GridSpine, Security |
| 79 | Claude (Assistant) | assistant in the library | 24, 78. +Security |
| Switch-over | Claude | the switch, removal of old pages and their tests, step by step | every page's list complete, UX yes |

## Count

29 page tasks (42 to 65, 78, 79, 103, 109, 110): CODEX-A 6 (55, 56, 57, 63, 65, 103), CODEX-B 8 (42, 43, 110, 46, 47, 50, 54, 61), CODEX-C 6 (44, 48, 49, 58, 59, 78) plus 109, Claude 7 (51, 52, 53, 60, 62, 64, 79); 45 is shared. So 21 of 29 are with Codex. Of the 12 foundation tasks 13 to 24, Codex has 15 and half of 13.

**The narrow place is review, not building:** at most four Codex packages wait for reviewers at once. If the queue is longer than a day, no new page package starts.

## Next packages

As soon as wave 1's parts are pushed: 15 (B), start page part 2 (B), place (B), project tabs with versions and people (B), library entry (C), `FoundValues` (C), sign-in (C, after Security), calculation settings (A).

## Project cards (CX-053, #3689): for the first page that uses them

GK app, 31 December 15:50Z: ask only for about 20 cards on the screen at a time; ask again first for those that were not read (the order is fixed, so otherwise the last ones never come); measure again with real projects (a stored design may have 300 KB, the test projects 31 KB); only if it is still slow, read the shared rules once per call. Security's notes for the later route stand in its OK comment on #3689.

## Conditions for whoever connects these Codex modules (GK A2, GK app, 31 December)

- **#3705, time series (CX-044):** pass `stepHours` for steps longer than an hour. A leap year that lacks only 29 February: "Full year 2028 without 29 February (8,760 of 8,784 hours)", with a plain verdict, not a preview (GK A2's recommendation; UX confirms in the PR that uses it). No plain "Reached" while the weights are wrong (`time_step_weights_miscounted`).
- **#3708, hardest year (CX-021, issue 33):** give each unit as its own quantity, never the total MW: two gensets of 20 MW replaced by one of 40 MW would otherwise drop the harder year. Three more conditions are in GK A2's comment on #3708.
- **#3689, project cards (CX-053):** a run that the user stopped isn't "failed".
- **#3712, value over years (CX-050):** hand in `step` for small values (without it 0.35 can become 0), and give the chart a `key` when the page switches the series. "Later" points of all reviewers are on the PRs #3709, #3710, #3712.
- **#3713, library start page (CX-054):** whoever connects it changes `scope` with the user and the organisation.
- **#3710, data table (CX-048):** the table hands over the text as typed ("12,5"); every page that stores it reads it with `parseEnteredNumber`.
- **#3709, chart frame (CX-049):** the table of the chart cuts numbers to six digits (1,234,567 reads 1,234,570). Show the full figure before a page with money uses it.
- **#3717, shared states (CX-057):** before a page uses them: unknown progress must not look like 0 %; the stop button says "inputs and the last result stay" (page 49); "The diagram and tables are available" shows only together with "Open diagram".
- **#3712, values over the years (CX-050):** give the chart a `key` for each series; without it a refused number from one load can be saved to the next.
- **#3670, goals and stages (CX-003), for task 103:** its table says "works" for sizing a site in stages, but the app starts sizing with the reduced year and refuses it. The page says "refuses" there until the app starts with the full year.
- **#3721, library values over the years (CX-104):** ranges that the pack marks "assumed" lose that word in the answer and read as the range of the study. Hand the mark on before a page (CX-105) shows it.

### Conditions for the pull request that first calls the price path reader (#3728, CX-109; Finance, 31 December)
- The path is stated as constant money (its money year named).
- The yearly cash flows of the investment case take the yearly values, not the mean.
- No escalation rate of its own comes on top of a path.
- A path whose low value is above its high value is refused.
- GK A2: where the optimisation discounts within a stage, weight the stage's yearly prices with the same factors, not the plain mean (at 7 %: 33.73 instead of 34).

### Condition before anything calls the file scanner (#3719, CX-031; second pass, 31 December)
- An equipment name of the project with an invisible character ("PV ☀️") must not make the scanner refuse every file: clean the project's own names the same way as the file's text. One test.

### From the design review of #3699 and #3670 (31 December), for the page that shows them
- #3699: "periods" instead of "stages"; a reason beside the heading when it is only "Total cost (€)".
- #3670: before the table of planning methods is shown, "sizing" must not read "works" while the app refuses staged sites (task 103).

### Condition for connecting the Library page (#3713 with #3730, CX-106; second pass, 31 December)
- The search answers in pages of 50; the Library page reads once and would show 50 of 149 entries. It reads all pages, or the route gets a filter by shelf. One test with more than 50 entries.

### Condition for the PR that mounts #3730's routes (library search, CX-106)
- Security's three conditions stand in its verdict on #3730 @68b6a104.

### Conditions for connecting the values over the years (#3721 before or with #3722; 31 December)
- Before "Use" is connected: points 1 to 4 of the second pass's comment on #3722 @168e13f6 (first: "Use" hands over unit, money year and quantity with the value).
- UX, later: a visible line under the source, "Assumed value: the source does not give this figure."
- GK app on #3722, before "Use" is connected: a slip in the start year (202 for 2025) gives 75 billion EUR/MW; own numbers need a sensible range of years and a way back.

### Design review of the values by region (#3725), for the PR that connects it
- "Assumed range" in words; equipment and grid connection once per region; no equipment line where the source gives only a code ("TR_132_33_20").

### For CX-058, which uses "create only" (#3731, CX-114; GK app, 31 December)
- When the first save fails after the name was reserved (disk full), the empty entry is removed again, or the page offers to open or delete it; the next try must not say "taken" because of it.

### Before the page for reading a report is switched on (#3738, CX-111; UX, 31 December)
- The note that pictures can be newer than the version stands under each picture of an older version and beside the Word and PDF buttons (wording in the UX comment). Better later: pictures kept per version.
- The version comparison (`diff_versions`, server) says "Unchanged" when only the words of a table were revised; repair with a test before the page is switched on (second pass on #3738).

### Before the Library pages are switched on: the assistant reads the library (31 December)
- One read tool for list, search and "fits this site" (issue `.scratch/library-pages/issues/01-the-assistant-reads-the-library.md`, comes with #3733). Package for CODEX-C, `harness/` one builder at a time.
- The entry page (#3720) and the comparison (#3737) must find entries beyond the first 50 of the list (UX on #3733); in work with CODEX-C, tested with an entry on the second page.

### For the pull request that runs scenarios side by side (after #3672 and #3734; GK A2, 31 December)
- Pass `helper_bytes` of about 0.5 GB for full-year runs of the mining concentrator; the default 0.4 GB fits ammonia only.
- 0.4 GB a helper is too low in general (#3673 measured 0.49 GB; second pass on #3734): count 0.5 GB.
- Helper processes stay when the app itself is killed, on master too: they end by themselves when their parent is gone.
- A run with a share of 1 stops only after the solve at hand; say so where the run is stopped.
- Each run enters `given(...)` in its own thread, with a test.

- **#3670's table, before a page or the assistant shows it** (GK A2, 1 January): the rows campus and short_circuit say "Choose the period when transformers or cables have build years", but the app offers no such choice. Say instead: "This check uses the transformers and cables in service in each year."

- **Owner of the joints since 1 January 2027: CODEX-B** (`ui/contracts.ts`, the index files, `index.css`, `frame/`, `App.tsx`, the switch), in place of the closed foundation session in rule 3. Its note: `.scratch/handover/work/Qz9F9YXk.md`. The undo button needs a small server PR first: `undo/info` says the last step in words.

- **#3705, before a page uses it** (second pass, 1 January): 365 days from mid-month, or two whole years, read "Preview … (8,760 of 8,760 hours)". Say "A full year's length, 15 March to 14 March" or "Two full years" instead of "Preview".

### For the pull request that mounts the start pages (#3753 CX-058, #3755 CX-056; GK app, 1 January)

- "Delete all" also removes a scenario that was added after the question was drawn, without naming it. Today's page does the same. It needs a small server change: the request names the scenarios the user was shown, and the server refuses when there are more.
- The "Later" points about `onOpened`, slow creates and undo steps are on #3753; the rest are on #3755. Read both before mounting.
- "Save it as a project first" (a network from a file, #3753): the first save checks the name and writes in two steps, so two clients can claim the same name at once. Today's app has the same gap. Before the page is switched on, the save route gets a create-only option (one step, 409 when the name is taken, as #3731 does for the empty project). Package for CODEX-C; Security reads it.
