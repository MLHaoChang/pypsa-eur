# Site plan and 3D, move units, change the site area

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/SiteCanvas.tsx` (1,394) and `site3d/` (about 80 modules: `SiteScenePanel`, `SiteCreationPanel`, `SiteCompanion`, `AssociationPanel`, `PlacedEquipment`, `NativeBuildings`, `LayoutImport`, `SceneResultsPanel`, `WalkControls`, `scene.ts`, `layout.ts`, `boundary.ts`, `placementCheck.ts`, `groupEdit.ts`, `siteDistances.ts`, `sitesStore.ts`, `assetLibrary.ts`, `heroes.ts`, `sceneExport.ts`, …), `components/SiteEmptyNotice.tsx`, `hooks/useSiteLocationGate.ts`; address search and route import inside `MapCanvas.tsx` (gone with task 18, their functions move here). Sample: `sample-realistic/` (`main.js`, `test.js`).

**New in `views/`**

| Part | Props and data | Replaces, deleted in the same slice |
|---|---|---|
| `Scene` | one three.js scene for both views: units with models (task 17), number of drawn units from the size of the chosen year (task 04) and the space table (task 06), boundary, ground | the scene part of `SiteCanvas.tsx`, `SiteScenePanel.tsx` |
| `SitePlan` | `Scene` from straight above, with distances | - (new) |
| `Site3D` | `Scene` with free camera, walk, "With surroundings" | `pages/SiteCanvas.tsx`, `WalkControls.tsx` wiring |
| `MoveUnit` | drag, arrow keys, rotate, undo of task 09; a move off the site is refused with the reason; overlaps are named | `PlacedEquipment.tsx`, `AssociationPanel.tsx` move part |
| `Boundary` | drag a corner, add a corner, draw from a rectangle or outline (A55); area in hectares follows at once in every view, the inputs and the result (AREA-FOLLOWS-1); units left outside are named, never moved or deleted | `SiteCreationPanel.tsx`, the boundary part of `SiteCompanion.tsx` |
| `SiteTools` (menu, Expert and "More") | surroundings (A58), buildings as a proposal with preview and Apply (A59, A60), import of a layout, routes and boundaries (A49, A61), link buildings and units (A62), export GLB (A64), upgrade of an old site (A65), findings (C64), address search (A52), map power line as a route (A50), lengths from routes (A48, A51: one field with "use the drawn length") | `LayoutImport.tsx`, `NativeBuildings.tsx`, the rest of `SiteCompanion.tsx` and `AssociationPanel.tsx`, `SceneResultsPanel.tsx` |

Reused unchanged, with their tests: `site3d/` geometry, layout, placement checks, distances, stores, export, model loading (logic rows of `../tests-replaced.md`). A29 (typed total size) becomes "space set aside" (task 22). N03 (own model) is task 21; N04 (time series on the card) is task 20.

**States:** no place yet; no boundary; empty site with "add the equipment" (N15); units outside the boundary; overlap; unit not placed; no models (blocks); result shown at a chosen hour (A63), out of date, none; reduced motion; a scene that fails to draw (fallback, Diagram keeps working); view only.

**Tests** (rows V7 to V12): a corner dragged in Map, Site plan or 3D changes area, percent, limit text and verdict in all, and undo restores the exact figures; the result is out of date only if the area limit is active; moving a unit in one of the three moves it in all, in the diagram it moves nothing; proposals apply only through preview; every write uses the revision it read and offers Reload on a conflict; read-only blocks every write with a visible reason; results only when switched on, a stale run reads "unavailable", never 0; three.js loads only with these two views; no outside address for models; 3D never moves the result's time. `site3d/site3dUiContract.test.ts` is rewritten for the new names ("3D", "Site plan") in the slice that renames them. Real mouse: drag a unit, a corner, a new corner, in each view.

**Pictures:** each template in Site plan and 3D, both modes, light and dark; the site filling up over the years; each state.

**Slices:** (1) `Scene`, `SitePlan`, `Site3D` drawing today's site; deletes `SiteCanvas.tsx`, about 1,500; (2) `MoveUnit` with undo, about 1,200; (3) `Boundary` and area in all views, about 1,300; (4) `SiteTools` part 1: surroundings, buildings, link, findings, about 1,500; (5) `SiteTools` part 2: imports, address, routes, lengths, export, upgrade, about 1,400; (6) results at an hour, about 800. Slices 2 and 3 need task 09; slice 1 needs tasks 17 and 18.

**Where each function goes:** `ViewSwitch` (task 18) completed with Site plan and 3D: A45. `MapView` placing busbars: A46. `Site3D` with walk and fit problems: A56, C64. `MoveUnit`: A57. `Boundary`: A55. `SiteTools`: A48 to A52, A58 to A62, A64, A65. Kept stores: H19 (site design and thumbnails), H21 (routes). A29: task 22. N03: task 21. N04: task 20.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** SitePlan, SiteThree, G02bSite. The boundary is edited on the site plan by its corners ("Drag a corner. Site area: 0.82 ha", "Finish the boundary"). New units have a green outline; the picked unit is outlined and its card opens on the right, the step list then gives way to "All steps".
