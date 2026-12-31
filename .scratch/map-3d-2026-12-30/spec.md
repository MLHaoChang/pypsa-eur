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

**A click shows and changes the unit's values** (`sample-realistic`): a short card first, then "Change values" with the groups General, Technical, Failures, Cost, Years, Space, Time series. Each value shows where it comes from; a changed one reads "Yours, undo". A typed size sets "fixed" instead of "calculated", the drawn number of units follows, and results read "Changed since the calculation". The app shows the same fields and rules as the Expert properties, never a second set.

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

### Space of each unit (ASSET-SPACE-1, owner, 31 December 2026)

Owner: the views show the realistic size of each asset, how much of the campus it takes and how much is set aside for it; from default data, always changeable, per unit, and growing with the capacity that is built.

**Today** (master bea8550df8): `assetLibrary.ts` holds unit sizes per kind (battery container 6.1 × 2.44 m per 4 MWh, data hall 800 m² per MW, …), without a source and not changeable. A user can type one total width and depth for an asset (`footprints.ts`); it does not grow with the capacity and turns the model into a plain block. `fit.ts` adds up the land and compares it with the plot.

**Then**

1. **Data per kind of unit:** its width, length and height; free space around it (access, fire distance); for fields and halls area per MW or MWh. Each with a source; without one it reads "Assumed". Kept once, in the library, read by every view and by the calculation.
2. **Space needed** = number of units × (unit + free space), arranged in rows. Number of units = capacity ÷ capacity of one unit, rounded up. It follows the size of each year, so the views show how the site fills up.
3. **Space set aside:** as needed (default), or the user's own figure or drawn area, for example for a later stage. If less than needed: a clear note with both figures.
4. **Changing it:** a group "Space" in the unit's values: unit width, length, height, free space, space set aside. Each can go back to its default. The model is drawn from these figures and scales with the number of units. A total typed in an existing project stays as the space set aside.
5. **Site:** used, set aside and free area in hectares and percent, per year. Units away from the site count on their own plots. Roof solar takes no land.
6. **Part of the least-cost calculation:** see "Site area as a limit" below.

### Site area as a limit in the calculation (SITE-AREA-LIMIT-1, owner, 31 December 2026)

Owner: when the campus is short of space, the area is a constraint of the optimisation. The user sets which part of the campus may be used for expansion. The limit has a margin: going over it never makes the calculation infeasible, the result says by how much it is exceeded.

1. **Inputs** (the boundary in step 3; the area for new equipment and the margin in step 7, Expert "Network: limits"; other steps only show them): campus area (always measured from the boundary; typed only while no boundary is drawn, see AREA-FOLLOWS-1); area for new equipment (typed in hectares or percent, or drawn; several areas possible); margin in percent (default 10 %, marked assumed, changeable). Active as soon as an area for new equipment is set; without one the space is shown only and no figure changes.
2. **What counts:** new units on the site, each with unit + free space per MW, MWh or unit, from the same table as the views. Units away from the site do not count, so the calculation can choose a place outside where the user allows one. Roof solar counts against the roof, not the ground. A retired unit gives its space back from that year on, if the user lets it be used again. The limit holds in every year.
3. **Soft limit, three results:**
   - inside the area: "Fits, 82 % used";
   - over it, within the margin: "Area exceeded by 7 %, within your margin of 10 %";
   - over the margin: "Does not fit: 24 % more area needed", with the units that take most, and what would help (more area, a place outside, a denser unit).
   The calculation always finishes. A design over the margin is never called fitting and never "Validated". The search ranks, among designs that reach the goal: those that fit, then within the margin, then above it, each by cost.
4. **How:** one row per year: sum of (space per capacity × new capacity) ≤ area + part within the margin + part above it. The two extra parts are ≥ 0; the first ends at the margin. Each has a price in the target function, high enough that space is exceeded only when nothing else reaches the goal and the limits; the part above the margin costs far more than the part within. These prices only steer the choice: they are not in any reported cost, and the result shows them as set. A user who prefers to buy land enters a land price instead; that one is a real cost and is reported.
5. **Whole units:** where units are whole, the row uses whole units. Otherwise the space is counted again after rounding up, and the verdict uses that figure.
6. **The search that adds units for reliability and the grid checks keep the same limit** and count with the same function. It may not add a unit "for free" after the sizing.
7. **Shape:** a sum of areas can fit while the units do not fit side by side. After the calculation the units are placed on the drawn area; what finds no place is named. This check informs, it does not size.
8. **What is it worth:** the result can show what one more hectare would save.

Acceptance, by hand-checked small cases: a campus with room gives the same result as without the limit; a tight one moves solar outside or picks the denser unit; one that cannot fit finishes and names the area missing; margin 0, 10 and 20 % give the three texts; reported cost never contains the steering prices; the reliability search does not exceed the limit unnoticed; a retired diesel frees its space in the right year.

Acceptance for the space itself: doubling a battery doubles its units and its space in map, plan and 3D; a changed container size changes all three; going back restores the default.

### Area follows the boundary (AREA-FOLLOWS-1, owner, 31 December 2026)

One boundary, one area. Changing the boundary in the map, the site plan or 3D changes the campus area at once in every view, in the inputs, in the area limit and in the result; undo brings both back.

- Area for new equipment in percent: follows. Typed in hectares: stays; if it is now larger than the campus, it is capped for the calculation and says so. Drawn: cut at the new boundary.
- Used, set aside and free space are counted again. Units now outside are named, never moved or deleted.
- An area typed before a boundary existed is replaced by the measured one, and the page shows both figures once.
- The result is marked out of date if the area limit is active; a boundary that changes no input of the calculation leaves it valid.

Acceptance: drag a corner in each of the three views; area, percent, limit and verdict text change in all of them, and undo restores the exact figures.

### Time series from every view (SERIES-FROM-VIEWS-1, owner, 31 December 2026)

The card of a unit, need, product, price or grid connection lists its time series beside its other values, in diagram, map, site plan and 3D, both modes.

- **Has a series** (uploaded, generated, market data, library): name, small chart, lowest, average and highest value with unit, year, origin ("Your file", "Generated", ...). A click enlarges it to year, week, average day and all hours, without leaving the view. "Change" opens the full editor (TIME-SERIES-1).
- **Has none, or a flat value:** the row says so ("Same value all year: 30 MW") and leads straight to that series' place in the inputs, with this unit selected.
- **Back** returns to the same view, zoom, year and selected unit.
- **After a calculation** the card also shows the calculated series (output, charge level, load on a line or transformer), marked "Calculated" and apart from the inputs. It follows the chosen year.
- The list comes from the inputs the engines read, not from a list of its own: a battery without an input series shows only calculated ones; solar shows weather, a load its profile, vehicles their arrivals, any unit its outages and maintenance where set.
- Same stored data everywhere; no copy for the views. Long series are thinned for the small chart, keeping the highest and lowest values.

Acceptance: upload a load profile, open the load in each view, read the same values; change it in the editor and see it in all views and the result marked out of date; a unit without a series leads to the right input and back.

Capacity of one unit is stored once, with the unit (the engines use the same figure); the space table holds dimensions only.
