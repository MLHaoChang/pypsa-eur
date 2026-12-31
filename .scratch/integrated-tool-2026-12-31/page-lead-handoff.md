# Page lead: hand-off (31 December 2026, 03:05Z)

The first page lead session (session_01G7qCukjWa3i1XamkhvujRi) stops at the 300k context limit. Branch `claude/page-lead-orders`, which holds `claude/merge-batches-list` as of 03:00Z plus the files below. No page code was written; no PR is open.

## Done

- `functions.tsv` compared with master afd1f0c6 (in the plan; note `../one-template-2026-12-30/functions-compare-2026-12-31.md`).
- `page-orders.md`: folders (`ui/`, `frame/`, `texts/`, `views/`), 12 rules for every page PR, old parts counted down.
- `tests-replaced.md` (ids F, V, S, G, R, A that the orders cite) and `tests-today/` (file-by-file lists, read by titles, not run).
- `orders/`: 13, 14, 15, 16, 18, 19, 20, 23, 24, 42, 43, 45, 46, 47, 48, 50, 51, 52, 53, 60, 61, 62, 63, 64. Each names every function of its task (checked by script) and ends with what depends on the owner's approval of the redrawn pages.

## Not done: the last group the coordinator asked for

Orders for 54 to 59, 49, 65, 21, 22 and 44, in the same form (header as the coordinator's script writes it: `# <task title>`, then `## Order (page lead, …; shared rules in ../page-orders.md)`; parts table with props and data, functions, what is replaced and deleted per slice; states; tests with ids of `tests-replaced.md`; pictures; slices of about 1,500 added lines; waits for; depends on the owner's approval). Facts already gathered for them:

- **54 to 57** build the result parts per group from the result record (task 12); order 64 only arranges them in Expert and lists which function belongs to which group. Files today: `pages/results/` (120 files; `Dispatch.tsx` 3,788, `CapacityExpansion.tsx` 2,072, `shared.tsx` 1,746, `LoadFlow.tsx` 1,637, `Economics.tsx` 1,481, `EhReferenceDesignPanel.tsx` 2,671, `McPanel.tsx`, `LoopPanel.tsx`, `FmeaTab.tsx`), `pages/results/investment/` (46 tests), `components/gridReadiness/GridReadinessScorecard.tsx`, `pages/Campus*Section.tsx` result parts, `pages/decision/` result pages. Rule 12: each slice that deletes a tab brings its Expert placement. Guards to move: `chartStandard`, `timeAxis` (onto `ui/ChartFrame`), the word parity tests inside `BillTab` and `ContractsRevenueTab`. Never-hidden notes N17, N19, N20, N22, N23 belong to 55; N12 to 56; N10 to 57.
- **58:** `pages/ReportsPanel.tsx`, `pages/reports/` (14 files: `ReportViewer` 501, `GenerateReportDialog` 409, `MappingPlanEditor` 407, `SectionCard`, `SectionComments`, `RoundTripPanel`, `VersionDiffView`, `TemplatePicker`), `pages/hubDesign/DownloadReport.tsx`, `pages/results/ExportsTab.tsx`, `layout/sidebar/ResultsWorkbookPicker`; guard `exportsSayOutOfDate.guard`; test row R9, R10. Workbook with scenarios waits for task 37.
- **59:** `pages/results/SpecialistPacketTab.tsx`, `EquipmentScheduleTab.tsx`, `GridStudyTabs.tsx`, `pages/CampusModelAssignment.tsx`, the PSS/E and PowerFactory parts of the `Campus*` sections, `components/studyChain/` downloads; place: Project, Files (task 43 `Files` page); Security and GridSpine read; F53 (freeze per deliverable) needs its place.
- **49:** IMPORT-1; no function list of its own; the entries are in orders 42 (`FromFile`), 45 (step 3 imports) and 51 (grid code). Files today: `components/workbook/`, `components/EquipmentTableImport.tsx`, `ImportGeometryDialog.tsx`, `pages/CampusGridCodeSection.tsx`. One shared part "values found, with their place in the file, to confirm"; Security reads.
- **65:** `pages/GridspinePanel.tsx` (1,238); Expert only; today's results the same before and after; F65 (edit the source of a changed value) needs its place.
- **21:** GLB upload with limits (Security), clear view, cable routes in the plan, loadings in the picture; builds on `views/Scene` of order 19 and `RouteDraw` of order 18; `site3d/heroLoader.tsx`, `heroes.ts`, `sceneExport.ts`.
- **22:** N01, N02; `site3d/footprints.ts`, `fit.ts`, `assetLibrary.ts`; group "Space" of the card (order 20); the area inputs appear only with task 40.
- **44:** `pages/LocalSettings.tsx`, `AccountPage.tsx`, `pages/admin/` (8 files), `pages/auth/` (5), `auth/` (12), `components/AssistantModelSettings.tsx` (902), `McpServerSettings.tsx`, `components/memory/`, `catalogue/GuideDrawer.tsx` and the guide files, `components/GuidedTour.tsx`; test row S5; Security reads; the library part waits (LIBRARY-DESIGN-1).

## Open

- Owner question on the density switch (H76) is with the coordinator, to go with the design pages.
- 78 and 79 wait until the library pages are drawn.
- After the owner has seen the pages: adjust every order's "Depends on the owner's approval" part.
- Read of today's code: master afd1f0c6, by file listings and sizes; line counts per slice are estimates.
