# Guided steps 1 to 3: place, years, site today

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/hubDesign/HubDesignPanel.tsx`, `StepRail.tsx`, `SectionView.tsx`, `SectionSummary.tsx`, `SectionHoldings.tsx`, `chapters.ts`, `flow.ts`, `hubDesignStore.ts`, `useHubData.ts`, `cards/SiteCard.tsx` (403), `SiteLocationFields.tsx`, `SiteThumbnailCard.tsx`, `siteLocation.ts`, `hooks/useSiteLocationGate.ts`, `pages/ModelHorizon.tsx` (1,051) with `modelHorizon/` (8 files) and `modelHorizonModel.ts`, `components/timeBase/`, `components/EquipmentTableImport.tsx`, `ImportGeometryDialog.tsx`, the grid-connection fields of `components/gridReadiness/` and `pages/CampusFileForm.tsx`.

Each step is one page under `pages/guided/`, drawn with `ui/` parts from the fields of `texts/fields.ts` (task 16): one question as heading, the four or five values that matter in view, the rest in closed rows whose summary names the main value and "n assumed". A value shows its source mark; the step list shows "looked at" and "n assumed". The Expert side of the same fields is tasks 60 to 62.

| Step | Heading | In view | Closed rows | Functions | Replaces, deleted in the same slice |
|---|---|---|---|---|---|
| 1 Place | "Where is your site?" | map with address search, the place, "Example site, change it" where the template brings one | coordinates, weather source and year, grid code of the place | A54, B41, F05 | `SiteLocationFields.tsx`, `siteLocation.ts`, `useSiteLocationGate.ts` |
| 2 Years | "Which years do you plan?" | first year, last year, expansion years as a list to add and remove (Years shape, task 05) | time step and study window, weather year per stage, sample weeks, weights, discounting of the years; "judged fairly?" check | B01 to B07, B09, B10, B11, B46 | `ModelHorizon.tsx`, `pages/modelHorizon/`, `components/timeBase/` |
| 3 Site today | "What is on your site?" | asked once: template, own diagram, build it myself; then one row above the large picture with the four views (tasks 18, 19), add, undo, "Show"; a unit's values only on its card (task 20) | busbars; "old and new"; grid connection today (agreed power, voltage, short-circuit power, X/R, owner, year it can be enlarged); site type; boundary; existing units with year built, condition and end of life | A01, A02, A03, A13, A15, A22, A23, A24, A34, A53, A76, C56, E01, F04, N06, N15 | `cards/SiteCard.tsx`, `SiteThumbnailCard.tsx`, `SectionView.tsx` for the site |
| 3, imports | - | "from a list" and "from a datasheet" on the add menu; "from a picture of a diagram" at the first question; every value found is shown with its place in the file and confirmed before use (the import itself: task 49) | - | A69, A70, H59 | `EquipmentTableImport.tsx` |

The page shell (`GuidedStep`: heading, body, the one red "Next", back) and the store of "looked at" come with step 1 and are used by tasks 46 to 52.

**States:** no place yet (steps that need it say so, Calculate is not blocked by an example place); no map service (place by coordinates); one stage or several; a year list that would run over 24 hours (announced); empty site with "add the equipment"; a unit outside every period (N15); Expert changes that Guided cannot show (listed, calculated with); view only; out-of-date result after a change here.

**Tests** (G1, G2, G6): a site is built from nothing without leaving Guided (browser test: place, three years, busbar, transformer, load, battery, connect); the step reads from the project, never a form default; only values the user set are sent, the rest read "Template" or "Assumed"; a bad value is refused on its own field in the field's words; a step is "looked at" only after it was opened, and an unreadable state shows no tick; changing any input here marks the result out of date; switching to Expert and back keeps the step and changes no value; existing projects open unchanged.

**Pictures:** each step in view and with every row open, three templates, light and dark; step 3 in each of the four views; each state; 1024 × 700.

**Slices:** (1) `GuidedStep` shell, "looked at" store, step 1; deletes the location fields, about 1,200; (2) step 2; deletes `ModelHorizon.tsx` and its folder, about 1,500; (3) step 3: first question, picture with the views, busbars and "old and new" rows, about 1,400; (4) grid connection today, site type, existing units, about 1,300.

**Waits for:** task 14; step 3 for tasks 18 and 20, the existing-unit fields for task 34 (N06), one calculation path for task 25. Steps 1 and 2 need only tasks 14, 16 and the Years shape (task 05).

**Depends on the owner's approval of the redrawn pages:** the headings, which values stand in view and which in rows, the row above the picture, the first question of step 3. Which step owns which input does not (`functions.tsv` holds).

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** StartChoice, SiteRead, G01Place, G02Years, G02bSite, SiteDiagram, SitePlan, SiteMap, SiteBuild. Step 1 "Where is it?": map picture, six fields, row Climate. Step 2 "Which years do you plan?": Every five years / Every ten years / One stage, one card per year with its load and "Remove", "Add a year", "Look ahead until". Step 3 first asks "How do you want to begin?" (the page StartChoice), then "What is on your site?"; from a diagram, "What we read from your diagram" lists each item as read, missing (with a button that sets it) or please check, and "Use this diagram" stays off until nothing is missing. "Fill from a file" is at the top right of every input step (order 49).
