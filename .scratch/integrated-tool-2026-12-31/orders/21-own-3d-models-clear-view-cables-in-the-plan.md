# Own 3D models, clear view, cables in the plan

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

This task has no function list of its own; it completes N03 (own model), N05 (cable routes in the plan) and A43 and A63 (results in the picture), which orders 18 and 19 name. Order after MAP-PARTS-2: own models, clear view, site plan with cables, results in the picture.

**Files today:** `site3d/heroLoader.tsx`, `heroes.ts`, `heroCache.ts`, `assetLibrary.ts`, `glbJson.ts`, `sceneExport.ts`, `public/site3d/` (our model files), tests `heroLoader`, `heroes`, `noCdn`, `bundleBoundary`, `sceneExport.glb`; `site3d/siteDistances.ts` (route and right-angle distances), `resultsLayer.tsx`, `resultsDecor.ts`, `resultStyle.ts`, `sceneResults.ts`, `useSiteResults.ts`. The views themselves: `views/Scene`, `SitePlan`, `Site3D` (order 19), `RouteDraw` (order 18).

**New in `views/`**

| Part | Props and data | Replaces, deleted in the same slice |
|---|---|---|
| `OwnModel` (on the card, group "Space", and in "Show: models") | upload one GLB file for a kind of unit or one unit; limits stated before the upload (file size, triangles, textures; embedded data only, no outside links, no scripts); a preview beside our model; "use", "back to ours". It changes the look only, never a value; the space of the unit still comes from the space table (task 06) and the model is scaled into it | - (new) |
| server check of the file | the same limits checked again on the server; the file is stored with the project and travels in the project file | - |
| `ClearView` | camera fits the equipment, not the boundary; panels never cover the scene; names step back where they would overlap; one button "whole site" | the camera fit of `site3d/scene.ts` on the page side |
| cables in the plan | every connection drawn as its route in Site plan and 3D, with length; draw or change a route there too (the same `RouteDraw`), with the same one confirmation before length, cost and failures follow (Connection shape, task 07); a cable the calculation added is shown with its assumed length, dashed, until drawn | - |
| results in the picture | loading of each cable and transformer as colour with a word and number on hover and in the list, for the chosen year and hour; output and charge level of units; from the result record (task 12) | `resultsLayer.tsx`, `resultsDecor.ts`, `SceneResultsPanel` rest |

**States:** no own model (ours, or a block for a kind without one); file refused: damaged, too large, too many triangles, outside link, wrong kind, each with a plain reason and the limit; model loading; model failed to draw (falls back to ours, says so; not tried again until reopened); route not drawn (assumed length, marked); drawn but not confirmed ("Drawn 880 m, calculation uses 700 m"); results switched off, out of date ("unavailable", never 0), none; reduced motion; view only (no upload, no route).

**Tests** (V6, V9): a damaged or oversized file is refused with a plain reason and nothing is stored; a file with an outside link or a script is refused (Security's cases, on the server too); an own model changes no value and no space figure; the project file carries the model and a copy of the project shows it; no outside address is requested while drawing; three.js still loads only with these views; a route drawn in the plan and one drawn on the map give the same length; length, cost and failures change only after the confirmation, then the result is out of date; a loading in the picture equals the table of task 56 for the same hour; a stale result shows "unavailable"; names never overlap at 1024 × 700 for the example sites. Real mouse: draw a route in the plan.

**Pictures:** own model beside ours; each refusal; clear view of three example sites; plan with cables and lengths; loadings in plan and 3D; both themes.

**Slices:** (1) `OwnModel` with the limits on both sides, about 1,300 (Security reads; adds an upload and a stored file); (2) `ClearView`, about 800; (3) cables in plan and 3D with `RouteDraw`, about 1,200; (4) results in the picture; deletes `resultsLayer.tsx`, about 1,100.

**Waits for:** task 19; task 07 and task 29 (reliability base: failures follow the length) for slice 3; task 12 for slice 4; task 17 (our models) for the preview beside ours.

**Depends on the owner's approval of the redrawn pages:** how loadings are coloured, how an assumed cable looks, where the upload stands. The file limits and "changes the look only" do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** not drawn beyond the 3D picture of SiteThree and Expert3D; nothing to change.
