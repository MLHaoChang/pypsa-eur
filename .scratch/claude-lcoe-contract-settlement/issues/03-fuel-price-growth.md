<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 · E5-03: the fuel price growth reaches a generator's fuel

Status: built (owner decision FUEL-RATE-1, 23 December). As built it differs from the plan below in four places: what the plan says beside each line is said in the notes of the case and beside the rates in the finance inputs, not on the line; the fuel line's key is `asset:fuel:Generator:<name>`; a share typed for a generator that cannot use it is named in the case instead of refused; the stored-case mark covers every case with a site connection or value flows, because only the build of a case tells which generators burn fuel.

Finding: `.scratch/engine-check-2026-12-22/issues/e5-03-fuel-escalation-ignored.md` on `claude/engine-check-e5-economics`.

## Cause

A generator's whole running cost is one line, stream `vom`, which always grows at the `opex` rate (`participants.py:676-679`, `cashflow.STREAM_CLASS`). Only a supply generator on a fuel bus gets stream `fuel`.

## Plan

1. **Split the line, not the stream.** The adapter writes two lines for an owner's generator that burns fuel, both stream `vom`: `asset:opex:Generator:<name>:fuel` with growth class `fuel`, and `asset:opex:Generator:<name>` with class `opex` for the rest. The storage cost per MWh picks its O&M by stream, so it does not move. The comparison site goes through the same adapter and splits the same way.
2. **The fuel part**
   - With a fuel curve: slope × price × energy, plus no-load fuel × size × price × hours on. Known, so no fuel share is asked.
   - With a marginal cost only: the energy-proportional running cost (linear and quadratic term) × the fuel share.
   - Always on the `opex` rate: O&M per running hour (the rest of `stand_by_cost`), start and stop costs.
3. **Fuel share**: optional per generator in the finance inputs, 0 to 100 %, 100 % when not typed. Refused on a generator that burns no fuel or has a fuel curve.
   - The 100 % is marked "assumed" beside the line and can be edited.
   - A converting Link fed by a fuel bus (a gas CHP, a fuel cell) is not split. It already has its own `fuel` line for what the bus delivers, so its running cost is O&M and keeps the `opex` rate. Only a Generator that makes its output without a fuel bus is split.
   - A contract line keeps its own indexation.
4. **Which carriers burn fuel** is one explicit list in the finance package, compared without case:
   - Burns fuel: gas, natural gas, CCGT, OCGT, biogas, biomethane, oil, diesel, HVO, fuel oil, coal, hard coal, lignite, peat, biomass, solid biomass, wood, waste, hydrogen (H2), ammonia, methanol, nuclear, uranium.
   - No fuel: solar, solar thermal, wind (onshore, offshore), hydro, run of river, geothermal, wave, tidal, battery.
   - `bop.NO_FUEL_CARRIERS` is not reused. It answers another question (does the unit need an on-site fuel path?) and lists nuclear.
   - The list goes by name, not by the carrier's CO2 figure: hydrogen has none, and biomass or nuclear are often entered without one.
   - Any other carrier keeps the `opex` rate, and the case says so: "The app does not know whether `<carrier>` burns fuel. Its running cost grows at the operating-cost rate."
5. **No fuel rate typed** while a fuel line has cash: the operating cash is "not established" with the reason `escalation_missing:fuel:<line>`, as for every other class. This is new for a case that ran without one.
6. **Said beside the line**: "grows with the fuel price", the share when it is not 100 %, and beside the fuel rate: "The hourly operation is solved at today's cost. A higher fuel price later does not change which unit runs."
7. **The solve's CO2 price** is added to the cost columns only during the solve and taken off after it, so it is not in the line. A test holds that, for a flat price, a fuel curve and the no-load part.
8. **Stored cases** read out of date when an owner's generator burns fuel or has an unknown carrier (a new digest part). They are not rewritten.

As shipped every rate is 2 %, so no shipped figure moves. The table of nine templates will show that, plus a run with fuel at 5 %. The finding's figure to meet on the microgrid is an NPV between 1.65 MEUR (today) and 3.37 MEUR (its run with all operating cost at 5 %), very near the upper one.

## Questions for the reviewer

1. Nuclear and uranium in the list: right?
2. A generator with stream `fuel` today (supply on a fuel bus) stays as it is. Agreed?
3. Curtailable sources with a small marginal cost (solar 0.01) carry a `vom` line on the `opex` rate, as today. Agreed?

## Order

01, 04, 02, then this one. 02 does not wait for 04 if the owner's answer on 04 takes longer. 01 and 03 share the adapter's line builder, 02 and 03 the comparison site's lines.
