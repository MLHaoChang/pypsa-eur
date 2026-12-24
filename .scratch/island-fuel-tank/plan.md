# FUEL-TANK-1 plan: tank size as an input

Base: #3290 (E4-19), which holds #3078 and #3261. For GK A2 to agree. No code yet.
Second version: #3290 already has the delivery time, the pipeline statement and the rule for usable fuel, so this PR only adds the tank of a genset that is a Generator.

## What is there already (#3290)

- `fuel_delivery_h`: "Time until a fuel delivery (h)", with a source, no default. The fuel check shows it and never counts it; the outage simulation (E4-43) will count it.
- `fuel_pipeline_holds`: the user's statement that the pipeline holds during a grid outage.
- `island_fuel.py`: usable fuel against the critical load and the site's losses over the hardest outage of the length asked for.
- All of that only works for gensets that are Links on a fuel bus. For Generators it answers "the gensets have no fuel bus".

## What this adds

- One input, `requirements.fuel_tank_mwh`: MWh of usable fuel on site, with a source. Shown beside "Fuel autonomy (h)" on the Backup card and in Grid study. Diesel may be typed in m³, with the conversion shown. No price field.
- Where a unit's fuel comes from, per unit and by its carrier (agreed with the builder of E4-42):
  1. `bop.fuel_kind` = `gas_supply_line`: from the pipeline, also when a tank size is entered. Otherwise a site with gas engines and one diesel set would lose the gas line's failures as soon as someone enters the diesel tank. E4-42 reads the same rule (`gas_line.on_gas`).
  2. `fuel_storage_onsite` (oil, diesel): from the tank.
  3. else: not known.
- `_fuel` treats the Generators of 2 as one more fuel bus with that tank, and those of 1 as a bus with a pipeline, under #3290's rule. The spare gensets (N+k) count as there. Pipeline: "not checked" until the user states that it holds. Not known, or no size: "Not checked", with a link to the field.
- One tank for the site, in MWh of fuel, usable part. E4-42's next PR (an engine with a second fuel) uses the same size. Fuel both draw on must not count twice.
- Efficiency: the genset's own. A Generator's 1.0 is PyPSA's "nothing entered" (the microgrid's diesels have it), so it counts as missing; then the load spec's default heat rate, marked assumed.

## Agreed with GK A2 (go, 2026-12-24)

- Carrier first, per unit, as above. Biogas is "not known" here: it is often made on the site. `bop.fuel_kind` itself stays as it is.
- A tank size is never dropped in silence. All gensets on gas: "Not used. Your generators run on gas, which counts as a supply line". Mixed: the text names the gensets the tank serves; Links on their own fuel store keep that store.
- An assumed size never gives a plain pass: "Reached, if the tank holds X MWh (assumed)". An assumed size that is too small gives "Missed, if the tank holds X MWh (assumed)" (owner, FUEL-TANK-3; until then "not decided"), never a plain miss. A pipeline nobody confirmed counts as holding there: where it can carry the site, the answer stays "not checked".
- An efficiency of 1.0 counts as not entered for units that burn a fuel. One reader for this check, E4-43 and E4-42; assumed, and named in the verdict's sentence when the answer rests on it.
- m³ of diesel: the text states the heating value, that it is the lower one, and that the efficiency is on the same basis.
- Limit, named and not built: a gas engine on a tank on site (LNG).

## Default sizes in the templates, marked "assumed"

- Data centres: none. Their gas comes from a pipeline, marked assumed (owner, DC-GAS-SOURCE-1).
- Delivery time with nothing entered (owner, FUEL-DELIVERY-1): 72 h at sites with a grid connection, marked assumed and changeable. Off-grid sites must enter it and read "not checked" until then, so both microgrid templates read "not checked" until a delivery time is entered, whatever their tank size.
- With a grid connection and diesel: what #3290's rule asks for the site's own 24 h (owner). No template is like that today.
- Off grid (both microgrids): the energy the gensets must supply in the 72 hours of the template's year with the highest need, / efficiency. Source: BBK, Band 13, p. 17.
- Written into the template as a number. It does not follow later edits, so a site that grows can run dry.
- As long as the size is marked assumed, the result says: "Reached, if the tank holds 570 MWh (assumed). A template works its size out for the load it comes with: enough for the hardest 72 hours while all other supply works. That says nothing about your own tank. Enter your tank's size to check it." It can still run empty in the outage simulation: when other supply fails, when gensets charge batteries, or when a delivery takes longer than 72 h.

## Sizes that the plan chooses (second pass, GK A2)

- Fuel that is only assumed (this tank's size, a pipeline nobody confirmed) counts as nothing wherever the site can do without it, with every store and generator the plan sizes at its largest. The plan then builds what is missing, and the pass is a real one.
- Where the site can't do without it, the answer stays open and names what it rests on; both, where either one would do.
- Generators the plan sizes, with a tank of a known size: they alone carry the load. Fuel without a limit: see “Power where the fuel has no limit”.

## Tests

- 10 MW critical load, no losses, 24 h, efficiency 0.4: need 600 MWh. 600 passes, 60 fails with 2.4 h (#3290's table, with a Generator), none reads "not checked".
- The same site drawn as Generator with a tank size and as Link with a Store gives the same answer.
- Efficiency 1.0 is not taken as real. Pipeline never passes without the statement. Gas engines beside a diesel set: the tank counts for the diesel set only.
- Dispatch, cost and emissions of the templates unchanged.
- The sentence on the assumed size goes when the user enters one.

## Power where the fuel has no limit (GK A2)

- A pipeline, said to hold or not, and an assumed tank that is too small ask nothing of the generators alone. Whether the power is there is the ride-through rows' question, and those count the batteries: `eh_datacenter_staged` lacks 0.7 and 1.1 MW for at most 4 of 24 hours with one engine out, and its batteries carry that.
- Fuel hours above `sustained_h`: the same energy row again, with the fuel hours as its window (`Island-fuel-ride`). An outage longer than the plan's period sees the period again.
- So the tick "The fuel pipeline holds" changes the word in the result, never such a plan. No template's plan changes.
- A tank with a known size: as in #3290, the generators alone, batteries left out.
