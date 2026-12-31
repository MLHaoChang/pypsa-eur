# Site area as a soft limit in the optimisation

Status: ready-for-agent
Blocked by: 06, 25, 34

Package B8 of `../plan.md`, step 5 of its order. Builder track: **Site area**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass).

## What

Same way as the investment limit in `solver/capex_budget.py`; margin 10 %, 20 % or own; never infeasible.

## Done when

The result says by how much the area is exceeded and whether that is within the margin.

## Takes in

SITE-AREA-LIMIT-1

## Functions (7, `../../one-template-2026-12-30/functions.tsv`)

- A29: Set footprint and placement size of an asset
- A53: Draw a site boundary and group buses into a site
- A55: Create a 3D site from a rectangle or drawn outline
- C63: Check the model against map routes and site boundaries (topology check)
- C64: Read site layout placement findings from the 3D site view
- D39: Add your own system-wide limits
- N01: Area for new equipment and margin; used, set aside and free area; land price
