<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13b Cooling plant: the base water cost reaches opex, LCOE and NPV

Status: needs-triage
Review: GK B (finance readers), GK A (engine)
Blocked by: 13 S1 (#2511)
Size: S
Source: GK A (49) ruling on #2511, water cost option (a).
Severity: major

## Problem

With the DC 13 cooling plant on, an evaporative plant uses `water_l_per_mwh_th` litres per MWh of heat rejected at `water_price_eur_per_m3`. Only the water the chilled-water store moves is priced in the LP, through the ± `marginal_cost` on the charge and discharge links. The water for the base heat Q(t) is a constant for a given plant. It is reported in `dc_cooling_plant.outputs()` (`water_cost_eur`, with a note saying so), but it is not in:

- the objective;
- `n.statistics` opex;
- LCOE, NPV or any finance-case reader.

An evaporative plant's lower electricity is counted while its water bill is not, so evaporative always looks cheaper than dry.

## Acceptance criteria

- [ ] The base water cost reaches opex, LCOE and NPV once per period, from the same flows as `outputs()` (C13-5), and not twice: the store's moved water is already in the LP.
- [ ] A dry plant adds nothing.
- [ ] Until this lands, no screen shows a dry-against-evaporative cost comparison (GK A ruling on #2511).

## Likely files

`services/dc_cooling_plant.py` (outputs), the finance-case and cost readers (GK B's area).
