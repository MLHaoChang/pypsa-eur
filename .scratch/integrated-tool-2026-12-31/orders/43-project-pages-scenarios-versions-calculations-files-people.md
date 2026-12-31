# Project pages: scenarios, versions, calculations, files, people

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/ScenariosPanel.tsx` (1,528), `pages/CompareView.tsx` (3,683), `pages/scenarioBundle/`, `pages/SnapshotsPanel.tsx` (527), `components/SnapshotPicker.tsx`, `pages/SolveQueuePanel.tsx` (787), `pages/OverviewPanel.tsx`, `WorkspacePanel.tsx`, `pages/ImportExport.tsx` (374), `layout/ShareButton.tsx`, `AssignMembersDialog.tsx` (274), `components/AssistantActivity.tsx`, `activityWords.ts`, `components/runMonitor/`, hooks `useSolveQueue`, `useRunNotifications`.

**New in `pages/project/`, one page per row, reached from the header's project name**

| Page | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `Overview` | name, picture, template, state of the result, people, last change; rename, copy, delete, clear the model | H14, H08, A36 | `OverviewPanel.tsx`, `WorkspacePanel.tsx` |
| `Scenarios` | the tree from the Branch shape (task 11): what differs from the parent, result state per branch, conflicts (a unit deleted in the parent and changed here); branch, rename, delete with children, calculate all; "Three futures" as ready-made branches | H13, C58, C60 | `ScenariosPanel.tsx`, `pages/scenarioBundle/` |
| `Compare` | two or more branches or projects from their result records (task 12): figures side by side with the difference, units by year; an out-of-date or missing side gives no difference | G42, G67 | `CompareView.tsx` |
| `Versions` | stored versions: create, restore (says what is removed), delete, compare with now; the change log, and clearing it | H80, G70 | `SnapshotsPanel.tsx`, `SnapshotPicker.tsx` |
| `Calculations` | queue and history: running, waiting, done, failed with cause; abort, again, dismiss, clear; one job's log; progress, and "the assistant goes on afterwards" | D08, D10, H51, A81 (sweep cases) | `SolveQueuePanel.tsx`, `components/runMonitor/` |
| `Files` | project file, input workbook, network in other formats; import a raw network into the open project (asks first over unsaved work); the grid operator's files come with task 59 | H23, H24, G57, G64 | `ImportExport.tsx` |
| `People` | members as Editor or Viewer; who holds the edit lock | H25 | `ShareButton.tsx`, `AssignMembersDialog.tsx` |
| `Activity` | what runs and what waits for me, across my projects | H53 | the activity list of `AssistantActivity.tsx` |

H13's category and description of a scenario get two fields on `Scenarios` (they had no place).

**States:** one scenario only; a branch out of date because its parent changed; conflict; calculating some branches; compare with a side that has no result; nothing to restore; queue empty; a job of a project I cannot open (fixed label, no detail); view only on every page; lock held by another user; phone (read only: overview, scenarios, compare).

**Tests** (S2, S3, S4): branching saves the parent first and is refused if that fails; delete with children asks and names them; an out-of-date side gives no difference and an unavailable value is a mark, never 0; a failed future is shown, never ranked; restore says what is removed and focuses Cancel; a viewer cannot run, share or restore; only super-admins pause the queue; "interrupted" is not "stopped by you"; an import over unsaved work asks first; every function of today's project menus is on exactly one of these pages (a test over `functions.tsv`, step "Project" and "Scenarios").

**Pictures:** each page in Guided and Expert (same pages, Expert sizes), light and dark; tree with five branches and one conflict; compare of three; each state.

**Slices:** (1) `Overview`, `People`, `Activity`, about 1,200 (Security: access rights); (2) `Versions`, `Files`, about 1,300 (Security: import, export); (3) `Calculations`; deletes `SolveQueuePanel.tsx`, about 1,300; (4) `Scenarios` on the Branch shape; deletes `ScenariosPanel.tsx`, about 1,500; (5) `Compare` on result records; deletes `CompareView.tsx`, about 1,500 in two parts if needed (figures, then units by year).

**Waits for:** task 14; slices 4 and 5 for task 37 (branches that store differences) and task 12. Slices 1 to 3 can start right after the frame.

**Depends on the owner's approval of the redrawn pages:** the look of the scenario tree and of compare, and whether the project pages are tabs or a list at the side. The page list and each function's page do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** Scenarios, PriceScenarios. One page per project with tabs Scenarios, Versions, Calculations, Reports, Files, People; scenario table with Compare, Scenario, What is different, State, Investment, Without supply, "Open", "Copy"; ready-made sets "Add: Three futures", "Add: With and without a CO2 goal", "Add: Growth to 80 or 100"; "Compared" table below. No red button.
