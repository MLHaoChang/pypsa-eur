# Page frame: step list, header, mode switch, undo, lock

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `App.tsx` (872 lines, shell and docks), `layout/AppHeader.tsx` (1,464: save, undo, lock reason, Run, solve status, mode switch, search), `layout/Sidebar.tsx` (1,521: sections, autosave, open and reload, drag palette), `layout/TopBar.tsx`, `layout/ProjectTabs.tsx` (438), `layout/flowSections.ts`, `flowNavigation.ts` (747), `panelMeta.ts`, `dockAutoCollapse.ts`, `components/CommandPalette.tsx` (795), `ShortcutsHelp.tsx`, `LockBanner.tsx`, `StatusBar.tsx`, `store/uiStore.ts` (mode, theme, density, lock, autosave), `utils/lockState.ts`. Server: `routers/projects.py` (lock, heartbeat, save), `routers/network.py` (`/undo`, `/undo/info`).

**New in `frame/`**

| Part | Props and data | Replaces, deleted in the same slice |
|---|---|---|
| `Frame` | mode, the open project and scenario, children; sets the Guided or Expert size attribute; one `main` landmark, one h1, skip link first | the layout part of `App.tsx`, `TopBar.tsx` |
| `steps.ts` | the one list of steps and pages: id, name, group, mode, the old panel it leads to until its page is rebuilt (task 23 extends this list for the assistant, it never gets a second one) | `flowSections.ts`, `panelMeta.ts` |
| `StepList` | steps with state from the server: looked at, "n assumed", fault; finished groups folded; one button with the current step's name where it does not fit (PROGRESS-1) | the section part of `Sidebar.tsx`, `layout/sidebar/` |
| `Header` | project and scenario (opens the project pages), saved state (opens the versions), assistant, Guided or Expert | the chrome of `AppHeader.tsx`, `ProjectTabs.tsx` |
| `useSave`, `SavedState` | saved, unsaved, saving, refused with the server's sentence, interrupted (A84), autosave every 5 minutes (H10), "stored results are removed: save anyway or save as" (G69) | the save and autosave code in `AppHeader.tsx` and `Sidebar.tsx` |
| `UndoButton` | the stored undo of task 09: label of the last step, whether it can be undone, what cannot be undone (said before it is done); the assistant uses the same call | the undo code and toast in `AppHeader.tsx` |
| `EditLock` | holder, reason (other user, calculation running, view-only member), from `utils/lockState.ts` unchanged | `LockBanner.tsx` |
| `Search` | commands, projects, parameters, steps from `steps.ts` (H75) | `CommandPalette.tsx` |
| `Shortcuts` | one table of keys, shown by `?` (N13) | `ShortcutsHelp.tsx` |
| `AssistantPlace` | a reserved column that never covers values; holds today's `ChatPanel` unchanged until task 24 | the dock part of `App.tsx`, `dockAutoCollapse.ts` |

**Stays until its own task:** the Run button, run gate, solve status and Abort of `AppHeader.tsx` move unchanged into `layout/RunControls.tsx` (a move, no rewrite) and are replaced by tasks 52 and 63. The drag palette of `Sidebar.tsx` moves unchanged into `layout/Palette.tsx` and is replaced by task 18. `flowNavigation.ts` (fix links and Back) keeps working on `steps.ts` and is replaced page by page.

**States:** saved, unsaved, saving, save refused, save interrupted; nothing to undo, undone, cannot be undone; locked by another user, locked while calculating, view only; project in this tab differs from the server's (banner with Reload or Switch); small window (step list as one button); no key for the assistant (its place says so, everything else works).

**Tests** (each guarantee of today's frame tests, see `../tests-replaced.md` rows F1 to F12): a second user on the same project sees who holds it and can change nothing; a refused or interrupted save leaves "unsaved" and says why at every click; a save that would remove stored results asks first; autosave does not run during a calculation or on a project mismatch; undo names the step and refreshes what depends on it; switching Guided and Expert keeps the place and changes no value; the step list equals `steps.ts` in both modes; one landmark, one h1, skip link; Escape in the assistant's field closes nothing; every shortcut in the table works and none fires while typing. One browser test with two signed-in users.

**Pictures:** frame with an old page inside, Guided and Expert, light and dark; each state above; 1024 × 700 with the folded step list.

**Slices:** (1) `Frame`, `steps.ts`, `StepList`, `AssistantPlace`, with the two moves, about 1,500; (2) `Header`, `useSave`, `SavedState`, `EditLock`, about 1,400; (3) `UndoButton` on task 09's undo, about 600; (4) `Search`, `Shortcuts`, mode and theme switch, about 1,300. Slices 1, 2 and 4 need only task 13's slice 1; slice 3 waits for task 09.

**Open question (sent to the coordinator):** H76 names a density switch; the new rules give the size by mode.

**Where each function goes:** `useSave`, `SavedState`: H09, H10, G69, A84. `UndoButton`: A35, G68. `EditLock`: H12. `Search`: H75. `Shortcuts`: N13. Mode and theme switch: H76. `StepList`: H79.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** all pages. Header: logo, project name with the scenario as a link, the save state ("Saved", "View only"), then "Library", "Settings", the "Assistant" button (absent while the panel is open) and the Guided / Expert switch. The start page and the project list show the logo only. The step list has three groups: Your site (8 steps), Your goals (5), Calculate (Check); a finished group reads "done"; a step shows "N assumed". On the site step with a card open, on the result and on every page outside the steps (Monthly values, Fill from a file, library, scenarios, settings) the list is replaced by one button "All steps"; the order's folded list at 1024 px is the same part. Guided input steps end with "Back" left and the red "Next: <step>" right; no footer. The status bar exists in Expert only (order 60).
