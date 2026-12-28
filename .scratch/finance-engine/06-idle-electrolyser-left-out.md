<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-29: 06 — The cost of hydrogen leaves out an electrolyser that never runs

Status: done (#3268)
Found by: E1-27 (#3232), as a question to finance.

## Symptom

An electrolyser that is built and paid for, but makes no hydrogen in the whole horizon, was not in the fleet's cost per kg. The cost of ammonia counts such a plant.

## Rule (finance, 23 December 2026)

- Hydrogen follows the ammonia rule: the idle plant's fixed cost, for its years in service, is in the fleet's cost and in the period's.
- The plant has no figure of its own. A note names it. A plant that makes less than 1 part in 100,000 of what its size could make is idle: such a flow is a solver's rounding.
- A hub study from before this withholds its cost of hydrogen and says to run it again: it does not tell whether a plant was left out.

## Found in review: a fuel cell counted as an electrolyser

The cost of hydrogen took every Link with "H2" or "hydrogen" in its carrier for an electrolyser. The electricity of a running fuel cell counted as hydrogen made, and its fixed cost as a cost of making it. With the rule above, a fuel cell that never runs would have come in too. The app's palette gives every fuel cell the carrier "H2", so any project with one was hit.

An electrolyser is now a Link that makes hydrogen from electricity, by the buses it joins (`lcoh.py::electrolyser_links`). A Link into a hydrogen bus counts when its feed is known as electricity or its carrier names electrolysis, so a reformer or a gasifier never counts by an unknown feed. Such a carrier also decides where the outlet bus is not named as hydrogen, unless it is a known other product (gas, heat, ammonia). Where the buses leave it open, the Link stays out and the reader is told its name and what to set. `tests/fixtures/electrolyser_links.json` holds the cases that the server and the app both run. The Dispatch tab searched the same names for its electrolyser heatmap, stack and seasonal chart; it follows the same rule (`busCarriers.ts::isElectrolyser`). The other searches for "H2" were read: they sort loads, storage or colours, or already compare the bus.

## Before and after

| Template | Before | After | Idle plant |
|---|---|---|---|
| `eh_h2_hub` | 1.29 €/kg | 1.29 €/kg | none |
| `eh_h2_hub_staged` | 1.93 €/kg | 1.93 €/kg | none |
| `eh_ammonia_staged` | 1.34 €/kg | 1.34 €/kg | none |

No template has a Link with hydrogen in its carrier other than an electrolyser.
