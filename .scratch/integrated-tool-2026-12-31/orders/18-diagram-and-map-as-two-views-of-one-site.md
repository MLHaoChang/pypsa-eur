# Diagram and Map as two views of one site

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/TopologyCanvas.tsx` (3,636: diagram, drag, connect, results, time), `pages/MapCanvas.tsx` (2,213: map, satellite, hybrid, routes), `pages/topologyLayoutStore.ts`, `components/MapModeSwitcher.tsx`, `MapConnectDialog.tsx`, `MapLegend.tsx`, `MapMiniMap.tsx`, `CanvasLegend.tsx`, `CanvasLensChip.tsx`, `CanvasResultsContext.tsx`, `canvas/` (marks, glyphs, `visuals.ts`, `assetStates.ts`), `hooks/useAssetDrag.ts`, `layout/CreationForm.tsx` (968), the palette moved by task 14, `utils/assetTypes.ts`. Sample: `.scratch/map-3d-2026-12-30/sample-realistic/` (`views.js`, `four.js`).

**New in `views/`**

| Part | Props and data | Replaces, deleted in the same slice |
|---|---|---|
| `viewStore.ts` | what stays across views: view, selected unit, open card, year, today or result, "Show" choices, map or satellite | the view part of `uiStore.ts`, `CanvasResultsContext.tsx` |
| `ViewSwitch` | Diagram, Map, Site plan, 3D, same place and order in both modes; until task 19, Site plan and 3D open today's Site 3D | `MapModeSwitcher.tsx` (Blank, Satellite, Hybrid) |
| `ViewBar` | one row: view, year, add, undo, menu "Show" (names, load, ground, models) | the toolbars of both canvases |
| `YearSlider` | today and the expansion years (Years shape, task 05); stops only there; each stop a button; still version for reduced motion | the year buttons and the time controls of the canvases (A44 keeps its hour control inside "Show") |
| `useSiteUnits` | units (task 04: name, kind, connection, size per year or "calculated", place, new or existing), connections (task 07: ends, route, drawn length, length used, source), loadings and "new" per year (task 12) | the canvases' own reads of the network |
| `Diagram` | units and connections; layout kept per project (H18); one style and one set of symbols; names never crossed by lines (tested with five busbars); only electrical things on an electrical busbar | `TopologyCanvas.tsx`, `topologyLayoutStore.ts`, `CanvasLegend.tsx`, `CanvasLensChip.tsx` |
| `MapView` | units at their coordinates, also away from the site; site as its plan picture; map or satellite; "not placed yet" list | `MapCanvas.tsx`, `MapLegend.tsx`, `MapMiniMap.tsx` |
| `AddUnit` | kinds with their small picture; drop on a busbar, the map or empty ground | `CreationForm.tsx`, `layout/Palette.tsx`, `useAssetDrag.ts` |
| `Connect`, `RouteDraw` | connect in the diagram; draw the route on the map; "Drawn 880 m, calculation uses 700 m: use the drawn length" as one confirmation (N05, task 07) | `MapConnectDialog.tsx` |

`canvas/visuals.ts`, `assetStates.ts`, the glyphs and `utils/assetTypes.ts` are reused; their tests stay. A click on a unit opens today's properties until task 20.

**States:** no unit yet (three ways to start); unit not placed; no map service (Diagram works); result shown, out of date, none; selected; new (green outline, "New" in the name, blue around green when selected); fault with a word; view only; calculating.

**Tests** (guarantees of today, `../tests-replaced.md` rows V1 to V6): add, move, connect and delete in one view shows in the other (the test of `four.js`, in the app); moving in the diagram changes no place; a drop while view-only is refused with the reason and creates nothing; a drop prefills only a matching terminal, a map drop the coordinates and nearest fitting busbar; a failed create leaves no placement; a kind that exists only in the catalogue draws in both views; hidden bounds are never posted, percent and per-kW entries post as stored; a drawn route changes length, cost and failures only after the confirmation, and marks the result out of date; selection, card, year and "Show" survive a view change; the slider reaches every stop by keyboard. Real mouse in a browser test for drag, connect and route.

**Pictures:** each template in Diagram and Map, Guided and Expert, light and dark; today and result with new units; five busbars; each state.

**Slices:** (1) `viewStore`, `ViewSwitch`, `ViewBar`, `YearSlider` around today's canvases, about 1,200; (2) `useSiteUnits`, `Diagram` drawing and selection, about 1,500; (3) `Diagram` editing: add, connect, delete, layout kept; deletes `TopologyCanvas.tsx`, about 1,500; (4) `MapView` with units, site picture, "not placed yet"; deletes `MapCanvas.tsx`, about 1,500; (5) `AddUnit`; deletes `CreationForm.tsx`, about 1,300; (6) `RouteDraw` and the confirmation, results and loadings on both views, about 1,200. Slice 1 needs only task 14; slices 2 to 5 need task 04; slice 6 needs tasks 07 and 12.

**Where each function goes:** `AddUnit`: A14. `Diagram`: A41, H18. `Connect`: A42. `RouteDraw`: A47, N05. Results on both views and at a chosen hour: A43, A63, G09 (slice 6; in 3D with task 19). `YearSlider` and the hour control in "Show": A44.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** SiteDiagram, SiteMap, SiteBuild. One row above the picture: Diagram, Map, Site plan, 3D; year slider from "Today" to the last stage; "Add", "Undo", "Show". A badge names the year shown. "Add" opens "Add a unit" with the tabs Generation, Storage, Conversion, Loads, Network, picture tiles, and "Choose from library".
