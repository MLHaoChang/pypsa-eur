# Site plan and 3D, move units, change the site area

Status: ready-for-agent
Blocked by: 18

Package D2 of `../plan.md`, step 3 of its order. Builder track: **Views**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

## What

In place of Site 3D. Moving a unit and dragging the boundary; the area follows the boundary.

## Done when

A boundary changed in one view changes the area everywhere; real mouse tests.

## Takes in

SITE-MOVE-1, AREA-FOLLOWS-1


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

## Functions (23, `../../one-template-2026-12-30/functions.tsv`)

- A29: Set footprint and placement size of an asset
- A45: Switch view: diagram, map (map or satellite), site plan, 3D
- A46: Place buses on the map
- A48: Recalculate all line lengths from map positions
- A49: Import routes and site boundaries (GeoJSON/KML)
- A50: Use a public map (OSM) power line as a route
- A51: Derive line lengths from drawn routes (project setting)
- A52: Search an address to move the map
- A55: Create a 3D site from a rectangle or drawn outline
- A56: View the site in 3D, walk it, see fit problems
- A57: Move and rotate assets and switchyards in 3D
- A58: Fetch the surroundings (mapped buildings) of a site
- A59: Generate site buildings as a proposal and apply
- A60: Correct a building by numbers
- A61: Import a site layout (GeoJSON or traced drawing)
- A62: Link buildings to model assets, place and detach equipment
- A64: Export the 3D site (GLB, Blender)
- A65: Upgrade an old-style site to the 3D site document
- C64: Read site layout placement findings from the 3D site view
- H19: Keep 3D site design and thumbnails
- H21: Keep map routes of lines
- N03: Upload an own 3D model (GLB) for a unit
- N04: See and open the time series of a unit from its card, in every view
