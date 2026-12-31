# Site plan and 3D, move units, change the site area

Status: ready-for-agent
Blocked by: 18

Package D2 of `../plan.md`, step 3 of its order. Builder track: **Views**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/19-site-plan-and-3d-move-units-change-the-site-area.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

In place of Site 3D. Moving a unit and dragging the boundary; the area follows the boundary.

## Done when

A boundary changed in one view changes the area everywhere; real mouse tests.

## Takes in

SITE-MOVE-1, AREA-FOLLOWS-1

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
