# Map and 3D site: review of 30 December 2026 and part 1

Owner decision SITE-EXAMPLE-1. Reviewed in the running app on master 87926ac9 (Expert, three templates).

## Findings

1. **A new 3D site is empty.** `SiteCreationPanel.tsx:86` saves `buses: []`, so the site shows "0 assets" (data centre: the header says 13), while the page says "Layout · arranged, no findings".
2. **One point for all buses.** After "Confirm coordinates" every bus has the same longitude and latitude. The map shows one label and no equipment.
3. **Wrong pictures.** `grid_supply` (a 500 MW Generator, carrier `grid`) is drawn as a field of generic boxes and reported as sticking out of the site. `rooftop_pv` is drawn as a ground field, because `pvRoof` in `utils/assetTypes.ts` matches the carrier only.
4. The templates have no location. The owner wants a realistic example site in each.
5. Later parts: panels cover the scene and the camera fits the boundary instead of the equipment; no names and no visible cables; no flat plan with dimensions; the header counts 9 assets where the 3D site counts 12 (hydrogen hub); a wind farm counts as campus land (739.5 ha).

Not tested: 3D after a run, Guided, the OpenStreetMap buildings (their host was not reachable).

## Part 1 (now)

- **Example site per template:** location, a plot boundary and a place for each bus, stored with the template and used by the wizard. Seen on satellite pictures, to be refined so that the equipment fits the plot:

  | Template | Around |
  |---|---|
  | Data centre, staged | 50.0935, 8.585: cleared industrial land, Frankfurt-Griesheim |
  | Hydrogen hub, staged; ammonia | 53.905, 9.170: industrial port, Brunsbüttel (open plot, not on existing plant) |
  | Microgrid, staged | 36.418, 27.375: island of Tilos, beside the village |
  | Concentrator | -22.33, -68.87: beside an open-pit mine, Calama |
  | Renewables IPP | 52.63, 13.76: open land with an old airfield, Brandenburg |

  `eh_site` keeps asking for its location.
- The site is marked "Example site, change it" (the app's Assumed mark), without a company's name. It counts as a set location, so Run is not blocked. Moving it moves the whole example layout along; a location or site that the user entered is never changed.
- **A new 3D site starts filled:** it takes in the project's buses that belong to the campus and arranges their equipment. An empty site says that it is empty, and offers to add the equipment.
- **Drawn right:** the grid connection as a substation or line entry, not a power plant, and off the campus count; roof solar on the roof.
- **No calculated value may change.** Show for all templates that sizes, costs and results are the same as before; a value that reads the location (time zone, latitude, line length) and moves goes to the coordinator before it is built.

## After 5 January

2. Clear view. 3. Site plan from above with distances and cable routes, which feed cable lengths into costs and load flow after the user confirms. 4. Results in the picture. 5. Better models.

## Owner, 31 December 2026: models, moving, site area

Asked by the owner on seeing the design pages: the 3D view needs realistic models of the assets, not rectangles; assets can be moved inside the designed site area; the site area itself can be set.

Working sample: `sample-realistic/` (three.js, the library the app already uses; `test.js` drives it with a real mouse). It shows:

- one model per kind of unit, drawn from its size: battery containers, engines, transformers, electrolyser hall, methanol plant, tanks, solar rows, charging canopy, cranes and ship. Merged per unit and colour: about 180 draw calls;
- a switch between blocks and realistic models; blocks stay for units without a model;
- drag a unit, arrow keys, rotate, undo. A move that would leave the site is refused; quay equipment stays at the quay; units that overlap are named;
- the site area: drag a corner, drag a small dot for a new corner; area in hectares, fence and trees follow; units left outside are named, never moved or deleted silently;
- cable lengths follow each move. In the app they reach costs and load flow only after the user confirms (part 3).

For the app: use the appearance library (`src/site3d/assetLibrary.ts`, `heroes.ts`), saved positions of the Site canvas and one undo; every type in the library needs a model or keeps its block; the number of drawn units comes from the calculated size. Names step back where they would overlap.

Blender: "Export for Blender" is live and needs no Blender. The .blend worker exists for administrators only. The reviewed return has a backend and no screen (site-scene-generation 06, slice c).

### Order and further wishes (owner, 31 December 2026)

**Order after 4 January 17:00Z, replaces MAP-PARTS-1:** (1) realistic models, (2) the user's own model for a unit, uploaded as GLB, for example made in Blender, (3) clear view, (4) site plan with cables, (5) results in the picture. An uploaded file is untrusted input: size limits, embedded data only, no outside links, Security reviews it. It changes the look only, never a value.

**A click shows and changes the unit's values** (`sample-realistic`): a short card first, then "Change values" with the groups General, Technical, Failures, Cost. Each value shows where it comes from; a changed one reads "Yours, undo". A typed size sets "fixed" instead of "calculated", the drawn number of units follows, and results read "Changed since the calculation". The app shows the same fields and rules as the Expert properties, never a second set.

**Site plan** = the same models straight from above, same moves, same undo. **Map** = the wide view with units away from the site; the site appears there with its site-plan picture instead of plain rectangles.

### One site, four views (owner, 31 December 2026: the views must be coherent)

Diagram, map, site plan and 3D show the same model; none has its own copy of a unit or a value. Acceptance for every map package:

- one switch in the same place, in the same order, in Guided and Expert: Diagram, Map, Site plan, 3D. It replaces Blank, Satellite, Hybrid and Site 3D; map or satellite is a choice inside the views that show ground;
- what stays when the view changes: the selected unit, its open card, the year or stage, today or result, names and load, undo;
- the same unit has the same name, colour, symbol, card and values everywhere; load and "added by the calculation" look the same;
- adding or deleting a unit in one view does it in all. A new unit without a place is listed as "not placed yet" in map, plan and 3D, never hidden;
- moving in map, plan or 3D moves the unit in all three. In the diagram, moving only tidies the drawing and changes no place;
- connections are made in the diagram; the cable's route is drawn on the map or the plan. A route changes length and cost only after the user confirms;
- a test changes one unit in each view and reads the same result in the other three.

**Sample of the four views** (31 December): `sample-realistic` now holds Diagram, Map (map or satellite), Site plan and 3D on one list of units; `four.js` is the test that a change in one view reads the same in the others. Known limits of the sample, not of the plan: example ground instead of a real map, no address search, units join the one main busbar by themselves, no free drawing of connections, small diagram on a phone.
