# FUEL-TANK-1 plan: tank size as an input

Base: #3078. For GK A2 to agree. No code yet.

## Input

- `requirements.fuel_supply`: `tank` or `pipeline`, and `requirements.fuel_tank_mwh`: MWh of fuel in the tank, both with a source, in `island_config.json` beside `fuel_autonomy_h`. Schema in `gridspine/schema/island.py`. No price field.
- Shown on the Backup card and in Grid study under "Fuel autonomy (h)". Diesel may be typed in m³, with the conversion shown.
- One tank for the site. Gensets with different fuels: "Not checked", with the reason. One tank per fuel would be a second step.
- Hidden, and not read, for gensets fed from a Store in the model: they keep today's check.

## Check (`_fuel`)

- The rule for a Store, reused: tank >= critical peak x hours / efficiency, per period, gensets in service only.
- Efficiency: the genset's own. A Generator's 1.0 is PyPSA's "nothing entered" (the microgrid's diesels have it), so it counts as missing; then the default of the load spec's heat rate, marked assumed.
- No tank size: "Not checked", with a link to the field. `pipeline`: "Not checked: supplied by a pipeline, so there is no tank to check", never a pass.
- Readers: the "Fuel on site" row, the island report, the microgrid run's fuel rule (E4-19 names it).

## Default sizes in the templates, marked "assumed"

- With a grid connection: critical peak x the hours asked for, / efficiency (owner).
- Off grid: the energy the gensets must supply in the 72 hours of the template's year with the highest need, / efficiency. Source: BBK, Band 13, p. 17.
- Written into the template as a number. It does not follow later edits, so a site that grows can run dry.
- The result says: "The tank size is this template's assumption, chosen to last through the site's highest 72 hours of need. That it never runs empty follows from that choice and says nothing about your own tank. Enter your tank's size to check it." It stands as long as the size is still marked assumed.

## Found: the data centre's gensets burn gas

Both data centre templates have gas gensets (carrier `gas`, price and emissions of gas). On a pipeline they have no tank. The microgrids burn diesel. So the data centre needs a decision: pipeline, or a tank after all.

## Tests

- 10 MW critical peak, 24 h, efficiency 0.4: need 600 MWh. 600 passes, 599 fails with need and have, none reads "not checked".
- Efficiency 1.0 is not taken as real.
- Pipeline never passes; mixed fuels not checked; a Store in the model wins.
- Dispatch, cost and emissions of the templates unchanged.
- The assumed-size sentence goes when the user enters a size.
