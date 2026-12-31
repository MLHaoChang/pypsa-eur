# Page orders: what holds for every C and D task

Page lead, 31 December 2026. Read on master afd1f0c6. Each task has its order in `orders/<NN>-<name>.md`; this file holds what they share. Where a task's order and this file differ, the task's order holds. No page code is written before the owner has approved the redrawn design pages.

## Where new code goes (paths under `pypsa-gui/frontend/src/`)

| Folder | Holds | Owner |
|---|---|---|
| `ui/` | shared parts: rows, cards, figures, tables, charts, buttons, fields, status words, states | task 13, 15 |
| `frame/` | page frame: header, step list, mode switch, save, undo, lock, search, shortcuts, assistant's place | task 14 |
| `texts/` | every text of a new page, and the list of fields with the engine input each one shows | task 16 |
| `views/` | Diagram, Map, Site plan, 3D, the view switch, the year slider, the unit's card | tasks 18 to 22 |
| `index.css` | all tokens | task 13; later changes go through the page lead |

A page imports from `ui/`, `frame/`, `texts/` and `views/`; none of these imports from `pages/` or `layout/`. Pure logic of today (`utils/`, `api/`, `hooks/`, stores, `site3d/` geometry) is reused, not written again.

## Rules for every page PR

1. **Replace in the same PR.** The order names the old files. They and their tests are deleted in the PR that brings the new part; the PR lists each deleted test with the new test that proves the same (see `tests-replaced.md`). A guarantee without a new test is NOT OK.
2. **Slices of about 1,500 added lines** (tests included, deleted lines and generated files not counted). Each slice leaves master usable from start to report in both modes; a new page may lead to an old one, never stand beside it.
3. **A page computes nothing.** Values, verdicts, counts of assumed values and "out of date" come from the shapes (tasks 04 to 12) through `api/`. A page that needs a figure the shape lacks asks the planning lead for it.
4. **No colour, size or text of its own.** Tokens from `index.css`, texts from `texts/`; the guards of task 13 and 16 fail otherwise.
5. **States.** Every page shows each state of task 15 that can occur on it, with the shared part, and has one test per state.
6. **Never hidden** (design-rules): missed goal, wrong or missing input, out of date, failed check, number of assumed values. One test per page for each that can occur.
7. **Read-only.** With a view-only member, a held edit lock or a running calculation, no control that changes a value works, and the reason is shown. One test per page.
8. **Assistant** (plan rule 8): the page's entry in the step and page list, its read tool, its change card with read-back and one chat test come in the same PR.
9. **Pictures in the PR:** Guided and Expert, light and dark, 1440 × 900 and 1024 × 700; phone 390 × 844 where the page can be read on a phone; each state of rule 5; words and controls in view counted before and after. Real mouse and keyboard in a browser test wherever something is dragged.
10. **Tests to run before "ready":** the page's own, `theme.contrast`, the colour, text and copy guards, `exportsSayOutOfDate.guard`, the input test of task 16, and the source scanners the merge lead names in NEWS.
11. **Security** (hand-over rule 6 of `who.md`): a slice that adds or changes a route, an upload or import, an export, a stored file or access rights names Security as a reader. Of the orders so far: task 14 slice 2 (save, lock), task 16 slice 1 (the server's input list), task 19 slices 4 and 5 (imports, export), task 20 slice 2 if the save call changes.
12. **Guided and Expert are one set of fields.** A step page and its Expert area draw the same fields of `texts/fields.ts` with the same `ui/` parts; only size and arrangement differ. A Guided slice that deletes an old page which Expert still uses brings, in the same slice, the same fields under their node of the Expert tree as a plain list, so Expert never loses a function. The Expert tasks (60 to 64) then arrange the workbench; they add no field and no second store.

## Old parts that live on until their last user is replaced

Task 13 adds `ui/oldParts.test.ts`: a list of today's shared parts (`components/Kpi.tsx`, `EmptyState.tsx`, `Skeleton.tsx`, `Dialog.tsx`, `ProvenanceChip.tsx`, `StatusBar.tsx`, `CardMeta.tsx`, `layout/properties/cardKit.tsx`, `pages/hubDesign/shared/`) with the number of files that still import each. The number may only fall; the PR that brings it to zero deletes the part.
